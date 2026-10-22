"""Reviewed restrictions of exact sources; never infer authority from a role name."""

import hashlib

from django.contrib.auth.models import Group
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.models import ProjectInitiationRequest, ProjectQuote
from modules.approval.models import ApprovalTask
from modules.audit.services import record_business_operation
from modules.organization.services import lock_structure_mutation

from ..models import AuthorizationBinding, AuthorizationRevision, PermissionScope, RoleProfile, User
from .authorization import (
    batch_evaluation_context,
    binding_data,
    code,
    current_assignment,
    exception_data,
    explanation,
    matches,
    role_data,
)
from .authorization_delete import _configuration_stamp, _encode, _time_rows, _times

OPERATIONS = frozenset(
    {
        "annotation.change_quotation",
        "annotation.review_quotation",
        "annotation.bypass_quotation_review",
        "annotation.request_quotation_amendment",
        "annotation.review_quotation_amendment",
        "annotation.apply_quotation_amendment",
        "annotation.create_subproject",
    }
)
SALT = "iam.quotation_permission_transition"
STALE = "授权、身份、有效期或待处理记录已变化，请重新审阅预览"


def _actor(actor):
    user = User.objects.filter(
        pk=getattr(actor, "pk", None),
        is_active=True,
        is_superuser=True,
        is_integration_principal=False,
        integration_authorities__isnull=True,
    ).first()
    if not user:
        raise PermissionDenied
    return user


def _binding_unresolved(binding):
    if binding.is_legacy_source or any(row.is_legacy_source for row in binding.scopes.all()):
        return "历史迁移来源只读；需单独审阅既有细粒度切换流程"
    if any(
        row.effect != "allow"
        or not row.is_active
        or row.valid_from
        or row.valid_until
        or row.reason
        for row in binding.scopes.all()
    ):
        return "绑定含独立范围元数据，公开保存接口不能无损保留；不可自动应用"
    return ""


