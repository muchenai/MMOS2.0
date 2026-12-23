"""Intern rest plans, exclusive pool claims, and date-effective restoration."""

from calendar import monthrange
from datetime import date

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from modules.annotation.attendance_access import attendance_project
from modules.annotation.models import (
    PersonnelArrangement,
    PersonnelScheduleEvidence,
    PersonnelScheduleItem,
    Project,
    ProjectMember,
)
from modules.hr import services as hr_services
from modules.hr.models import Person
from modules.iam.services import business_permission_scope

from .personnel_scheduling import SchedulingConflict, SchedulingVerificationRequired
from .personnel_scheduling_access import active_schedule_actor, personnel_schedule_project
from .personnel_scheduling_state import (
    BUSINESS_ZONE,
    REST_EVIDENCE_SOURCE,
    active_memberships,
    arrangement_for,
    arrangement_snapshot,
    authorize_project_row,
    check_version,
    covering_day,
    day_start,
    effective_management_periods,
    effective_rest_mode,
    employment_type_evidence,
    has_work_project,
    lock_schedule_projects,
    record_arrangement_change,
    require_arrangement_scope,
    require_scheduling_employment,
    require_scheduling_person,
    require_work_project,
    schedule_date,
    schedule_today,
    scheduling_classification,
    scheduling_operation,
    secondment_conflicts,
    source_dict,
)
from .personnel_transfers import _verified_work, _work_from_prior_transfer
from .project_attendance_evidence import rest_attendance_evidence

LEAVE = "LEAVE"
EXTRACT = "EXTRACT"
CURRENT_REST = ("ACTIVE", "CLAIMED")


def _classification_source(evidence):
    if evidence.source_system == REST_EVIDENCE_SOURCE:
        evidence = PersonnelScheduleEvidence.objects.filter(
            pk=evidence.snapshot.get("classification_evidence_id"), verified=True
        ).first()
    if evidence and evidence.verified:
        value = evidence.snapshot.get("employment_source_value")
        if isinstance(value, str) and value.strip():
            return evidence
    raise SchedulingVerificationRequired("CLASSIFICATION_UNVERIFIED")


def _leave_scope(actor, row):
    _, project = personnel_schedule_project(
        actor, row.get("project_id"), row.get("represented_pm_id"), "leave"
    )
    if not has_work_project(row["person_id"], project.pk, schedule_today()):
        raise PermissionDenied


def _successful_request(actor, request_key, action, person_id):
    return PersonnelScheduleItem.objects.filter(
        person_id=person_id,
        request__actor=actor,
        request__request_key=request_key,
        request__action=action,
        status="SUCCEEDED",
    ).exists()


def _intern_management(person, day):
    """实习生调休办理归属：统一以人员主库直属经理（require_scheduling_person）为准。"""
    return require_scheduling_person(person, "INTERN", day=day)


def _rest_origin(person, project_id, pm_id, starts_on, *, ends_on=None, version=0, booking=True):
    period = _intern_management(person, starts_on)
    if period.manager_id != pm_id or not has_work_project(person.pk, project_id, starts_on):
        raise SchedulingConflict("OWNERSHIP_CHANGED", current_version=version)
    if effective_management_periods(person.pk).filter(starts_on__gt=starts_on).exists():
        raise SchedulingConflict("OWNERSHIP_BOUNDARY", current_version=version)
    # 直接调休自开始日起无截止日，预计调休按 [starts_on, ends_on] 校验；未归还当前借调同样占用此人。
    code = secondment_conflicts(person.pk, starts_on, ends_on, booking=booking)
    if code:
        raise SchedulingConflict(code, current_version=version)
    if PersonnelArrangement.objects.filter(
        person=person, kind="TRANSFER", status="CONFIRMED"
    ).exists():
        raise SchedulingConflict("TRANSFER_OCCUPIED", current_version=version)
    # 调休依据办理当时人员主库的员工类型，而非管理期间里记录的类型。
    return period, employment_type_evidence(person)


def _require_no_active_rest_claim(leave):
    if PersonnelArrangement.objects.filter(leave_record=leave, occupies_leave=True).exists():
        raise SchedulingConflict("REST_HAS_ACTIVE_CLAIM", current_version=leave.version)


def _authorize_rest_manage_row(actor, row):
    try:
        authorize_project_row(actor, row, "leave")
    except PermissionDenied:
        authorize_project_row(actor, row, "change")


def _save(item, arrangement, action, *, before=None, **details):
    item.version = arrangement.version
    item.represented_pm_id = details.pop("represented_pm_id", arrangement.manager_id)
    return record_arrangement_change(
        item,
        arrangement,
        action,
        represented_pm_id=item.represented_pm_id,
        before=before,
        **details,
    )


def _plan_source(item):
    return {"request_item_id": item.pk, "confirmed_at": timezone.now().isoformat()}


