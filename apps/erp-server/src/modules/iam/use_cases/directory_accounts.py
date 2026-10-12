"""Provision directory identities only for unambiguous, active ERP people."""

from collections import Counter
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from ninja.errors import HttpError

from modules.audit.services import record_business_operation, record_security_event
from modules.hr.models import Person
from modules.organization.services import lock_structure_mutation

from ..models import FeishuIdentity, LoginGrant, User, UserPersonLink
from .business_authorization import business_authorization_summary, business_permissions_enabled

DIRECTORY_SYNC_OPERATIONS = (
    "hr.view_people",
    "hr.create_person",
    "hr.edit_person",
    "hr.set_person_status",
    "hr.view_assignment_history",
    "hr.change_primary_assignment",
    "organization.view_departments",
    "organization.create_department",
    "organization.edit_department",
    "organization.reparent_department",
    "organization.set_department_status",
    "organization.view_positions",
    "organization.create_position",
    "organization.edit_position",
    "organization.set_position_status",
)


def directory_sync_eligible(actor, *, scopes=None) -> bool:
    """Shared exact migrated conjunction; no legacy grants in granular mode."""
    if business_permissions_enabled():
        if scopes is None:
            scopes = business_authorization_summary(actor, granular=True)["scopes"]
        return all(scopes[code] == "all" for code in DIRECTORY_SYNC_OPERATIONS)
    return bool(
        actor
        and actor.is_active
        and all(
            actor.has_perm(code)
            for code in (
                "hr.manage_people",
                "hr.manage_assignment",
                "organization.manage_structure",
            )
        )
    )


@transaction.atomic
def sync_directory_accounts(actor, *, tenant_key, app_id, records):
    if (
        not directory_sync_eligible(actor)
        or tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS
        or app_id != settings.FEISHU_CLIENT_ID
    ):
        raise PermissionDenied
    lock_structure_mutation()
    if not directory_sync_eligible(actor):
        raise PermissionDenied
    if business_permissions_enabled():
        raise HttpError(503, "旧 raw-records 开通入口已停用，请使用独立账号确认")
    counts = Counter()
    employee_counts = Counter(row.get("employee_no") for row in records if row.get("employee_no"))
    open_id_counts = Counter(row.get("open_id") for row in records if row.get("open_id"))
    for row in records:
        employee_no, open_id = row.get("employee_no"), row.get("open_id")
        if row.get("status") != "ACTIVE" or not employee_no or not open_id:
            counts["skipped_inactive_or_missing"] += 1
            continue
        if employee_counts[employee_no] != 1 or open_id_counts[open_id] != 1:
            counts["conflict"] += 1
            continue
        person = Person.objects.filter(
            employee_no=employee_no, person_type="INTERNAL", status="ACTIVE"
        ).first()
        if person is None:
            counts["person_missing"] += 1
            continue
        grant = (
            LoginGrant.objects.select_related("user")
            .filter(tenant_key=tenant_key, employee_no=employee_no)
            .first()
        )
        identity = FeishuIdentity.objects.filter(
            app_id=app_id, tenant_key=tenant_key, open_id=open_id
        ).first()
        person_link = UserPersonLink.objects.filter(person=person).first()
        if grant:
            user = grant.user
            if user.is_integration_principal or user.integration_authorities.exists():
                counts["conflict"] += 1
                continue
            if not grant.is_active or not user.is_active:
                counts["disabled"] += 1
                continue
        else:
            user = None
        if (
            (
                identity
                and (
                    not identity.is_active
                    or not user
                    or identity.user_id != user.pk
                    or identity.employee_no != employee_no
                )
            )
            or (
                user
                and FeishuIdentity.objects.filter(app_id=app_id, tenant_key=tenant_key, user=user)
                .exclude(open_id=open_id)
                .exists()
            )
            or (person_link and (not user or person_link.user_id != user.pk))
            or (user and UserPersonLink.objects.filter(user=user).exclude(person=person).exists())
        ):
            counts["conflict"] += 1
            continue
        if not grant:
            user = User(username=f"feishu_{uuid4().hex}")
            user.set_unusable_password()
            user.save()
            grant = LoginGrant.objects.create(
                user=user,
                tenant_key=tenant_key,
                employee_no=employee_no,
                display_name=row.get("name", "")[:128] or employee_no,
            )
            record_security_event("access_provisioned", actor=actor, target_user=user)
            counts["accounts_created"] += 1
        if not identity:
            FeishuIdentity.objects.create(
                user=user,
                app_id=app_id,
                tenant_key=tenant_key,
                open_id=open_id,
                employee_no=employee_no,
            )
            record_security_event("identity_bound", actor=actor, target_user=user)
            counts["identities_bound"] += 1
        if not person_link:
            link = UserPersonLink.objects.create(user=user, person=person, created_by=actor)
            record_business_operation(
                actor=actor,
                action="person_link.created",
                object_type="person_link",
                object_id=link.pk,
                after={"user_id": user.pk, "person_id": person.pk},
            )
            counts["people_linked"] += 1
        counts["ready"] += 1
    return dict(counts)