def _inventory():
    now = timezone.now()
    context = batch_evaluation_context(now)
    people = context["people"]
    bindings = list(
        AuthorizationBinding.objects.select_related("role__group")
        .prefetch_related(
            "scopes__permission__content_type", "scopes__departments", "scopes__people"
        )
        .order_by("pk")
    )
    members = {
        row.pk: [
            p.pk
            for p in people.values()
            if matches(row, p, current_assignment(p, context), context)
        ]
        for row in bindings
    }
    sources = []
    for role in (
        RoleProfile.objects.select_related("group")
        .prefetch_related("permissions__content_type")
        .order_by("pk")
    ):
        operations = sorted({code(p) for p in role.permissions.all()} & OPERATIONS)
        if not operations:
            continue
        related = [b for b in bindings if b.role_id == role.pk]
        unresolved = ""
        if any(
            b.is_legacy_source
            or any(s.is_legacy_source or s.effect == "deny" for s in b.scopes.all())
            for b in related
        ):
            unresolved = "角色关联历史或明确拒绝来源，移除角色操作可能改变拒绝；不可自动应用"
        sources.append(
            dict(
                kind="role",
                id=role.pk,
                operations=operations,
                unresolved=unresolved,
                configuration=role_data(role),
                binding_ids=[b.pk for b in related],
                person_ids=sorted({pid for b in related for pid in members[b.pk]}),
            )
        )
    for binding in bindings:
        operations = sorted({code(s.permission) for s in binding.scopes.all()} & OPERATIONS)
        if operations:
            sources.append(
                dict(
                    kind="binding",
                    id=binding.pk,
                    operations=operations,
                    unresolved=_binding_unresolved(binding),
                    configuration=binding_data(binding),
                    role_id=binding.role_id,
                    person_ids=members[binding.pk],
                    scope_states=[
                        {
                            "id": row.pk,
                            "permission_code": code(row.permission),
                            "effect": row.effect,
                            "is_active": row.is_active,
                            "valid_from": row.valid_from,
                            "valid_until": row.valid_until,
                            "reason": row.reason,
                            "is_legacy_source": row.is_legacy_source,
                        }
                        for row in binding.scopes.all()
                    ],
                )
            )
    exceptions = list(
        PermissionScope.objects.filter(binding=None)
        .select_related("permission__content_type")
        .prefetch_related("departments", "people")
        .order_by("pk")
    )
    for row in exceptions:
        operation = code(row.permission)
        if operation in OPERATIONS:
            unresolved = (
                "明确拒绝不可移除"
                if row.effect == "deny"
                else "历史迁移来源只读"
                if row.is_legacy_source
                else ""
            )
            sources.append(
                dict(
                    kind="exception",
                    id=row.pk,
                    operations=[operation],
                    unresolved=unresolved,
                    configuration=exception_data(row),
                    person_ids=[row.person_id],
                )
            )
    groups = list(
        Group.objects.prefetch_related("permissions__content_type", "user_set").order_by("pk")
    )
    for group in groups:
        operations = sorted({code(p) for p in group.permissions.all()} & OPERATIONS)
        if operations:
            sources.append(
                dict(
                    kind="legacy_group",
                    id=group.pk,
                    operations=operations,
                    name=group.name,
                    user_ids=[u.pk for u in group.user_set.all()],
                    unresolved="原生Django来源无可无损保存的公开IAM接口；须单独审阅切换，不能按名称猜测",
                )
            )
    subjects = []
    relevant_group_ids = {s["id"] for s in sources if s["kind"] == "legacy_group"}
    role_group_ids = dict(RoleProfile.objects.values_list("pk", "group_id"))
    links = {link.user_id: pid for pid, link in context["links"].items()}
    for user in User.objects.prefetch_related("user_permissions__content_type", "groups").order_by(
        "pk"
    ):
        individual = sorted({code(p) for p in user.user_permissions.all()} & OPERATIONS)
        if individual:
            sources.append(
                dict(
                    kind="legacy_user",
                    id=user.pk,
                    operations=individual,
                    unresolved="原生Django个人来源需单独审阅切换；不自动删除个人例外",
                )
            )
        pid = links.get(user.pk)
        role_ids = sorted({b.role_id for b in bindings if pid in members[b.pk]})
        info = explanation(people[pid], now, context) if pid else None
        own = [s.pk for s in exceptions if s.person_id == pid and code(s.permission) in OPERATIONS]
        group_ids = [g.pk for g in user.groups.all()]
        source_group_ids = set(group_ids) & relevant_group_ids
        source_group_ids.update(role_group_ids[rid] for rid in role_ids)
        if (
            role_ids
            or own
            or individual
            or user.is_superuser
            or any(
                g.pk in group_ids and any(code(p) in OPERATIONS for p in g.permissions.all())
                for g in groups
            )
        ):
            subjects.append(
                dict(
                    user_id=user.pk,
                    person_id=pid,
                    is_active=user.is_active,
                    is_superuser=user.is_superuser,
                    role_ids=role_ids,
                    is_multi_role=len(source_group_ids) > 1,
                    legacy_group_ids=group_ids,
                    individual_source_ids=own,
                    legacy_individual_operations=individual,
                    operation_scopes={
                        o["permission_code"]: o["effective_scope"]
                        for o in info["operations"]
                        if o["permission_code"] in OPERATIONS
                    }
                    if info
                    else {},
                    login_ready=bool(info and info["login_ready"]),
                )
            )
    # Inventory all relevant records, explicitly mark exact default-template membership.
    # A template name is only a display hint; it never selects mutation targets.
    pm_group = next((g for g in groups if g.name == "ERP Project PM"), None)
    pm_users = sorted(u.pk for u in pm_group.user_set.all()) if pm_group else []
    pending = dict(
        quotations=list(
            ProjectQuote.objects.filter(status__in=["DRAFT", "RETURNED", "SUBMITTED"])
            .order_by("pk")
            .values("id", "status", "version", "project_id", "created_by_id", "submitted_by_id")
        ),
        child_applications=list(
            ProjectInitiationRequest.objects.filter(
                project_type="SUBPROJECT", status__in=["DRAFT", "RETURNED", "SUBMITTED"]
            )
            .order_by("pk")
            .values("id", "status", "version", "actor_id", "responsible_pm_id")
        ),
        tasks=list(
            ApprovalTask.objects.filter(
                status="PENDING",
                instance__approval_type__in=[
                    "PROJECT_QUOTATION",
                    "PROJECT_QUOTATION_AMENDMENT",
                    "PROJECT_INITIATION",
                ],
            )
            .order_by("pk")
            .values(
                "id",
                "initiator_id",
                "instance__approval_type",
                "instance__object_id",
                "round",
                "quotation_policy_version_id",
                "routing_version_id",
                "assignment_version",
            )
        ),
    )
    return dict(
        sources=sources,
        subjects=subjects,
        pending=pending,
        pm_default=dict(
            group_id=pm_group.pk if pm_group else None,
            user_ids=pm_users,
            retained_operations=["annotation.view_quotation"],
            not_granted_operations=sorted(OPERATIONS),
            existing_sources_unchanged=True,
        ),
        counts=dict(
            sources=len(sources),
            unresolved_sources=sum(bool(s["unresolved"]) for s in sources),
            subjects=len(subjects),
            multi_role_subjects=sum(s["is_multi_role"] for s in subjects),
            superusers=sum(s["is_superuser"] for s in subjects),
            pending_quotations=len(pending["quotations"]),
            pending_child_applications=len(pending["child_applications"]),
            pending_tasks=len(pending["tasks"]),
        ),
    )


def _pending_stamp(pending):
    import json

    return hashlib.sha256(json.dumps(_encode(pending), sort_keys=True).encode()).hexdigest()