def plan_intern_rests(actor, *, request_key, rows):
    def authorize(item, row):
        lock_schedule_projects(row["project_id"])
        # An applied plan itself proves the original request's person scope on replay.
        if item.status == "SUCCEEDED":
            authorize_project_row(actor, row, "leave")
        else:
            _leave_scope(actor, row)

    def apply(item, row):
        raw_mode = row.get("rest_mode")
        rest_mode = "DIRECT" if raw_mode is None else str(raw_mode).strip().upper()
        if rest_mode not in {"DIRECT", "PLANNED"}:
            raise ValueError("invalid rest mode")
        starts_on = schedule_date(row.get("starts_on"))
        today = schedule_today()
        if starts_on < today:
            raise ValueError("rest start in the past")
        if rest_mode == "DIRECT":
            if row.get("ends_on") is not None:
                raise SchedulingConflict("INVALID_DATES")
            ends_on = None
        else:
            if row.get("ends_on") is None:
                raise SchedulingConflict("INVALID_DATES")
            ends_on = schedule_date(row.get("ends_on"))
            if ends_on < starts_on:
                raise SchedulingConflict("INVALID_DATES")
        current = _intern_management(item.person, today)
        pm = row["represented_pm_id"]
        if current.manager_id != pm:
            raise PermissionDenied
        _rest_origin(item.person, row["project_id"], pm, starts_on, ends_on=ends_on)
        occupied = PersonnelArrangement.objects.filter(
            person_id=item.person_id, kind=LEAVE, status__in=("CONFIRMED", *CURRENT_REST)
        ).first()
        if occupied is not None:
            raise SchedulingConflict("REST_OCCUPIED", current_version=occupied.version)
        source_pm_name = Person.objects.filter(pk=pm).values_list("name", flat=True).first() or ""
        source = {
            **_plan_source(item),
            "source_pm_id": pm,
            "source_pm_name": source_pm_name,
        }
        if ends_on is not None:
            source["planned_ends_on"] = ends_on.isoformat()
        leave = PersonnelArrangement.objects.create(
            person_id=item.person_id,
            project_id=row["project_id"],
            manager_id=pm,
            actor=item.request.actor,
            kind=LEAVE,
            rest_mode=rest_mode,
            status="CONFIRMED",
            starts_on=starts_on,
            ends_on=ends_on,
            version=1,
            source=source,
        )
        return _save(item, leave, "rest_planned", original_pm_id=pm, source_pm_id=pm)

    def preauthorize(row):
        authorize_project_row(actor, row, "leave")
        if not _successful_request(actor, request_key, "rest_plan", row["person_id"]):
            _leave_scope(actor, row)

    return scheduling_operation(
        actor, request_key, "rest_plan", rows, authorize, apply, authorize_row=preauthorize
    )


def _locked_transition(arrangement_id, version, kind):
    person_id = (
        PersonnelArrangement.objects.filter(pk=arrangement_id, kind=kind)
        .values_list("person_id", flat=True)
        .first()
    )
    if person_id is None:
        return None, None, {"status": "STALE"}
    person = Person.objects.select_for_update(no_key=True).get(pk=person_id)
    plan = PersonnelArrangement.objects.select_for_update().get(pk=arrangement_id)
    result = {"version": plan.version}
    if type(version) is not int or plan.version != version or plan.status != "CONFIRMED":
        return None, None, {"status": "STALE", **result}
    if plan.starts_on > schedule_today():
        return None, None, {"status": "NOT_DUE", **result}
    return person, plan, None


def _plan_item(plan):
    item = (
        PersonnelScheduleItem.objects.select_related("request")
        .filter(
            pk=plan.source.get("request_item_id"),
            person_id=plan.person_id,
            request__actor_id=plan.actor_id,
            status="SUCCEEDED",
        )
        .first()
    )
    if item is None or item.result.get("arrangement_id") != plan.pk:
        raise SchedulingVerificationRequired("REST_PLAN_UNVERIFIED")
    return item


def _prepare_rest_projects(leave):
    """Check later project facts before closing any existing relationships."""
    day = leave.starts_on
    if (
        ProjectMember.objects.filter(
            person_id=leave.person_id,
            member_type=ProjectMember.MemberType.INTERNAL,
            status__in=["ACTIVE", "EXITED"],
        )
        .alias(joined_on=TruncDate("joined_at", tzinfo=BUSINESS_ZONE))
        .filter(joined_on__gt=day)
        .exists()
    ):
        raise SchedulingConflict("FUTURE_PROJECT_MEMBERSHIP", current_version=leave.version)

    work = (
        PersonnelArrangement.objects.select_for_update()
        .filter(person_id=leave.person_id, kind="WORK", status__in=["ACTIVE", "ENDED"])
        .filter(Q(ends_on__isnull=True) | Q(ends_on__gte=day))
        .order_by("pk")
    )
    work_to_close = []
    for row in work:
        generated = _work_from_prior_transfer(row) or _work_from_prior_resume(row)
        if not generated and row.starts_on > day:
            raise SchedulingConflict("FUTURE_PROJECT_WORK", current_version=leave.version)
        verified = not generated and _verified_work(row)
        if row.ends_on is None or not verified:
            work_to_close.append((row, verified))
    return work_to_close


def _close_members_and_work(leave, work_to_close):
    day = leave.starts_on
    members = active_memberships(leave.person_id).select_for_update().order_by("pk")
    closed_members = []
    for member in members:
        member.exited_at = max(day_start(day), member.joined_at)
        member.status = "EXITED"
        member.save(update_fields=["status", "exited_at", "updated_at"])
        closed_members.append({"id": member.pk, "project_id": member.project_id})

    closed_work = []
    for row, verified in work_to_close:
        closed_work.append(arrangement_snapshot(row))
        # A separately confirmed same-day fact keeps that day, even though the ongoing
        # relationship has ended. Generated plans have no independent day to preserve.
        row.status = (
            "ENDED" if row.starts_on < day or (row.starts_on == day and verified) else "CANCELLED"
        )
        row.ends_on = day - date.resolution if row.starts_on < day else row.starts_on
        row.version += 1
        row.source = {**row.source, "ended_by_rest_id": leave.pk}
        row.save(update_fields=["status", "ends_on", "version", "source"])
    return closed_members, closed_work


