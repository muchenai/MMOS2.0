"""Preview-bound revocation with immutable audit snapshots in the same transaction."""

import hashlib
import json
from datetime import datetime

from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.models import BusinessOperation
from modules.audit.services import record_business_operation
from modules.hr.models import EmploymentAssignment, Person
from modules.hr.services import person_display_names
from modules.organization.models import Organization, Position
from modules.organization.services import lock_structure_mutation

from ..authorization_schemas import AuthorizationDelete, AuthorizationDeleteSave
from ..models import (
    AuthorizationBinding,
    AuthorizationRevision,
    BusinessPermissionCutover,
    FeishuIdentity,
    IntegrationAuthorityGrant,
    LoginGrant,
    PermissionScope,
    RoleProfile,
    User,
    UserPersonLink,
)
from .authorization import (
    NOTICE,
    binding_candidate_person_ids,
    binding_data,
    exception_data,
    explanation,
    require,
    revision,
    role_data,
    scope_data,
    targeted_batch_evaluation_context,
)
from .display_names import attach_user_names

SALT = "iam.authorization.delete"
STALE = "配置、组织任职、身份或有效期已变化，请重新预览"


class _LosslessEncoder(DjangoJSONEncoder):
    def default(self, value):
        if isinstance(value, datetime):
            return value.isoformat(timespec="microseconds").replace("+00:00", "Z")
        return super().default(value)


def _encode(value):
    # Django's default datetime encoder truncates to milliseconds. Archives and
    # stale-preview digests must retain the database's full timestamp precision.
    return json.loads(json.dumps(value, cls=_LosslessEncoder))


def _fresh_actor(actor, *, write=False):
    user = User.objects.filter(pk=getattr(actor, "pk", None), is_active=True).first()
    if not user or write and not user.is_superuser:
        raise PermissionDenied
    require(user, write=write)
    return user


def _locked_revision(actor):
    lock_structure_mutation()
    user = _fresh_actor(actor, write=True)
    row = revision()
    return user, AuthorizationRevision.objects.select_for_update().get(pk=row.pk)


def _target(data):
    if data["kind"] == "binding":
        target = get_object_or_404(AuthorizationBinding, pk=data["id"])
        historical = target.scopes.filter(is_legacy_source=True).exists()
    else:
        target = get_object_or_404(PermissionScope, pk=data["id"], binding=None)
        historical = False
    if target.is_legacy_source or historical:
        raise HttpError(422, "迁移历史来源只读，请修改新授权")
    return target


CONFIGURATION_MODELS = (
    RoleProfile,
    AuthorizationBinding,
    PermissionScope,
    BusinessPermissionCutover,
    IntegrationAuthorityGrant,
    Group,
    Permission,
    ContentType,
    RoleProfile.permissions.through,
    PermissionScope.departments.through,
    PermissionScope.people.through,
    User.groups.through,
    User.user_permissions.through,
    Group.permissions.through,
)


def _configuration_state():
    # Raw scope rows complement display projections: each scope has its own flags,
    # validity and reason. Through rows cover both granular and legacy authority.
    master_models = (
        Organization,
        Position,
        Person,
        EmploymentAssignment,
        UserPersonLink,
        LoginGrant,
        FeishuIdentity,
    )
    return dict(
        # Do not reuse fingerprint(): its shared serializer also loses microseconds.
        master=[list(model.objects.order_by("pk").values()) for model in master_models],
        configuration=[
            list(model.objects.order_by("pk").values()) for model in CONFIGURATION_MODELS
        ],
        users=list(
            User.objects.order_by("pk").values(
                "id", "is_active", "is_superuser", "auth_version", "is_integration_principal"
            )
        ),
        environment=[
            settings.FEISHU_SSO_ENABLED,
            settings.FEISHU_CLIENT_ID,
            sorted(settings.FEISHU_ALLOWED_TENANT_KEYS),
            settings.AUTHENTICATION_BACKENDS,
        ],
    )


def _configuration_stamp():
    digest = hashlib.sha256()
    encoder = _LosslessEncoder(sort_keys=True)
    for chunk in encoder.iterencode(_configuration_state()):
        digest.update(chunk.encode())
    return digest.hexdigest()


def _time_rows():
    return [
        list(
            model.objects.order_by("pk").values_list("pk", "is_active", "valid_from", "valid_until")
        )
        for model in (AuthorizationBinding, PermissionScope)
    ]


def _times(rows, now):
    return [
        str(timezone.localdate(now)),
        [
            [
                [pk, enabled and (not start or start <= now) and (not end or now < end)]
                for pk, enabled, start, end in group
            ]
            for group in rows
        ],
    ]


def _assert_current(stamp, times, rows):
    if stamp != _configuration_stamp() or times != _times(rows, timezone.now()):
        raise HttpError(409, STALE)


def _scope_snapshot(scope):
    values = {field.attname: getattr(scope, field.attname) for field in scope._meta.concrete_fields}
    values.update(scope_data(scope))
    values["department_names"] = {row.pk: row.organization_name for row in scope.departments.all()}
    values["person_names"] = {row.pk: row.name for row in scope.people.all()}
    return values


