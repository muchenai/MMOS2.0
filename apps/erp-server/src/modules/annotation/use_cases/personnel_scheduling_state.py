"""Shared date, eligibility, audit, and occupation rules for personnel scheduling."""

import json
from contextlib import suppress
from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import URLValidator
from django.db import OperationalError, transaction
from django.db.models import F, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from modules.annotation.models import (
    AcceptanceBatch,
    PersonnelArrangement,
    PersonnelManagementPeriod,
    PersonnelScheduleEvent,
    PersonnelScheduleEvidence,
    Project,
    ProjectMember,
)
from modules.annotation.models.personnel_scheduling import EFFECTIVE_SECONDMENT_STATUSES
from modules.annotation.project_status import ProjectStatus
from modules.audit.services import record_business_operation
from modules.hr.models import Person
from modules.hr.services import scheduling_employment_category

from .personnel_scheduling import (
    SchedulingConflict,
    SchedulingProjectBusy,
    SchedulingVerificationRequired,
    SchedulingVersionConflict,
    execute_personnel_batch,
)
from .personnel_scheduling_access import active_schedule_actor, personnel_schedule_project

BUSINESS_ZONE = ZoneInfo("Asia/Shanghai")
TRANSFER_EVIDENCE_SOURCE = "personnel_transfer"
OUTPUT_EVIDENCE_SOURCE = "project_output"
REST_EVIDENCE_SOURCE = "personnel_rest"
# 办理当时读取的人员主库员工类型与直属经理；只由本模块生成，不接受调用方传入。
EMPLOYMENT_TYPE_EVIDENCE_SOURCE = "hr_employment_type"
PERSON_MANAGER_EVIDENCE_SOURCE = "hr_person_manager"
# 可接收新安排的项目状态，必须与 TERMINAL_PROJECT_STATUSES 不相交（交付完成也是终态）。
WORK_PROJECT_STATUSES = {
    ProjectStatus.ESTABLISHED,
    ProjectStatus.WAITING_START,
    ProjectStatus.OPERATING,
    ProjectStatus.STAGE_DELIVERED,
    ProjectStatus.FINAL_DELIVERED,
    ProjectStatus.ACCEPTING,
    ProjectStatus.SETTLING,
}


def schedule_today():
    return timezone.localdate(timezone=BUSINESS_ZONE)


def day_start(day):
    return datetime.combine(day, time.min, BUSINESS_ZONE)


def schedule_date(value):
    if type(value) is date:
        return value
    if not isinstance(value, str):
        raise ValueError("missing business date")
    return date.fromisoformat(value)


def covering_day(query, day):
    return query.filter(starts_on__lte=day).filter(Q(ends_on__isnull=True) | Q(ends_on__gte=day))


def effective_management_periods(person_id):
    return PersonnelManagementPeriod.objects.filter(person_id=person_id, superseded_at__isnull=True)


def actual_intern_rests(person_id):
    return PersonnelArrangement.objects.filter(person_id=person_id, kind="LEAVE").filter(
        Q(status__in=("ACTIVE", "CLAIMED"), restored_on__isnull=True)
        | Q(status="RESTORED", restored_on__gt=F("starts_on"))
    )


def effective_rest_mode(arrangement) -> str:
    if arrangement.kind != "LEAVE":
        return ""
    return "PLANNED" if arrangement.rest_mode == "PLANNED" else "DIRECT"


@dataclass(frozen=True)
class LiveManagement:
    """Live management ownership backed by hr.Person.manager (and optional matching period)."""

    person_id: int
    manager_id: int
    evidence_id: int
    evidence: PersonnelScheduleEvidence
    period: PersonnelManagementPeriod | None = None

    @property
    def pk(self):
        return self.period.pk if self.period is not None else None

    @property
    def version(self):
        return self.period.version if self.period is not None else 0

    @property
    def starts_on(self):
        return self.period.starts_on if self.period is not None else None

    @property
    def ends_on(self):
        return self.period.ends_on if self.period is not None else None

    @property
    def confirmed_by_id(self):
        return self.period.confirmed_by_id if self.period is not None else None

    @property
    def confirmed_at(self):
        return self.period.confirmed_at if self.period is not None else None