def _work_from_prior_resume(work):
    resume_id = work.source.get("resume_id")
    restored_rest_id = work.source.get("restored_from_rest_id")
    evidence_id = work.source.get("evidence_id")
    if type(evidence_id) is not int:
        return False
    if type(resume_id) is int and (
        PersonnelArrangement.objects.filter(
            pk=resume_id,
            person_id=work.person_id,
            project_id=work.project_id,
            manager_id=work.manager_id,
            kind=EXTRACT,
            status="ACTIVE",
            starts_on__lte=work.starts_on,
            restoration_evidence_id=evidence_id,
        ).exists()
    ):
        return True
    return type(restored_rest_id) is int and (
        PersonnelArrangement.objects.filter(
            pk=restored_rest_id,
            person_id=work.person_id,
            manager_id=work.manager_id,
            kind=LEAVE,
            status="RESTORED",
            starts_on__lte=work.starts_on,
        ).exists()
    )


def _entry_snapshot(leave, period, classification, members, work):
    return {
        "arrangement_before": arrangement_snapshot(leave),
        "person_id": leave.person_id,
        "starts_on": leave.starts_on.isoformat(),
        "original_pm_id": period.manager_id,
        "classification": "INTERN",
        "classification_evidence_id": classification.pk,
        "management_period_id": period.pk,
        "management_period_version": period.version if period.pk is not None else None,
        "management_confirmed_by_id": period.confirmed_by_id,
        "management_confirmed_at": (
            period.confirmed_at.isoformat() if period.confirmed_at is not None else None
        ),
        "management_evidence_id": period.evidence_id,
        "management_starts_on": (
            period.starts_on.isoformat() if period.starts_on is not None else None
        ),
        "management_ends_on": period.ends_on.isoformat() if period.ends_on else None,
        "closed_members": members,
        "closed_work": work,
        "authorized_actor_id": leave.actor_id,
        "confirmed_at": leave.source["confirmed_at"],
        "activated_at": timezone.now().isoformat(),
    }


def _evidence(plan, snapshot):
    return PersonnelScheduleEvidence.objects.create(
        source_system=REST_EVIDENCE_SOURCE,
        source_key=str(plan.pk),
        source_version=str(plan.version + 1),
        snapshot=snapshot,
        verified=True,
    )


def _blocked(plan, exc):
    code = (
        exc.code
        if isinstance(exc, (SchedulingConflict, SchedulingVerificationRequired))
        else ("FORBIDDEN")
    )
    return {"status": "BLOCKED", "version": plan.version, "error_code": code}


@transaction.atomic
def start_intern_rest(arrangement_id, *, version):
    person, leave, result = _locked_transition(arrangement_id, version, LEAVE)
    if result is not None:
        return result
    try:
        item = _plan_item(leave)
        lock_schedule_projects(leave.project_id)
        personnel_schedule_project(leave.actor, leave.project_id, leave.manager_id, "leave")
        period, classification = _rest_origin(
            person,
            leave.project_id,
            leave.manager_id,
            leave.starts_on,
            ends_on=leave.ends_on,
            version=leave.version,
            booking=False,
        )
        work_to_close = _prepare_rest_projects(leave)
    except (
        SchedulingConflict,
        SchedulingVerificationRequired,
        PermissionDenied,
        ObjectDoesNotExist,
    ) as exc:
        return _blocked(leave, exc)

    members, work = _close_members_and_work(leave, work_to_close)
    snapshot = _entry_snapshot(leave, period, classification, members, work)
    evidence = _evidence(leave, snapshot)
    if effective_rest_mode(leave) == "DIRECT":
        # 直接调休按开始日退出原项目并截断调配管理期间，不修改人员主库直属经理；
        # 预计调休不释放原调配管理期间，原所属 PM 保持不变。
        for existing in covering_day(
            effective_management_periods(person.pk).select_for_update(), leave.starts_on
        ):
            existing.version += 1
            if existing.starts_on == leave.starts_on:
                existing.superseded_at = timezone.now()
                existing.save(update_fields=["version", "superseded_at"])
            else:
                existing.ends_on = leave.starts_on - date.resolution
                existing.save(update_fields=["version", "ends_on"])
    leave.status = "ACTIVE"
    leave.version += 1
    leave.source = {**leave.source, "evidence_id": evidence.pk}
    leave.save(update_fields=["status", "version", "source"])
    result = record_arrangement_change(
        item,
        leave,
        "rest_started",
        actor=leave.actor,
        before={
            **snapshot["arrangement_before"],
            "management_period_id": period.pk,
            "management_period_version": snapshot["management_period_version"],
            "management_confirmed_by_id": period.confirmed_by_id,
            "management_confirmed_at": snapshot["management_confirmed_at"],
            "evidence_id": period.evidence_id,
        },
        system=True,
        original_pm_id=leave.manager_id,
        management_period_id=period.pk,
        evidence_id=evidence.pk,
        closed_member_ids=[member["id"] for member in members],
        closed_work_ids=[row["arrangement_id"] for row in work],
    )
    leave.refresh_from_db(fields=["status", "version"])
    return {**result, "status": leave.status, "version": leave.version}


def _entry_evidence(leave):
    evidence = PersonnelScheduleEvidence.objects.filter(
        pk=leave.source.get("evidence_id"),
        source_system=REST_EVIDENCE_SOURCE,
        source_key=str(leave.pk),
        verified=True,
        snapshot__person_id=leave.person_id,
        snapshot__original_pm_id=leave.manager_id,
        snapshot__classification="INTERN",
        snapshot__starts_on=leave.starts_on.isoformat(),
    ).first()
    if evidence is None:
        raise SchedulingVerificationRequired(
            "REST_SOURCE_UNVERIFIED", current_version=leave.version
        )
    return evidence