def _snapshot(target, kind):
    if kind == "binding":
        target = (
            AuthorizationBinding.objects.select_related(
                "role__group", "person", "department", "position"
            )
            .prefetch_related(
                Prefetch(
                    "role__permissions",
                    queryset=Permission.objects.select_related("content_type"),
                ),
                Prefetch(
                    "scopes",
                    queryset=PermissionScope.objects.select_related("permission__content_type")
                    .prefetch_related("departments", "people")
                    .order_by("pk"),
                ),
            )
            .get(pk=target.pk)
        )
    else:
        target = (
            PermissionScope.objects.select_related("permission__content_type", "person")
            .prefetch_related("departments", "people")
            .get(pk=target.pk)
        )
    values = binding_data(target) if kind == "binding" else exception_data(target)
    values.update(
        {field.attname: getattr(target, field.attname) for field in target._meta.concrete_fields}
    )
    scopes = list(target.scopes.all()) if kind == "binding" else [target]
    values["scopes"] = [_scope_snapshot(scope) for scope in scopes]
    values["target"] = {
        "person_name": target.person.name if target.person_id else None,
        "employee_no": target.person.employee_no if target.person_id else None,
    }
    if kind == "binding":
        values["role"] = {**role_data(target.role), "group_id": target.role.group_id}
        values["target"].update(
            department_name=target.department.organization_name if target.department_id else None,
            position_name=target.position.position_name if target.position_id else None,
        )
    return _encode(values)


@transaction.atomic
def authorization_delete_preview(actor, data):
    actor, rev = _locked_revision(actor)
    data = validated(AuthorizationDelete, data)
    target = _target(data)
    stamp, rows, now = _configuration_stamp(), _time_rows(), timezone.now()
    times = _times(rows, now)
    if data["kind"] == "binding":
        candidate_ids = binding_candidate_person_ids(
            [
                (
                    target.target_type,
                    target.person_id,
                    target.department_id,
                    target.position_id,
                    target.include_descendants,
                )
            ],
            now,
        )
    else:
        candidate_ids = {target.person_id} if target.person_id else set()
    if candidate_ids:
        context = targeted_batch_evaluation_context(now, candidate_ids)
        people = [
            context["people"][pid] for pid in sorted(candidate_ids) if pid in context["people"]
        ]
        before = {p.pk: explanation(p, now, context)["operations"] for p in people}
    else:
        people = []
        before = {}
    # Roll back only the live simulation. It never writes an archive or revision.
    with transaction.atomic():
        target.delete()
        if people:
            context = targeted_batch_evaluation_context(now, {p.pk for p in people})
            changes = [
                dict(
                    person_id=p.pk,
                    name=p.name,
                    before=before[p.pk],
                    after=explanation(p, now, context)["operations"],
                )
                for p in people
            ]
            changes = [row for row in changes if row["before"] != row["after"]]
        else:
            changes = []
        transaction.set_rollback(True)
    _assert_current(stamp, times, rows)
    _fresh_actor(actor, write=True)
    token = signing.dumps(
        dict(actor=actor.pk, revision=rev.version, data=data, snapshot=stamp, times=times),
        salt=SALT,
    )
    return dict(
        preview_token=token,
        revision=rev.version,
        affected_count=len(changes),
        changes=changes,
        notice=NOTICE + " 删除禁止规则可能扩大访问范围，请核对删除后的权限。",
    )


def _token(token):
    try:
        return signing.loads(token, salt=SALT, max_age=300)
    except signing.BadSignature:
        raise HttpError(409, "预览已失效，请重新预览") from None


@transaction.atomic
def authorization_delete(actor, data):
    actor, rev = _locked_revision(actor)
    data = validated(AuthorizationDeleteSave, data)
    token = data.pop("preview_token")
    payload = _token(token)
    stamp, rows, now = _configuration_stamp(), _time_rows(), timezone.now()
    times = _times(rows, now)
    if (
        payload.get("actor") != actor.pk
        or payload.get("revision") != rev.version
        or payload.get("data") != data
        or payload.get("snapshot") != stamp
        or payload.get("times") != times
    ):
        raise HttpError(409, STALE)
    target = _target(data)
    snapshot = _snapshot(target, data["kind"])
    _assert_current(stamp, times, rows)
    record_business_operation(
        actor=actor,
        action="authorization.deleted",
        object_type="authorization",
        object_id=data["id"],
        before={"configuration": snapshot},
        after={"configuration": {"kind": data["kind"], "id": data["id"], "archived": True}},
        reason=data["reason"],
    )
    _assert_current(stamp, times, rows)
    _fresh_actor(actor, write=True)
    _token(token)
    target.delete()
    rev.version += 1
    rev.save(update_fields=["version"])
    # Retained pre-delete rows detect a boundary crossed by archive/delete work,
    # without mistaking our own removal for a stale configuration.
    if times != _times(rows, timezone.now()):
        raise HttpError(409, STALE)
    _fresh_actor(actor, write=True)
    _token(token)
    return dict(id=data["id"], revision=rev.version)


def authorization_archives(actor, search="", offset=0, limit=50):
    _fresh_actor(actor)
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数不合法")
    query = (
        BusinessOperation.objects.filter(
            object_type="authorization", action="authorization.deleted"
        )
        .filter(
            Q(reason__icontains=search)
            | Q(action__icontains=search)
            | Q(actor__username__icontains=search)
            | Q(actor__logingrant__display_name__icontains=search)
            | Q(actor__userpersonlink__person__name__icontains=search)
        )
        .order_by("-id")
    )
    rows = attach_user_names(query[offset : offset + limit])
    referenced = set()
    for row in rows:
        configuration = row.before.get("configuration", {})
        if configuration.get("person_id"):
            referenced.add(configuration["person_id"])
        for scope in configuration.get("scopes", []):
            referenced.update(scope.get("person_ids", []))
    from .authorization import attach_event_object_labels

    names = person_display_names(referenced)
    for row in rows:
        row.person_names = names
    attach_event_object_labels(rows, names)
    return dict(count=query.count(), items=rows)