def person_manager_evidence(person):
    """Record the person-master direct manager (hr.Person.manager) an action relied on."""
    if person.manager_id is None:
        raise SchedulingVerificationRequired("MANAGEMENT_UNVERIFIED")
    snapshot = {"person_id": person.pk, "manager_id": person.manager_id}
    evidence, _ = PersonnelScheduleEvidence.objects.get_or_create(
        source_system=PERSON_MANAGER_EVIDENCE_SOURCE,
        source_key=str(person.pk),
        source_version=str(person.manager_id),
        defaults={"snapshot": snapshot, "verified": True},
    )
    if not evidence.verified or evidence.snapshot != snapshot:
        raise SchedulingConflict("MANAGER_EVIDENCE_CONFLICT")
    return evidence


def live_management_for(person, day=None):
    """当前及未来调配直接读取人员主库直属经理（hr.Person.manager）。

    若当日存在唯一已核实且与主库直属经理一致的 PersonnelManagementPeriod，
    一并附带以便延续版本与区间边界校验；若不存在期间（或主库已变更经理），
    直接以人员主库直属经理与 hr_person_manager 凭据为准。
    """
    if person.manager_id is None:
        raise SchedulingVerificationRequired("MANAGEMENT_UNVERIFIED")
    day = day or schedule_today()
    periods = list(
        covering_day(effective_management_periods(person.pk), day).select_related("evidence")[:2]
    )
    if (
        len(periods) == 1
        and periods[0].evidence.verified
        and periods[0].manager_id == person.manager_id
    ):
        period = periods[0]
        return LiveManagement(
            person_id=person.pk,
            manager_id=person.manager_id,
            evidence_id=period.evidence_id,
            evidence=period.evidence,
            period=period,
        )
    evidence = person_manager_evidence(person)
    return LiveManagement(
        person_id=person.pk,
        manager_id=person.manager_id,
        evidence_id=evidence.pk,
        evidence=evidence,
        period=None,
    )


def management_on(person_id, day):
    periods = list(
        covering_day(effective_management_periods(person_id), day).select_related("evidence")[:2]
    )
    if len(periods) != 1 or not periods[0].evidence.verified:
        raise SchedulingVerificationRequired("MANAGEMENT_UNVERIFIED")
    return periods[0]


def is_person_managed_by_project_scheduling(person_id: int) -> bool:
    """判定人员当前是否属于由项目调配管理归属的一线交付人员（全职/实习生）。

    满足以下全部条件时返回 True（人事端应锁定直属经理为只读）：
    1. 有效内部在职/离职中员工（INTERNAL + ACTIVE + employment_status in {EMPLOYED, LEAVING}）；
    2. 用工类型映射为 FULL_TIME 或 INTERN；
    3. 存在有效项目调配纳管事实（未失效 PersonnelManagementPeriod、当前在项内部 ProjectMember，
       或有效/已确认的 WORK / LEAVE / EXTRACT / TRANSFER / SECONDMENT / RELEASE 安排）；
    4. 本人不是任何项目的项目经理（Project.pm）或启用部门的部门负责人（Organization.manager_user）。
    """
    from modules.organization.models import Organization

    person = (
        Person.objects.filter(pk=person_id)
        .only("pk", "person_type", "status", "employment_status", "employment_type")
        .first()
    )
    if (
        person is None
        or person.person_type != "INTERNAL"
        or person.status != "ACTIVE"
        or person.employment_status not in ("EMPLOYED", "LEAVING")
        or scheduling_employment_category(person.employment_type) not in ("FULL_TIME", "INTERN")
    ):
        return False
    if Project.objects.filter(pm_id=person_id).exists():
        return False
    if Organization.objects.filter(
        deleted_at__isnull=True,
        status="ACTIVE",
        manager_user__userpersonlink__person_id=person_id,
    ).exists():
        return False
    today = schedule_today()
    return (
        effective_management_periods(person_id)
        .filter(Q(ends_on__isnull=True) | Q(ends_on__gte=today))
        .exists()
        or active_memberships(person_id).exists()
        or PersonnelArrangement.objects.filter(
            person_id=person_id,
            kind__in=("WORK", "LEAVE", "EXTRACT", "TRANSFER", "SECONDMENT", "RELEASE"),
            status__in=("CONFIRMED", "ACTIVE", "CLAIMED", "PUBLISHED"),
        )
        .filter(~Q(kind="WORK") | Q(ends_on__isnull=True) | Q(ends_on__gte=today))
        .exists()
    )


def require_scheduling_employment(person):
    if person.person_type != "INTERNAL" or person.status != "ACTIVE" or not person.employee_no:
        raise SchedulingConflict("PERSON_INELIGIBLE")
    if person.employment_status is None:
        raise SchedulingVerificationRequired("EMPLOYMENT_UNVERIFIED")
    if person.employment_status != Person.EmploymentStatus.EMPLOYED:
        raise SchedulingConflict("PERSON_INELIGIBLE")