def _claim_context(leave, person):
    require_scheduling_employment(person)
    entry = _entry_evidence(leave)
    classification = _classification_source(entry)
    if (
        effective_management_periods(person.pk)
        .filter(Q(ends_on__isnull=True) | Q(ends_on__gte=leave.starts_on))
        .exists()
    ):
        raise SchedulingConflict("OWNERSHIP_BOUNDARY", current_version=leave.version)
    if active_memberships(person.pk).exists():
        raise SchedulingConflict("PROJECT_MEMBERSHIP_CHANGED", current_version=leave.version)
    return entry, classification


def claim_intern_rests(actor, *, request_key, rows):
    def preauthorize(row):
        authorize_project_row(actor, row, "extract")
        leave = require_arrangement_scope(row, LEAVE)
        if _successful_request(actor, request_key, "rest_claim", row["person_id"]):
            return
        if leave.status not in CURRENT_REST or leave.starts_on > schedule_today():
            raise PermissionDenied
        _entry_evidence(leave)

    def authorize(item, row):
        lock_schedule_projects(row["project_id"])
        preauthorize(row)

    def apply(item, row):
        leave = arrangement_for(item, row, LEAVE)
        check_version(leave, row.get("version"))
        if effective_rest_mode(leave) == "PLANNED":
            raise SchedulingConflict("CLASSIFICATION_INELIGIBLE", current_version=leave.version)
        if (
            leave.status != "ACTIVE"
            or leave.restored_on is not None
            or PersonnelArrangement.objects.filter(leave_record=leave, occupies_leave=True).exists()
        ):
            raise SchedulingConflict("REST_UNAVAILABLE", current_version=leave.version)
        starts_on = schedule_date(row.get("starts_on"))
        if starts_on < max(leave.starts_on, schedule_today()):
            raise ValueError("resume starts in the past")
        _claim_context(leave, item.person)
        pm = row["represented_pm_id"]
        _, target = personnel_schedule_project(actor, row["project_id"], pm, "extract")
        require_work_project(target, starts_on, current_version=leave.version)
        # 恢复后提取方 PM 成为人员主库直属经理（与正式换项同一口径），提取时先校验。
        if pm != item.person.manager_id:
            error_code = hr_services.validate_person_manager_for_project_transfer(
                item.person_id, pm
            )
            if error_code is not None:
                raise SchedulingConflict(error_code, current_version=leave.version)
        claim = PersonnelArrangement.objects.create(
            person_id=item.person_id,
            project=target,
            manager_id=pm,
            actor=item.request.actor,
            kind=EXTRACT,
            status="CONFIRMED",
            starts_on=starts_on,
            version=1,
            leave_record=leave,
            occupies_leave=True,
            source=_plan_source(item),
        )
        leave.status = "CLAIMED"
        leave.version += 1
        leave.save(update_fields=["status", "version"])
        return _save(
            item,
            claim,
            "rest_claimed",
            leave_record_id=leave.pk,
            leave_version=leave.version,
            original_pm_id=leave.manager_id,
        )

    return scheduling_operation(
        actor, request_key, "rest_claim", rows, authorize, apply, authorize_row=preauthorize
    )


def _cancel(actor, request_key, rows, kind):
    def preauthorize(row):
        authorize_project_row(actor, row, "change")
        require_arrangement_scope(row, kind, project_id=row["project_id"])

    def authorize(item, row):
        lock_schedule_projects(row["project_id"])
        preauthorize(row)

    def apply(item, row):
        arrangement = arrangement_for(item, row, kind)
        check_version(arrangement, row.get("version"))
        if kind == LEAVE:
            _require_no_active_rest_claim(arrangement)
        if arrangement.status != "CONFIRMED":
            raise SchedulingConflict("REST_NOT_CANCELLABLE", current_version=arrangement.version)
        before = arrangement_snapshot(arrangement)
        details = {}
        if kind == EXTRACT:
            leave = PersonnelArrangement.objects.select_for_update().get(
                pk=arrangement.leave_record_id, person_id=item.person_id, kind=LEAVE
            )
            if leave.status != "CLAIMED" or not arrangement.occupies_leave:
                raise SchedulingConflict("REST_UNAVAILABLE", current_version=arrangement.version)
            leave.status = "ACTIVE"
            leave.version += 1
            leave.save(update_fields=["status", "version"])
            arrangement.occupies_leave = False
            details = {"leave_record_id": leave.pk, "leave_version": leave.version}
        arrangement.status = "CANCELLED"
        arrangement.version += 1
        arrangement.save(update_fields=["status", "version", "occupies_leave"])
        action = "rest_cancelled" if kind == LEAVE else "rest_claim_cancelled"
        return _save(
            item,
            arrangement,
            action,
            before=before,
            represented_pm_id=row["represented_pm_id"],
            **details,
        )

    return scheduling_operation(
        actor,
        request_key,
        f"rest_cancel_{kind.lower()}",
        rows,
        authorize,
        apply,
        authorize_row=preauthorize,
    )


def cancel_intern_rests(actor, *, request_key, rows):
    return _cancel(actor, request_key, rows, LEAVE)


def cancel_intern_rest_claims(actor, *, request_key, rows):
    return _cancel(actor, request_key, rows, EXTRACT)


def _resume_target_work(claim):
    related_work = list(
        PersonnelArrangement.objects.filter(
            person_id=claim.person_id,
            project_id=claim.project_id,
            kind="WORK",
            status__in=["ACTIVE", "ENDED"],
        )
        .filter(Q(ends_on__isnull=True) | Q(ends_on__gte=claim.starts_on))
        .order_by("starts_on", "pk")[:2]
    )
    if len(related_work) > 1 or (related_work and related_work[0].starts_on > claim.starts_on):
        raise SchedulingVerificationRequired("FUTURE_PROJECT_WORK", current_version=claim.version)
    return related_work[0] if related_work else None


