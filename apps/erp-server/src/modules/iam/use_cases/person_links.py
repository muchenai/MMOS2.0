import logging

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.hr.models import Person
from modules.organization.services import lock_structure_mutation

from ..models import FeishuIdentity, LoginGrant, User, UserPersonLink
from ..read_scope import memoized_read

logger = logging.getLogger(__name__)


def _sync_sso_person_mapping_best_effort(person_id, *, actor):
    from modules.integration.services import queue_person_avatars, sync_person_mapping_from_sso

    try:
        with transaction.atomic():
            result = sync_person_mapping_from_sso(person_id, actor=actor, lock_structure=False)
    except Exception:
        logger.warning("Best-effort SSO person mapping sync failed person_id=%s", person_id)
        return
    if result.status == "conflict":
        logger.warning(
            "Best-effort SSO person mapping sync conflict person_id=%s reason=%s",
            person_id,
            result.reason,
        )
    elif result.status in {"created", "updated", "unchanged"}:
        queue_person_avatars([person_id])


def require_link_admin(actor):
    from .business_authorization import business_permissions_enabled, require_business_permission

    if business_permissions_enabled():
        return require_business_permission(actor, "iam.manage_person_links")
    if not actor.is_active or not actor.has_perm("iam.manage_person_links"):
        raise PermissionDenied


@memoized_read
def active_person_id(actor):
    if not actor.is_active:
        return None
    return (
        UserPersonLink.objects.filter(
            user=actor,
            person__status="ACTIVE",
            person__person_type="INTERNAL",
            person__employee_no=F("user__logingrant__employee_no"),
            user__logingrant__is_active=True,
            user__logingrant__tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
        )
        .values_list("person_id", flat=True)
        .first()
    )


def active_person_ids(actors):
    """Exact active_person_id semantics in one call-local read for a set of users."""

    ids = {actor.pk for actor in actors if actor.is_active}
    return dict(
        UserPersonLink.objects.filter(
            user_id__in=ids,
            person__status="ACTIVE",
            person__person_type="INTERNAL",
            person__employee_no=F("user__logingrant__employee_no"),
            user__logingrant__is_active=True,
            user__logingrant__tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
        ).values_list("user_id", "person_id")
    )


def user_options(actor, *, search="", offset=0, limit=50):
    from .display_names import user_display_names

    require_link_admin(actor)
    query = LoginGrant.objects.filter(
        is_active=True,
        user__is_active=True,
        tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
    ).filter(
        Q(display_name__icontains=search)
        | Q(employee_no__icontains=search)
        | Q(user__userpersonlink__person__name__icontains=search)
    )
    items = list(
        query.order_by("id").values(
            "user_id",
            "display_name",
            "employee_no",
            person_id=F("user__userpersonlink__person_id"),
        )[offset : offset + limit]
    )
    names = user_display_names(row["user_id"] for row in items)
    for row in items:
        row["display_name"] = names[row["user_id"]]
    return {
        "count": query.count(),
        "items": items,
    }


def person_link_options(actor, *, search="", offset=0, limit=50):
    require_link_admin(actor)
    granted_numbers = LoginGrant.objects.filter(
        is_active=True,
        user__is_active=True,
        tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
    ).values("employee_no")
    query = (
        Person.objects.filter(
            status="ACTIVE",
            person_type="INTERNAL",
            employee_no__in=granted_numbers,
        )
        .filter(Q(name__icontains=search) | Q(employee_no__icontains=search))
        .order_by("pk")
    )
    return {
        "count": query.count(),
        "items": [
            {"id": row.pk, "label": f"{row.name} · {row.employee_no}"}
            for row in query[offset : offset + limit]
        ],
    }


@transaction.atomic
def link_person(actor, *, user_id, person_id):
    require_link_admin(actor)
    lock_structure_mutation()
    grant = get_object_or_404(LoginGrant.objects.select_for_update(), user_id=user_id)
    # Lock user state without blocking actor FK KEY SHARE locks from project/audit
    # inserts that may already hold this Person. The user's key is never changed here.
    user = get_object_or_404(User.objects.select_for_update(no_key=True), pk=user_id)
    person = get_object_or_404(Person.objects.select_for_update(), pk=person_id)
    identities = FeishuIdentity.objects.filter(
        user=user, is_active=True, app_id=settings.FEISHU_CLIENT_ID
    )
    if (
        not user.is_active
        or user.is_integration_principal
        or user.integration_authorities.exists()
        or not grant.is_active
        or person.status != "ACTIVE"
        or person.person_type != "INTERNAL"
        or not person.employee_no
        or person.employee_no != grant.employee_no
        or grant.tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS
        or not identities.exists()
        or identities.exclude(tenant_key=grant.tenant_key, employee_no=person.employee_no).exists()
    ):
        raise HttpError(409, "人员与有效飞书身份及登录授权不一致")
    existing = UserPersonLink.objects.filter(Q(user=user) | Q(person=person)).first()
    if existing:
        if existing.user_id == user_id and existing.person_id == person_id:
            _sync_sso_person_mapping_best_effort(person.pk, actor=actor)
            return {"user_id": user_id, "person_id": person_id}
        raise HttpError(409, "用户或人员已经关联，不允许覆盖")
    try:
        with transaction.atomic():
            link = UserPersonLink.objects.create(user=user, person=person, created_by=actor)
    except IntegrityError:
        raise HttpError(409, "用户或人员已经关联") from None
    record_business_operation(
        actor=actor,
        action="person_link.created",
        object_type="person_link",
        object_id=link.pk,
        after={"user_id": user_id, "person_id": person_id},
    )
    _sync_sso_person_mapping_best_effort(person.pk, actor=actor)
    return {"user_id": user_id, "person_id": person_id}