def scheduling_classification(person):
    """当前和以后的办理按人员主库员工类型的当前值确定人员类型。"""
    return scheduling_employment_category(person.employment_type)


def require_scheduling_person(person, classification, *, day=None):
    require_scheduling_employment(person)
    # 当前和以后的办理以人员主库直属经理（hr.Person.manager）与员工类型为准。
    management = live_management_for(person, day or schedule_today())
    current = scheduling_classification(person)
    if current == "UNKNOWN":
        raise SchedulingVerificationRequired("CLASSIFICATION_UNVERIFIED")
    if current != classification:
        raise SchedulingConflict("CLASSIFICATION_INELIGIBLE")
    return management


def employment_type_evidence(person):
    """Record the person-master employment type an action relied on.

    The same raw value reuses one row, so replays and repeated actions stay idempotent.
    """
    value = person.employment_type
    classification = scheduling_classification(person)
    if classification == "UNKNOWN":
        raise SchedulingVerificationRequired("CLASSIFICATION_UNVERIFIED")
    snapshot = {"employment_source_value": value, "classification": classification}
    evidence, _ = PersonnelScheduleEvidence.objects.get_or_create(
        source_system=EMPLOYMENT_TYPE_EVIDENCE_SOURCE,
        source_key=str(person.pk),
        source_version=value,
        defaults={"snapshot": snapshot, "verified": True},
    )
    if not evidence.verified or evidence.snapshot != snapshot:
        raise SchedulingConflict("CLASSIFICATION_EVIDENCE_CONFLICT")
    return evidence


def effective_secondments(person_id):
    return PersonnelArrangement.objects.filter(
        person_id=person_id, kind="SECONDMENT", status__in=EFFECTIVE_SECONDMENT_STATUSES
    )


# 当前办理的短期使用（借调）到期不自动结束，须借入方主动归还；历史补办的借调仍按截止日结束。
UNRETURNED_SECONDMENT_STATUSES = ("CONFIRMED", "ACTIVE")
LIVE_SECONDMENT = ~Q(source__has_key="historical_evidence")


def unreturned_secondments(person_id):
    """确认后、归还或取消前的当前借调；计划截止日已过也继续占用此人。"""
    return PersonnelArrangement.objects.filter(
        LIVE_SECONDMENT,
        person_id=person_id,
        kind="SECONDMENT",
        status__in=UNRETURNED_SECONDMENT_STATUSES,
    )


def arrangement_conflict(plan):
    if plan is None:
        return None
    return {
        "kind": plan.kind,
        "status": plan.status,
        "project_name": plan.project.project_name,
        "starts_on": plan.starts_on.isoformat(),
        "ends_on": plan.ends_on.isoformat() if plan.ends_on else None,
    }


def find_secondment_conflict(
    person_id, starts_on, ends_on=None, *, exclude=None, booking=True, unreturned_only=False
):
    """Return (code, conflict_summary) blocking [starts_on, ends_on], or (None, None).

    Planned intervals still overlap as SECONDMENT_OVERLAP. A new booking is also refused
    while any current loan is unreturned. Other checks (historical backfill, starting an
    existing plan) treat an unreturned active loan as held from its start until returned.
    """
    base = (
        unreturned_secondments(person_id) if unreturned_only else effective_secondments(person_id)
    )
    loans = base.select_related("project")
    if exclude is not None:
        loans = loans.exclude(pk=exclude)
    window = loans if ends_on is None else loans.filter(starts_on__lte=ends_on)
    overlapping = (
        window.filter(Q(ends_on__isnull=True) | Q(ends_on__gte=starts_on))
        .order_by("starts_on", "pk")
        .first()
    )
    if overlapping is not None:
        return "SECONDMENT_OVERLAP", arrangement_conflict(overlapping)
    held = (
        loans.filter(status__in=UNRETURNED_SECONDMENT_STATUSES)
        if booking
        else window.filter(status="ACTIVE")
    )
    unreturned = held.filter(LIVE_SECONDMENT).order_by("starts_on", "pk").first()
    if unreturned is not None:
        return "LOAN_NOT_RETURNED", arrangement_conflict(unreturned)
    return None, None


def secondment_conflicts(person_id, starts_on, ends_on=None, *, exclude=None, booking=True):
    """Return the code blocking an occupation of [starts_on, ends_on], or None."""
    return find_secondment_conflict(
        person_id, starts_on, ends_on, exclude=exclude, booking=booking
    )[0]