@transaction.atomic
def resume_intern_rest(arrangement_id, *, version):
    person, claim, result = _locked_transition(arrangement_id, version, EXTRACT)
    if result is not None:
        return result
    try:
        item = _plan_item(claim)
        leave = PersonnelArrangement.objects.select_for_update().get(
            pk=claim.leave_record_id, person=person, kind=LEAVE
        )
        if leave.status != "CLAIMED" or leave.restored_on is not None or not claim.occupies_leave:
            raise SchedulingConflict("REST_UNAVAILABLE")
        if claim.starts_on < leave.starts_on:
            raise SchedulingVerificationRequired("REST_PLAN_UNVERIFIED")
        lock_schedule_projects(claim.project_id)
        _, target = personnel_schedule_project(
            claim.actor, claim.project_id, claim.manager_id, "extract"
        )
        require_work_project(target, claim.starts_on, current_version=claim.version)
        entry, classification = _claim_context(leave, person)
        work = _resume_target_work(claim)
        moves_manager = claim.manager_id != person.manager_id
        if moves_manager:
            error_code = hr_services.validate_person_manager_for_project_transfer(
                person.pk, claim.manager_id
            )
            if error_code is not None:
                raise SchedulingConflict(error_code)
    except (
        SchedulingConflict,
        SchedulingVerificationRequired,
        PermissionDenied,
        ObjectDoesNotExist,
    ) as exc:
        return _blocked(claim, exc)

    before = arrangement_snapshot(claim)
    manager_sync = {
        "changed": False,
        "before_manager_id": person.manager_id,
        "after_manager_id": person.manager_id,
    }
    if moves_manager:
        # 提取方 PM 自恢复日起成为人员主库直属经理；失败时整次恢复不落地，提取保留待重试。
        try:
            with transaction.atomic():
                manager_sync = hr_services.update_person_manager_for_rest_resume(
                    claim.actor,
                    person.pk,
                    manager_id=claim.manager_id,
                    effective_date=claim.starts_on,
                    rest_id=claim.pk,
                )
        except hr_services.PersonManagerSyncError as exc:
            return {"status": "BLOCKED", "version": claim.version, "error_code": exc.code}
    evidence = _evidence(
        claim,
        {
            **before,
            "leave_record_id": leave.pk,
            "entry_evidence_id": entry.pk,
            "classification": "INTERN",
            "classification_evidence_id": classification.pk,
            "original_pm_id": leave.manager_id,
            "authorized_actor_id": claim.actor_id,
            "confirmed_at": claim.source["confirmed_at"],
            "activated_at": timezone.now().isoformat(),
        },
    )
    period = effective_management_periods(person.pk).create(
        person=person,
        manager_id=claim.manager_id,
        starts_on=claim.starts_on,
        classification="INTERN",
        evidence=evidence,
        confirmed_by=claim.actor,
        version=1,
    )
    member = ProjectMember.objects.create(
        person=person,
        project=target,
        member_type=ProjectMember.MemberType.INTERNAL,
        status="ACTIVE",
        joined_at=day_start(claim.starts_on),
        name_snapshot=person.name,
        employee_no_snapshot=person.employee_no,
        project_role="",
        work_type="",
    )
    if work is None or (work.ends_on is not None and work.ends_on < date.max):
        continuation = claim.starts_on if work is None else work.ends_on + date.resolution
        work = PersonnelArrangement.objects.create(
            person=person,
            project=target,
            manager_id=claim.manager_id,
            actor=claim.actor,
            kind="WORK",
            status="ACTIVE",
            starts_on=continuation,
            version=1,
            source={"resume_id": claim.pk, "evidence_id": evidence.pk},
        )
    claim.status = "ACTIVE"
    claim.version += 1
    claim.restored_on = claim.starts_on
    claim.restoration_evidence = evidence
    claim.save(update_fields=["status", "version", "restored_on", "restoration_evidence"])
    leave.status = "RESTORED"
    leave.resolution_kind = "EXTRACTED"
    leave.version += 1
    leave.restored_on = claim.starts_on
    leave.restoration_evidence = evidence
    leave.save(
        update_fields=[
            "status",
            "resolution_kind",
            "version",
            "restored_on",
            "restoration_evidence",
        ]
    )
    return record_arrangement_change(
        item,
        claim,
        "rest_resumed",
        actor=claim.actor,
        before=before,
        system=True,
        leave_record_id=leave.pk,
        leave_version=leave.version,
        original_pm_id=leave.manager_id,
        restored_on=leave.restored_on.isoformat(),
        evidence_id=evidence.pk,
        management_period_id=period.pk,
        target_member_id=member.pk,
        target_work_id=work.pk,
        person_manager_changed=manager_sync["changed"],
        person_manager_before_id=manager_sync["before_manager_id"],
        person_manager_after_id=manager_sync["after_manager_id"],
    )