@transaction.atomic
def preview_quotation_permission_transition(actor):
    actor = _actor(actor)
    lock_structure_mutation()
    actor = _actor(actor)
    stamp = _configuration_stamp()
    rows = _time_rows()
    times = _times(rows, timezone.now())
    revision = (
        AuthorizationRevision.objects.filter(pk=1).values_list("version", flat=True).first() or 0
    )
    data = _inventory()
    if (
        stamp != _configuration_stamp()
        or times != _times(rows, timezone.now())
        or revision
        != (
            AuthorizationRevision.objects.filter(pk=1).values_list("version", flat=True).first()
            or 0
        )
    ):
        raise HttpError(409, STALE)
    _actor(actor)
    token = signing.dumps(
        dict(
            actor=actor.pk,
            revision=revision,
            stamp=stamp,
            times=times,
            pending=_pending_stamp(data["pending"]),
        ),
        salt=SALT,
    )
    return _encode(data) | dict(
        revision=revision,
        fingerprint=token,
        semantics="仅限制明确选定来源；兼任、个人例外、管理员和其他来源可继续赋权。预览5分钟内有效。",
    )


def _change(source, change):
    if source["unresolved"]:
        raise HttpError(422, source["unresolved"])
    operations = change.get("operations")
    if (
        not isinstance(operations, list)
        or not operations
        or any(not isinstance(op, str) for op in operations)
        or len(set(operations)) != len(operations)
        or not set(operations) <= set(source["operations"])
    ):
        raise HttpError(422, "仅允许限制该来源中明确列出的报价/子项目操作")
    reason = change.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise HttpError(422, "每项来源变更须填写审阅原因")
    data = dict(source["configuration"])
    data.pop("is_legacy_source", None)
    data["reason"] = reason
    if source["kind"] == "role":
        data.pop("version")
        data.update(
            kind="role",
            permission_codes=[c for c in data["permission_codes"] if c not in operations],
        )
    elif source["kind"] == "binding":
        data["scopes"] = [s for s in data["scopes"] if s["permission_code"] not in operations]
    else:
        data["is_active"] = False
    return data


@transaction.atomic
def apply_quotation_permission_transition(actor, fingerprint, changes):
    from .. import services

    lock_structure_mutation()
    actor = _actor(actor)
    if not isinstance(fingerprint, str):
        raise HttpError(409, STALE)
    try:
        payload = signing.loads(fingerprint, salt=SALT, max_age=300)
    except (signing.BadSignature, TypeError):
        raise HttpError(409, STALE) from None
    revision = (
        AuthorizationRevision.objects.filter(pk=1).values_list("version", flat=True).first() or 0
    )
    inventory = _inventory()
    times = _time_rows()
    if (
        payload.get("actor") != actor.pk
        or payload.get("revision") != revision
        or payload.get("stamp") != _configuration_stamp()
        or payload.get("times") != _times(times, timezone.now())
        or payload.get("pending") != _pending_stamp(inventory["pending"])
    ):
        raise HttpError(409, STALE)
    if not isinstance(changes, list) or not changes or len(changes) > 100:
        raise HttpError(422, "须明确选择1至100项来源变更")
    sources = {(s["kind"], s["id"]): s for s in inventory["sources"]}
    selected, seen = [], set()
    for change in changes:
        if (
            not isinstance(change, dict)
            or set(change) != {"kind", "id", "operations", "reason"}
            or type(change["id"]) is not int
            or not isinstance(change["kind"], str)
        ):
            raise HttpError(422, "变更只接受来源kind/id/operations/reason")
        key = (change["kind"], change["id"])
        if key in seen or key not in sources:
            raise HttpError(422, "来源不存在或重复")
        seen.add(key)
        selected.append(_change(sources[key], change))
    selected_roles = {d["id"] for d in selected if d["kind"] == "role"}
    if any(d["kind"] == "binding" and d["role_id"] in selected_roles for d in selected):
        raise HttpError(422, "同一批不能同时限制角色及其绑定，请分别审阅")
    results = []
    for data in selected:
        # Each save advances revision. Preview the next exact change only now.
        preview = services.authorization_preview(actor, data)
        result = services.authorization_save(
            actor, data | {"preview_token": preview["preview_token"]}
        )
        results.append(result | dict(kind=data["kind"], affected_count=preview["affected_count"]))
    if payload["times"] != _times(times, timezone.now()):
        raise HttpError(409, STALE)
    _actor(actor)
    signing.loads(fingerprint, salt=SALT, max_age=300)
    record_business_operation(
        actor=actor,
        action="authorization.quotation_permission_transition",
        object_type="authorization",
        object_id=1,
        before={
            "configuration": {
                "fingerprint_digest": hashlib.sha256(fingerprint.encode()).hexdigest(),
                "revision": revision,
            }
        },
        after={"configuration": {"changes": changes, "results": results}},
        reason="显式报价授权收敛",
    )
    return dict(applied_count=len(results), revision=results[-1]["revision"], results=results)
