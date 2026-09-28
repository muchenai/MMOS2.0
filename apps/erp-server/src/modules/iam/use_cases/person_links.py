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


def require_link_admin(actor):
    if not actor.is_active or not actor.has_perm("iam.manage_person_links"):
        raise PermissionDenied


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


def user_options(actor, *, search="", offset=0, limit=50):
    require_link_admin(actor)
    query = LoginGrant.objects.filter(
        is_active=True,
        user__is_active=True,
        tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
    ).filter(Q(display_name__icontains=search) | Q(employee_no__icontains=search))
    return {
        "count": query.count(),
        "items": list(
            query.order_by("id").values(
                "user_id",
                "display_name",
                "employee_no",
                person_id=F("user__userpersonlink__person_id"),
            )[offset : offset + limit]
        ),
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
    return {"user_id": user_id, "person_id": person_id}