def restore_planned_rest_origin(
    leave,
    person,
    restored_on,
    *,
    actor,
    evidence=None,
    target_project_id=None,
    emit_ended_notice=True,
):
    """恢复预计调休实习生在原项目（或原 PM 名下指定在项项目）的成员与 WORK 关系。"""
    if evidence is None:
        evidence, _ = PersonnelScheduleEvidence.objects.get_or_create(
            source_system=REST_EVIDENCE_SOURCE,
            source_key=f"restore:{leave.pk}",
            source_version=str(leave.version + 1),
            defaults={
                "snapshot": {
                    "person_id": person.pk,
                    "leave_record_id": leave.pk,
                    "original_pm_id": leave.manager_id,
                    "restored_on": restored_on.isoformat(),
                    "classification": "INTERN",
                },
                "verified": True,
            },
        )
    origin_project_ids: list[int] = []
    if target_project_id is not None:
        origin_project_ids.append(target_project_id)
    leave_src = source_dict(leave.source)
    entry_ev_id = leave_src.get("evidence_id")
    if type(entry_ev_id) is int:
        entry_ev = PersonnelScheduleEvidence.objects.filter(pk=entry_ev_id).first()
        if entry_ev and isinstance(entry_ev.snapshot, dict):
            for row in entry_ev.snapshot.get("closed_members", ()):
                pid = row.get("project_id") if isinstance(row, dict) else None
                if type(pid) is int and pid not in origin_project_ids:
                    origin_project_ids.append(pid)
    if leave.project_id not in origin_project_ids:
        origin_project_ids.append(leave.project_id)

    created_member_ids: list[int] = []
    created_work_ids: list[int] = []
    restored_any = False
    employed = person.employment_status == "EMPLOYED" and person.status == "ACTIVE"
    for pid in origin_project_ids:
        proj = Project.objects.filter(pk=pid).first()
        if proj is None or proj.pm_id != leave.manager_id:
            continue
        try:
            require_work_project(proj, restored_on)
        except (SchedulingConflict, SchedulingVerificationRequired):
            continue
        restored_any = True
        if not employed:
            continue
        if not active_memberships(person.pk).filter(project_id=pid).exists():
            member = ProjectMember.objects.create(
                person=person,
                project=proj,
                member_type=ProjectMember.MemberType.INTERNAL,
                status="ACTIVE",
                joined_at=day_start(restored_on),
                name_snapshot=person.name,
                employee_no_snapshot=person.employee_no,
                project_role="",
                work_type="",
            )
            created_member_ids.append(member.pk)
        existing_work = covering_day(
            PersonnelArrangement.objects.filter(
                person=person,
                project=proj,
                manager_id=leave.manager_id,
                kind="WORK",
                status__in=["ACTIVE", "ENDED"],
            ),
            restored_on,
        ).exists()
        if not existing_work:
            work = PersonnelArrangement.objects.create(
                person=person,
                project=proj,
                manager_id=leave.manager_id,
                actor=actor,
                kind="WORK",
                status="ACTIVE",
                starts_on=restored_on,
                version=1,
                source={"restored_from_rest_id": leave.pk, "evidence_id": evidence.pk},
            )
            created_work_ids.append(work.pk)

    if not restored_any and emit_ended_notice:
        from .personnel_notices import system_event

        system_event(
            f"return_origin_project_ended:rest:{leave.pk}:{leave.version + 1}",
            "return_origin_project_ended",
            {
                **arrangement_snapshot(leave),
                "original_pm_id": leave.manager_id,
                "original_project_id": leave.project_id,
            },
            leave.manager_id,
        )
    return evidence, created_member_ids, created_work_ids


def edit_intern_rests(actor, *, request_key, rows):
    def preauthorize(row):
        _authorize_rest_manage_row(actor, row)
        require_arrangement_scope(row, LEAVE, project_id=row["project_id"])

    def authorize(item, row):
        lock_schedule_projects(row["project_id"])
        preauthorize(row)

    def apply(item, row):
        leave = arrangement_for(item, row, LEAVE)
        check_version(leave, row.get("version"))
        if leave.manager_id != row["represented_pm_id"]:
            raise PermissionDenied
        if (
            effective_rest_mode(leave) != "PLANNED"
            or leave.status not in {"CONFIRMED", "ACTIVE"}
            or leave.restored_on is not None
        ):
            raise SchedulingConflict("INVALID_STATE", current_version=leave.version)
        _require_no_active_rest_claim(leave)
        if row.get("ends_on") is None:
            raise SchedulingConflict("INVALID_DATES", current_version=leave.version)
        today = schedule_today()
        current = _intern_management(item.person, today)
        if current.manager_id != leave.manager_id:
            raise SchedulingConflict("OWNERSHIP_CHANGED", current_version=leave.version)
        ends_on = schedule_date(row.get("ends_on"))
        if leave.status == "CONFIRMED":
            starts_on = (
                schedule_date(row["starts_on"])
                if row.get("starts_on") is not None
                else leave.starts_on
            )
            if starts_on < today or ends_on < starts_on:
                raise SchedulingConflict("INVALID_DATES", current_version=leave.version)
            _rest_origin(
                item.person,
                leave.project_id,
                leave.manager_id,
                starts_on,
                ends_on=ends_on,
                version=leave.version,
            )
        else:
            starts_on = (
                schedule_date(row["starts_on"])
                if row.get("starts_on") is not None
                else leave.starts_on
            )
            if starts_on != leave.starts_on or ends_on < max(today, leave.starts_on):
                raise SchedulingConflict("INVALID_DATES", current_version=leave.version)
            if (
                effective_management_periods(item.person_id)
                .filter(starts_on__gt=starts_on)
                .exists()
            ):
                raise SchedulingConflict("OWNERSHIP_BOUNDARY", current_version=leave.version)
            if PersonnelArrangement.objects.filter(
                person=item.person, kind="TRANSFER", status="CONFIRMED"
            ).exists():
                raise SchedulingConflict("TRANSFER_OCCUPIED", current_version=leave.version)
            code = secondment_conflicts(item.person_id, starts_on, ends_on)
            if code:
                raise SchedulingConflict(code, current_version=leave.version)
        before = arrangement_snapshot(leave)
        leave.starts_on = starts_on
        leave.ends_on = ends_on
        leave.version += 1
        leave.source = {
            **source_dict(leave.source),
            "planned_ends_on": ends_on.isoformat(),
        }
        leave.save(update_fields=["starts_on", "ends_on", "version", "source"])
        return _save(
            item,
            leave,
            "rest_edited",
            before=before,
            represented_pm_id=row["represented_pm_id"],
            planned_ends_on=ends_on.isoformat(),
        )

    return scheduling_operation(
        actor, request_key, "rest_edit", rows, authorize, apply, authorize_row=preauthorize
    )