def covering_secondments(query, day):
    """Loans covering day; an unreturned current loan stays on its project past its plan."""
    return query.filter(starts_on__lte=day).filter(
        Q(ends_on__isnull=True) | Q(ends_on__gte=day) | (Q(status="ACTIVE") & LIVE_SECONDMENT)
    )


def source_dict(value) -> dict:
    """Safely normalize PersonnelArrangement.source JSONField to a dict."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("{"):
            with suppress(ValueError, TypeError):
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    return parsed
    return {}


def is_overdue_loan(plan, day=None):
    """A current loan whose planned end has passed but which has not been returned."""
    return (
        plan.kind == "SECONDMENT"
        and plan.status == "ACTIVE"
        and "historical_evidence" not in source_dict(plan.source)
        and plan.ends_on is not None
        and plan.ends_on < (day or schedule_today())
    )


def loan_return_fields(plan, day=None) -> dict:
    """Return planned/actual return dates, return_mode, overdue flag, and overdue_days for loans."""
    if plan.kind != "SECONDMENT":
        return {}
    today = day or schedule_today()
    source = source_dict(plan.source)
    raw_planned = source.get("planned_ends_on")
    planned = None
    if isinstance(raw_planned, (str, date)) and raw_planned:
        with suppress(ValueError):
            planned = schedule_date(raw_planned)
    if planned is None:
        planned = plan.ends_on
    raw_actual = source.get("actual_returned_on")
    actual = None
    if isinstance(raw_actual, (str, date)) and raw_actual:
        with suppress(ValueError):
            actual = schedule_date(raw_actual)
    if actual is None and plan.status in {"RETURNED", "ENDED"}:
        actual = plan.ends_on
    return_mode = str(source.get("return_mode") or "")
    if not return_mode:
        if "historical_evidence" in source and plan.status == "ENDED":
            return_mode = "HISTORICAL_BACKFILL"
        elif plan.status == "RETURNED":
            return_mode = "MANUAL_RETURN"
    overdue = is_overdue_loan(plan, today)
    overdue_days = None
    if overdue and planned is not None and today > planned:
        overdue_days = (today - planned).days
    elif actual is not None and planned is not None and actual > planned:
        overdue_days = (actual - planned).days
    return {
        "overdue": overdue,
        "planned_ends_on": planned,
        "actual_returned_on": actual,
        "return_mode": return_mode,
        "overdue_days": overdue_days,
    }


def active_memberships(person_id):
    return ProjectMember.objects.filter(
        person_id=person_id,
        member_type=ProjectMember.MemberType.INTERNAL,
        status="ACTIVE",
        exited_at__isnull=True,
    )


def active_memberships_on(person_id, day):
    return (
        active_memberships(person_id)
        .alias(joined_on=TruncDate("joined_at", tzinfo=BUSINESS_ZONE))
        .filter(joined_on__lte=day)
    )


def has_work_project(person_id, project_id, day):
    if active_memberships_on(person_id, day).filter(project_id=project_id).exists():
        return True
    return covering_day(
        PersonnelArrangement.objects.filter(
            kind="WORK", person_id=person_id, project_id=project_id, status__in=["ACTIVE", "ENDED"]
        ),
        day,
    ).exists()


def require_work_project(project, starts_on, *, current_version=0):
    accepted = AcceptanceBatch.objects.filter(project=project, is_final=True, status="ACCEPTED")
    now = timezone.now()
    today = timezone.localdate(now, timezone=BUSINESS_ZONE)
    unverified = False
    for flow, effective_at, confirmed_on, evidence_url in accepted.values_list(
        "workflow_version", "effective_at", "confirmed_on", "evidence_url"
    ):
        if flow == 2 and effective_at is not None and effective_at <= now:
            raise SchedulingConflict("PROJECT_INELIGIBLE", current_version=current_version)
        if flow == 1 and confirmed_on is not None and confirmed_on <= today:
            try:
                URLValidator(schemes=["http", "https"])(evidence_url)
            except ValidationError:
                pass
            else:
                raise SchedulingConflict("PROJECT_INELIGIBLE", current_version=current_version)
        unverified = True
    if unverified:
        raise SchedulingVerificationRequired(
            "FINAL_ACCEPTANCE_UNVERIFIED", current_version=current_version
        )
    if project.status not in WORK_PROJECT_STATUSES or (
        project.started_on and project.started_on > starts_on
    ):
        raise SchedulingConflict("PROJECT_INELIGIBLE", current_version=current_version)


def lock_schedule_projects(*project_ids):
    # Project role edits can hold a project row while locking the same person.
    # Never wait for that project while scheduling already holds the person lock.
    try:
        with transaction.atomic():
            list(
                Project.objects.select_for_update(no_key=True, nowait=True)
                .filter(pk__in=project_ids)
                .order_by("pk")
            )
    except OperationalError as exc:
        if getattr(exc.__cause__, "sqlstate", None) != "55P03":
            raise
        raise SchedulingProjectBusy from exc


def check_version(arrangement, expected):
    if type(expected) is not int or arrangement.version != expected:
        raise SchedulingVersionConflict(current_version=arrangement.version)


def authorize_project_row(actor, row, action, *, include_new_project=False):
    project_id = row.get("project_id")
    represented_pm_id = row.get("represented_pm_id")
    personnel_schedule_project(actor, project_id, represented_pm_id, action)
    if include_new_project and row.get("new_project_id", project_id) != project_id:
        personnel_schedule_project(actor, row.get("new_project_id"), represented_pm_id, action)


def require_arrangement_scope(row, kind, **project_scope):
    arrangement = PersonnelArrangement.objects.filter(
        pk=row.get("arrangement_id"), person_id=row["person_id"], kind=kind, **project_scope
    ).first()
    if arrangement is None:
        raise PermissionDenied
    return arrangement


def scheduling_operation(actor, request_key, action, rows, authorize, apply, *, authorize_row):
    actor = active_schedule_actor(actor)
    by_person = {row["person_id"]: row for row in rows}
    return execute_personnel_batch(
        actor,
        request_key,
        action,
        rows,
        lambda item: apply(item, by_person[item.person_id]),
        authorize_person=lambda item: authorize(item, by_person[item.person_id]),
        authorize_row=authorize_row,
    )


def arrangement_for(item, row, kind):
    arrangement = PersonnelArrangement.objects.select_for_update().get(
        person_id=item.person_id, pk=row.get("arrangement_id"), kind=kind
    )
    return arrangement


def arrangement_snapshot(arrangement):
    snapshot = {
        "arrangement_id": arrangement.pk,
        "person_id": arrangement.person_id,
        "kind": arrangement.kind,
        "status": arrangement.status,
        "project_id": arrangement.project_id,
        "manager_id": arrangement.manager_id,
        "starts_on": arrangement.starts_on.isoformat(),
        "ends_on": arrangement.ends_on.isoformat() if arrangement.ends_on else None,
        "version": arrangement.version,
    }
    if arrangement.kind == "LEAVE":
        snapshot["rest_mode"] = effective_rest_mode(arrangement)
    if arrangement.resolution_kind:
        snapshot["resolution_kind"] = arrangement.resolution_kind
    return snapshot


def record_schedule_event(
    item, *, actor, represented_pm_id, action, after, before=None, reason="", system=False
):
    subject_id = after.get("arrangement_id") or after["person_id"]
    details = {"represented_pm_id": represented_pm_id, **after}
    record_business_operation(
        actor=None if system else actor,
        action=f"personnel_schedule.{action}",
        object_type="personnel_schedule",
        object_id=subject_id,
        before=before,
        after=details,
        reason=reason,
    )
    event = PersonnelScheduleEvent.objects.create(
        item=item,
        actor=actor,
        represented_pm_id=represented_pm_id,
        event_key=f"personnel_schedule:{item.pk}:{action}",
        action=action,
        payload={**details, "previous_plan": before} if action == "transfer_changed" else details,
    )
    from .personnel_notices import prepare_schedule_notices
    from .personnel_reconciliation import refresh_output_cases

    prepare_schedule_notices(event, system=system)

    if action == "rest_started":
        from .personnel_rest_corrections import correct_personnel_rests

        # Output may have been processed before this leave could participate in reconciliation.
        correct_personnel_rests(item.person)
    refresh_output_cases(item.person_id)


def record_arrangement_change(
    item,
    arrangement,
    action,
    *,
    actor=None,
    represented_pm_id=None,
    before=None,
    system=False,
    **extra,
):
    actor = actor or item.request.actor
    represented_pm_id = represented_pm_id or arrangement.manager_id
    if not represented_pm_id:
        raise PermissionDenied
    result = {**arrangement_snapshot(arrangement), **extra}
    record_schedule_event(
        item,
        actor=actor,
        represented_pm_id=represented_pm_id,
        action=action,
        before=before,
        after=result,
        system=system,
    )
    return result
