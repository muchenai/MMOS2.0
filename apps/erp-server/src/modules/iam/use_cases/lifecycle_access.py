"""访问边界按 HR 接受的离职计划即时判断，Worker 延迟不延长 Session 权限。"""

from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from modules.audit.services import record_security_event
from modules.hr.models import EmploymentAssignment, PersonnelChange
from modules.organization.services import lock_structure_mutation

from ..models import LoginGrant, User, UserPersonLink

BJ = ZoneInfo("Asia/Shanghai")
SUPERSEDED_ERROR = "superseded_by_later_assignment"


def _accepted_resignations():
    """Verified, uncanceled plans for the current tenure: their cutoff is the access boundary."""
    active_primary_assignments = EmploymentAssignment.objects.filter(
        person_id=OuterRef("person_id"),
        is_primary=True,
        status="ACTIVE",
        effective_to__isnull=True,
        person__employment_status__in=("EMPLOYED", "LEAVING"),
    )
    later_active_assignment = active_primary_assignments.filter(
        effective_from__gt=OuterRef("_effective_date_bj")
    )
    rehire_after_applied = active_primary_assignments.filter(
        effective_from__gte=OuterRef("_effective_date_bj")
    )
    return (
        PersonnelChange.objects.annotate(
            _effective_date_bj=TruncDate("effective_at", tzinfo=BJ),
        )
        .filter(
            change_type="RESIGNATION",
            source_event__provider="FEISHU_APPROVAL_V1",
            source_event__verified_at__isnull=False,
            approval_evidence__isnull=False,
        )
        .exclude(status="CANCELED")
        .exclude(error_code=SUPERSEDED_ERROR)
        .exclude(Exists(later_active_assignment))
        .exclude(Q(status="APPLIED") & Exists(rehire_after_applied))
    )


def _access_ended_changes(now):
    return _accepted_resignations().filter(access_cutoff_at__lte=now)


def access_ended_person_ids(now):
    return _access_ended_changes(now).values_list("person_id", flat=True)


def resignation_pending_person_ids(now):
    """Accepted resignations whose access cutoff is still ahead.

    The same plans as ``_access_ended_changes``, split at the cutoff. A plan held for
    review keeps its accepted cutoff, so it keeps existing rights until then too. A
    LEAVING person without such a plan cannot place the boundary and stays ineligible.
    """
    return (
        _accepted_resignations()
        .filter(access_cutoff_at__gt=now)
        .values_list("person_id", flat=True)
    )


def existing_rights_employment(now):
    """Person filter for an actor's own existing rights where a module checks employment.

    In service, or LEAVING inside an accepted resignation before its cutoff. Choosing
    people for new work keeps filtering on EMPLOYED.

    It only replaces an ``employment_status="EMPLOYED"`` filter and is narrower than
    ``employee_valid``: it does not accept an empty employment status, and it does not
    by itself exclude a person whose access already ended (for example an EMPLOYED
    person whose late resignation awaits application). Callers keep their IAM scope
    checks, which apply the access cutoff.
    """
    return Q(employment_status="EMPLOYED") | Q(
        employment_status="LEAVING", pk__in=resignation_pending_person_ids(now)
    )


def access_ended_user_ids(now):
    """Exact source tenant + employee grants also fence pre-provisioned accounts."""
    matching = LoginGrant.objects.filter(
        Exists(
            _access_ended_changes(now).filter(
                person__employee_no=OuterRef("employee_no"),
                source_event__config__tenant__tenant_key=OuterRef("tenant_key"),
            )
        )
    ).values_list("user_id", flat=True)
    return User.objects.filter(
        Q(userpersonlink__person_id__in=access_ended_person_ids(now)) | Q(pk__in=matching),
        is_integration_principal=False,
        integration_authorities__isnull=True,
    ).values_list("pk", flat=True)


def linked_person_blocked_user_ids(now):
    """Linked users whose Person is inactive, external, pending onboarding, left, or leaving."""
    return UserPersonLink.objects.filter(
        ~Q(person__status="ACTIVE")
        | ~Q(person__person_type="INTERNAL")
        | Q(person__employment_status__in=("LEFT", "PENDING_ONBOARDING"))
        | (
            Q(person__employment_status="LEAVING")
            & ~Q(person_id__in=resignation_pending_person_ids(now))
        )
    ).values_list("user_id", flat=True)


def person_access_ended(user_id):
    from .active_users import user_access_ended

    return user_access_ended(user_id)


def linked_person_access_blocked(user_id):
    from .active_users import user_person_blocked

    return user_person_blocked(user_id)


@transaction.atomic
def revoke_resigned_person_access(change_id):
    from .integration_authorization import require_integration_operation

    lock_structure_mutation()
    change = PersonnelChange.objects.select_related(
        "person", "approval_evidence__authority", "source_event__config__tenant"
    ).get(pk=change_id)
    if (
        change.change_type != "RESIGNATION"
        or change.status != "APPLIED"
        or change.applied_at is None
        or change.effective_at > timezone.now()
        or change.person.employment_status != "LEFT"
        or change.approval_evidence_id is None
        or change.source_event.provider != "FEISHU_APPROVAL_V1"
        or change.source_event.verified_at is None
    ):
        raise PermissionDenied
    grant = change.approval_evidence.authority
    actor = require_integration_operation(
        principal_user_id=grant.principal_id,
        app_id=change.source_event.app_id,
        tenant_key=change.source_event.config.tenant.tenant_key,
        company_id=change.person.company_id,
        operation="RESIGNATION",
        expected_version=change.approval_evidence.authority_version,
    )
    tenant_key = change.source_event.config.tenant.tenant_key
    employee_no = change.person.employee_no
    linked = set(
        UserPersonLink.objects.filter(person_id=change.person_id).values_list("user_id", flat=True)
    )
    matching = set(
        LoginGrant.objects.filter(tenant_key=tenant_key, employee_no=employee_no).values_list(
            "user_id", flat=True
        )
    )
    ids = linked | matching
    if UserPersonLink.objects.filter(user_id__in=ids).exclude(person_id=change.person_id).exists():
        raise PermissionDenied("账号已关联其他人员，需要人工核实")
    for user_id in sorted(ids):
        # 与现有登录一致：先授权，再 User。绑定本身保留供历史追溯。
        grants = list(LoginGrant.objects.select_for_update().filter(user_id=user_id))
        if any(g.tenant_key != tenant_key or g.employee_no != employee_no for g in grants):
            raise PermissionDenied("关联账号与人员工号或租户不一致")
        user = User.objects.select_for_update().get(pk=user_id)
        if user.is_integration_principal or user.integration_authorities.exists():
            raise PermissionDenied
        if user.is_active or any(item.is_active for item in grants):
            LoginGrant.objects.filter(user_id=user_id).update(
                is_active=False, updated_at=timezone.now()
            )
            User.objects.filter(pk=user_id).update(
                is_active=False, auth_version=F("auth_version") + 1
            )
            record_security_event("access_disabled", actor=actor, target_user=user)