def recall_intern_rests(actor, *, request_key, rows):
    def preauthorize(row):
        _authorize_rest_manage_row(actor, row)
        require_arrangement_scope(row, LEAVE, project_id=row["project_id"])

    def authorize(item, row):
        lock_schedule_projects(row["project_id"])
        preauthorize(row)

    def apply(item, row):
        leave = arrangement_for(item, row, LEAVE)
        check_version(leave, row.get("version"))
        if leave.manager_id != row["represented_pm_id"]:
            raise PermissionDenied
        if (
            effective_rest_mode(leave) != "PLANNED"
            or leave.status != "ACTIVE"
            or leave.restored_on is not None
        ):
            raise SchedulingConflict("INVALID_STATE", current_version=leave.version)
        _require_no_active_rest_claim(leave)
        today = schedule_today()
        current = _intern_management(item.person, today)
        if current.manager_id != leave.manager_id:
            raise SchedulingConflict("OWNERSHIP_CHANGED", current_version=leave.version)
        restored_on = schedule_date(row["starts_on"]) if row.get("starts_on") is not None else today
        if restored_on < max(today, leave.starts_on) or (
            leave.ends_on is not None and restored_on > leave.ends_on
        ):
            raise SchedulingConflict("INVALID_DATES", current_version=leave.version)
        before = arrangement_snapshot(leave)
        evidence, member_ids, work_ids = restore_planned_rest_origin(
            leave, item.person, restored_on, actor=item.request.actor
        )
        leave.status = "RESTORED"
        leave.restored_on = restored_on
        leave.resolution_kind = "RECALLED"
        leave.restoration_evidence = evidence
        leave.version += 1
        leave.save(
            update_fields=[
                "status",
                "restored_on",
                "resolution_kind",
                "restoration_evidence",
                "version",
            ]
        )
        return _save(
            item,
            leave,
            "rest_recalled",
            before=before,
            represented_pm_id=row["represented_pm_id"],
            restored_on=restored_on.isoformat(),
            evidence_id=evidence.pk,
            closed_member_ids=member_ids,
            closed_work_ids=work_ids,
        )

    return scheduling_operation(
        actor, request_key, "rest_recall", rows, authorize, apply, authorize_row=preauthorize
    )


def convert_intern_rests_to_direct(actor, *, request_key, rows):
    def preauthorize(row):
        _authorize_rest_manage_row(actor, row)
        require_arrangement_scope(row, LEAVE, project_id=row["project_id"])

    def authorize(item, row):
        lock_schedule_projects(row["project_id"])
        preauthorize(row)

    def apply(item, row):
        leave = arrangement_for(item, row, LEAVE)
        check_version(leave, row.get("version"))
        if leave.manager_id != row["represented_pm_id"]:
            raise PermissionDenied
        if (
            effective_rest_mode(leave) != "PLANNED"
            or leave.status not in {"CONFIRMED", "ACTIVE"}
            or leave.restored_on is not None
        ):
            raise SchedulingConflict("INVALID_STATE", current_version=leave.version)
        _require_no_active_rest_claim(leave)
        today = schedule_today()
        current = _intern_management(item.person, today)
        if current.manager_id != leave.manager_id:
            raise SchedulingConflict("OWNERSHIP_CHANGED", current_version=leave.version)
        before = arrangement_snapshot(leave)
        src = dict(source_dict(leave.source))
        src.pop("planned_ends_on", None)
        src.setdefault("source_pm_id", leave.manager_id)
        if not src.get("source_pm_name"):
            src["source_pm_name"] = (
                Person.objects.filter(pk=leave.manager_id).values_list("name", flat=True).first()
                or ""
            )
        if leave.status == "ACTIVE":
            for existing in (
                effective_management_periods(item.person_id)
                .select_for_update()
                .filter(Q(ends_on__isnull=True) | Q(ends_on__gte=leave.starts_on))
            ):
                existing.version += 1
                if existing.starts_on >= leave.starts_on:
                    existing.superseded_at = timezone.now()
                    existing.save(update_fields=["version", "superseded_at"])
                else:
                    existing.ends_on = leave.starts_on - date.resolution
                    existing.save(update_fields=["version", "ends_on"])
        leave.rest_mode = "DIRECT"
        leave.ends_on = None
        leave.resolution_kind = "CONVERTED_TO_DIRECT"
        leave.source = src
        leave.version += 1
        leave.save(update_fields=["rest_mode", "ends_on", "resolution_kind", "source", "version"])
        return _save(
            item,
            leave,
            "rest_converted_to_direct",
            before=before,
            represented_pm_id=row["represented_pm_id"],
            source_pm_id=leave.manager_id,
        )

    return scheduling_operation(
        actor,
        request_key,
        "rest_convert_direct",
        rows,
        authorize,
        apply,
        authorize_row=preauthorize,
    )


@transaction.atomic
def expire_planned_intern_rest(arrangement_id, *, version):
    person_id = (
        PersonnelArrangement.objects.filter(pk=arrangement_id, kind=LEAVE)
        .values_list("person_id", flat=True)
        .first()
    )
    if person_id is None:
        return {"status": "STALE"}
    person = Person.objects.select_for_update(no_key=True).get(pk=person_id)
    leave = PersonnelArrangement.objects.select_for_update().get(pk=arrangement_id)
    if (
        type(version) is not int
        or leave.version != version
        or leave.status != "ACTIVE"
        or effective_rest_mode(leave) != "PLANNED"
        or leave.restored_on is not None
    ):
        return {"status": "STALE", "version": leave.version}
    today = schedule_today()
    if leave.ends_on is None or leave.ends_on >= today:
        return {"status": "NOT_DUE", "version": leave.version}
    if PersonnelArrangement.objects.filter(leave_record=leave, occupies_leave=True).exists():
        return {
            "status": "BLOCKED",
            "version": leave.version,
            "error_code": "REST_HAS_ACTIVE_CLAIM",
        }
    try:
        item = _plan_item(leave)
        lock_schedule_projects(leave.project_id)
    except (
        SchedulingConflict,
        SchedulingVerificationRequired,
        PermissionDenied,
        ObjectDoesNotExist,
    ) as exc:
        return _blocked(leave, exc)

    restored_on = leave.ends_on + date.resolution
    before = arrangement_snapshot(leave)
    evidence, member_ids, work_ids = restore_planned_rest_origin(
        leave, person, restored_on, actor=leave.actor
    )
    leave.status = "RESTORED"
    leave.restored_on = restored_on
    leave.resolution_kind = "AUTO_EXPIRED"
    leave.restoration_evidence = evidence
    leave.version += 1
    leave.save(
        update_fields=[
            "status",
            "restored_on",
            "resolution_kind",
            "restoration_evidence",
            "version",
        ]
    )
    result = record_arrangement_change(
        item,
        leave,
        "planned_rest_expired",
        actor=leave.actor,
        before=before,
        system=True,
        original_pm_id=leave.manager_id,
        restored_on=restored_on.isoformat(),
        evidence_id=evidence.pk,
        closed_member_ids=member_ids,
        closed_work_ids=work_ids,
    )
    return {**result, "status": leave.status, "version": leave.version}


def available_intern_rests(actor, *, project_id=None, represented_pm_id=None):
    if project_id is None:
        fresh = active_schedule_actor(actor)
        if business_permission_scope(fresh, "annotation.read_personnel_schedule") != "all":
            raise PermissionDenied
    else:
        personnel_schedule_project(actor, project_id, represented_pm_id, "read")
    today = schedule_today()
    claims = PersonnelArrangement.objects.filter(
        leave_record_id=OuterRef("pk"), occupies_leave=True
    )
    rests = (
        PersonnelArrangement.objects.filter(kind=LEAVE, restored_on__isnull=True)
        .filter(
            (~Q(rest_mode="PLANNED") & Q(status="ACTIVE", starts_on__lte=today))
            | Q(
                rest_mode="PLANNED",
                status__in=("CONFIRMED", "ACTIVE"),
                ends_on__gte=today,
            )
        )
        .filter(~Exists(claims))
        .select_related("person")
    )
    available = []
    for leave in rests.order_by("starts_on", "pk"):
        try:
            if effective_rest_mode(leave) == "PLANNED":
                require_scheduling_employment(leave.person)
                if scheduling_classification(leave.person) != "INTERN":
                    continue
                if leave.status == "ACTIVE":
                    _entry_evidence(leave)
            else:
                _claim_context(leave, leave.person)
        except (SchedulingConflict, SchedulingVerificationRequired):
            continue
        available.append(arrangement_snapshot(leave))
    return available


def personnel_rest_intervals(actor, *, project_id, person_id, month):
    """Read date and attendance evidence within the caller's scheduling project scope."""
    personnel_schedule_project(actor, project_id, None, "read")
    attendance_project(actor, project_id)
    month_start = schedule_date(month).replace(day=1)
    month_end = month_start.replace(day=monthrange(month_start.year, month_start.month)[1])
    through = min(month_end, schedule_today())
    if through < month_start:
        return []
    rests = PersonnelArrangement.objects.filter(
        person_id=person_id,
        kind=LEAVE,
        status__in=(*CURRENT_REST, "RESTORED"),
        starts_on__lte=through,
    ).filter(Q(restored_on__isnull=True) | Q(restored_on__gt=month_start))
    attendance_evidence = None
    intervals = []
    for leave in rests.order_by("starts_on", "pk"):
        if leave.restored_on is not None and leave.restored_on <= leave.starts_on:
            continue
        try:
            entry = _entry_evidence(leave)
        except SchedulingVerificationRequired:
            continue
        claim = PersonnelArrangement.objects.filter(
            leave_record=leave, person_id=person_id, kind=EXTRACT, occupies_leave=True
        ).first()
        projects = {
            leave.project_id,
            *(row["project_id"] for row in entry.snapshot["closed_members"]),
        }
        if claim and claim.status in {"CONFIRMED", "ACTIVE"}:
            projects.add(claim.project_id)
        if project_id not in projects:
            continue
        if attendance_evidence is None:
            attendance_evidence = rest_attendance_evidence(
                actor, project_id, person_id, month_start
            )
        affected_end = (
            min(through, leave.restored_on - date.resolution) if leave.restored_on else through
        )
        intervals.append(
            {
                "arrangement_id": leave.pk,
                "person_id": person_id,
                "project_id": project_id,
                "month": month_start.isoformat(),
                "starts_on": leave.starts_on.isoformat(),
                "ends_before": leave.restored_on.isoformat() if leave.restored_on else None,
                "planned_resume_on": claim.starts_on.isoformat()
                if claim and claim.status == "CONFIRMED"
                else None,
                "affected_starts_on": max(month_start, leave.starts_on).isoformat(),
                "affected_ends_on": affected_end.isoformat(),
                "entry_evidence_id": entry.pk,
                "restoration_evidence_id": leave.restoration_evidence_id,
                "settlement_status": "UNVERIFIED",
                **attendance_evidence,
            }
        )
    return intervals
