"""Bounded secondments preserve original ownership and working relationships."""

from decimal import Decimal, InvalidOperation

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from modules.annotation.models import (
    PersonnelArrangement,
    PersonnelScheduleEvidence,
    PersonnelScheduleItem,
    Project,
    ProjectRoleAssignment,
    SchedulingProjectManagerPeriod,
)
from modules.annotation.models.personnel_scheduling import EXECUTED_SECONDMENT_STATUSES
from modules.hr.models import Person
from modules.iam.models import User
from modules.iam.services import active_person_id, require_business_permission

from .personnel_releases import published_releases, validate_release_context
from .personnel_routing import (
    authorize_live_decision,
    handling_project,
    live_route,
    validate_approved_route,
)
from .personnel_scheduling import SchedulingConflict, SchedulingVerificationRequired
from .personnel_scheduling_access import active_schedule_actor, personnel_schedule_project
from .personnel_scheduling_state import (
    OUTPUT_EVIDENCE_SOURCE,
    arrangement_conflict,
    arrangement_for,
    arrangement_snapshot,
    authorize_project_row,
    check_version,
    covering_secondments,
    effective_management_periods,
    effective_secondments,
    find_secondment_conflict,
    has_work_project,
    lock_schedule_projects,
    management_on,
    record_arrangement_change,
    require_arrangement_scope,
    require_scheduling_person,
    require_work_project,
    schedule_date,
    schedule_today,
    scheduling_operation,
    secondment_conflicts,
    unreturned_secondments,
)

LOAN_KIND = "SECONDMENT"


def _loan_details(loan):
    details = {
        name: loan.source.get(name)
        for name in (
            "original_pm_id",
            "original_project_id",
            "release_id",
            "planned_ends_on",
            "confirmed_at",
        )
    }
    for optional_key in (
        "actual_returned_on",
        "return_mode",
        "planned_rest_ends_on",
        "loan_subtype",
        "leave_record_id",
    ):
        if loan.source.get(optional_key):
            details[optional_key] = loan.source[optional_key]
    details.update({k: v for k, v in loan.source.items() if k.startswith("handling_")})
    if "historical_evidence" in loan.source:
        details["historical_evidence_ids"] = [
            evidence["id"] for evidence in loan.source["historical_evidence"]
        ]
        details["project_manager_period_ids"] = loan.source["project_manager_period_ids"]
    if "historical_confirmation" in loan.source:
        confirmation = loan.source["historical_confirmation"]
        details["historical_confirmation"] = confirmation
        details["project_manager_period_ids"] = confirmation["project_manager_period_ids"]
    return details


def _save_loan(item, loan, action, *, represented_pm_id=None, before=None, **details):
    item.version = loan.version
    item.represented_pm_id = represented_pm_id or loan.manager_id
    return record_arrangement_change(
        item,
        loan,
        action,
        represented_pm_id=item.represented_pm_id,
        before=before,
        **_loan_details(loan),
        **details,
    )


def _require_origin(person_id, project, period, day):
    if project.pm_id != period.manager_id or not has_work_project(person_id, project.pk, day):
        raise PermissionDenied


def _require_management_window(period, starts_on, ends_on, *, version):
    overlapping = (
        effective_management_periods(period.person_id)
        .filter(starts_on__lte=ends_on)
        .filter(Q(ends_on__isnull=True) | Q(ends_on__gte=starts_on))
    )
    if period.pk is not None:
        if (
            period.starts_on > starts_on
            or (period.ends_on is not None and period.ends_on < ends_on)
            or overlapping.exclude(pk=period.pk).exists()
        ):
            raise SchedulingConflict("OWNERSHIP_BOUNDARY", current_version=version)
    elif overlapping.filter(starts_on__gt=schedule_today()).exists():
        raise SchedulingConflict("OWNERSHIP_BOUNDARY", current_version=version)


def _loan_conflicts(person_id, starts_on, ends_on, *, loan=None, booking=True):
    version = loan.version if loan else 0
    exclude_pk = loan.pk if loan else None
    code = secondment_conflicts(person_id, starts_on, ends_on, exclude=exclude_pk, booking=booking)
    if code:
        _, conflict = find_secondment_conflict(
            person_id, starts_on, ends_on, exclude=exclude_pk, booking=booking
        )
        raise SchedulingConflict(code, current_version=version, conflict=conflict)
    confirmed = (
        PersonnelArrangement.objects.select_related("project")
        .filter(person_id=person_id, kind="TRANSFER", status="CONFIRMED", starts_on__lte=ends_on)
        .order_by("starts_on", "pk")
        .first()
    )
    if confirmed is not None:
        raise SchedulingConflict(
            "TRANSFER_OCCUPIED", current_version=version, conflict=arrangement_conflict(confirmed)
        )


def _loan_dates(row):
    starts_on = schedule_date(row.get("starts_on"))
    ends_on = schedule_date(row.get("ends_on"))
    if starts_on > ends_on:
        raise SchedulingConflict("INVALID_DATES")
    return starts_on, ends_on


def _require_request_scope(actor, row, request_key, *, item=None):
    _, target = personnel_schedule_project(
        actor, row.get("project_id"), row.get("represented_pm_id"), "request"
    )
    person_id = row["person_id"]
    original_id = row.get("original_project_id")
    if item is None:
        item = PersonnelScheduleItem.objects.filter(
            request__actor=actor,
            request__request_key=request_key,
            person_id=person_id,
            status="SUCCEEDED",
        ).first()
    if item is not None and item.status == "SUCCEEDED" and item.result["release_id"] is not None:
        return
    today = schedule_today()
    original = Project.objects.filter(pk=original_id).first()
    if original is None:
        raise PermissionDenied
    if original.pm_id == target.pm_id:
        personnel_schedule_project(actor, original_id, target.pm_id, "request")
        if not has_work_project(person_id, original_id, today):
            raise PermissionDenied
        return
    release = (
        published_releases(person_id)
        .filter(pk=row.get("release_id"), project=original)
        .select_related("person", "project")
        .first()
    )
    if release is None:
        raise PermissionDenied
    try:
        validate_release_context(release, today)
    except (SchedulingConflict, SchedulingVerificationRequired):
        raise PermissionDenied from None


def _new_loan(item, target_pm_id, row, dates, source, *, status):
    starts_on, ends_on = dates
    loan = PersonnelArrangement.objects.create(
        person_id=item.person_id,
        project_id=row["project_id"],
        manager_id=target_pm_id,
        actor=item.request.actor,
        kind=LOAN_KIND,
        status=status,
        starts_on=starts_on,
        ends_on=ends_on,
        version=1,
        source={
            "original_project_id": row["original_project_id"],
            "planned_ends_on": ends_on.isoformat(),
            "request_item_id": item.pk,
            **source,
        },
    )
    return _save_loan(item, loan, "loan_confirmed" if status == "CONFIRMED" else "loan_requested")


def request_personnel_loans(actor, *, request_key, rows):
    def authorize_row(row):
        _require_request_scope(actor, row, request_key)

    def authorize(item, row):
        lock_schedule_projects(row.get("project_id"), row.get("original_project_id"))
        _require_request_scope(actor, row, request_key, item=item)

    def apply(item, row):
        today = schedule_today()
        starts_on, ends_on = _loan_dates(row)
        if starts_on < today:
            raise SchedulingConflict("PAST_DATE")
        period = require_scheduling_person(item.person, "FULL_TIME", day=today)
        original = Project.objects.get(pk=row["original_project_id"])
        _require_origin(item.person_id, original, period, today)
        target = Project.objects.get(pk=row["project_id"])
        if original.pk == target.pk:
            raise SchedulingConflict("SAME_PROJECT")
        require_work_project(target, starts_on)
        _require_management_window(period, starts_on, ends_on, version=0)
        same_pm = target.pm_id == period.manager_id
        release_id = None
        if same_pm:
            if published_releases(item.person_id).exists():
                raise SchedulingConflict("WITHDRAW_RELEASE_FIRST")
            _loan_conflicts(item.person_id, starts_on, ends_on)
        else:
            release = published_releases(item.person_id).get(
                pk=row.get("release_id"), project_id=original.pk
            )
            if starts_on < release.starts_on:
                raise SchedulingConflict("BEFORE_RELEASE_DATE")
            # 区间重叠返回 SECONDMENT_OVERLAP，仅未归还冲突返回 LOAN_NOT_RETURNED。
            code, conflict = find_secondment_conflict(
                item.person_id, starts_on, ends_on, unreturned_only=True
            )
            if code:
                raise SchedulingConflict(code, conflict=conflict)
            release_id = release.pk
        source = {
            "original_pm_id": period.manager_id,
            "release_id": release_id,
            "management_evidence_id": period.evidence_id,
        }
        if same_pm:
            source.update(
                handling_management_period_id=period.pk,
                handling_management_version=period.version if period.pk is not None else None,
                handling_manager_evidence_id=period.evidence_id,
            )
            source.update(confirmed_at=timezone.now().isoformat(), decision_actor_id=actor.pk)
        return _new_loan(
            item,
            target.pm_id,
            row,
            (starts_on, ends_on),
            source,
            status="CONFIRMED" if same_pm else "PENDING",
        )

    return scheduling_operation(
        actor, request_key, "loan_request", rows, authorize, apply, authorize_row=authorize_row
    )


def _authorize_rest_loan_project(actor, project_id, represented_pm_id):
    try:
        return personnel_schedule_project(actor, project_id, represented_pm_id, "request")
    except PermissionDenied:
        return personnel_schedule_project(actor, project_id, represented_pm_id, "extract")


def request_intern_rest_loans(actor, *, request_key, rows):
    """跨 PM 领用预计调休实习生：走带归还期的 SECONDMENT 借调闭环，不改变直属经理。"""

    def authorize_row(row):
        _authorize_rest_loan_project(actor, row.get("project_id"), row.get("represented_pm_id"))
        require_arrangement_scope(row, "LEAVE")

    def authorize(item, row):
        leave = require_arrangement_scope(row, "LEAVE")
        lock_schedule_projects(row.get("project_id"), leave.project_id)
        authorize_row(row)

    def apply(item, row):
        today = schedule_today()
        starts_on, ends_on = _loan_dates(row)
        if starts_on < today:
            raise SchedulingConflict("PAST_DATE")
        leave = arrangement_for(item, row, "LEAVE")
        check_version(leave, row.get("version"))
        if (
            leave.rest_mode != "PLANNED"
            or leave.status not in {"CONFIRMED", "ACTIVE"}
            or leave.restored_on is not None
        ):
            raise SchedulingConflict("REST_UNAVAILABLE", current_version=leave.version)
        if PersonnelArrangement.objects.filter(leave_record=leave, occupies_leave=True).exists():
            raise SchedulingConflict("REST_HAS_ACTIVE_CLAIM", current_version=leave.version)
        if starts_on < leave.starts_on or (leave.ends_on is not None and starts_on > leave.ends_on):
            raise SchedulingConflict("INVALID_DATES", current_version=leave.version)
        period = require_scheduling_person(item.person, "INTERN", day=today)
        if period.manager_id != leave.manager_id:
            raise SchedulingConflict("OWNERSHIP_CHANGED", current_version=leave.version)
        _, target = _authorize_rest_loan_project(actor, row["project_id"], row["represented_pm_id"])
        if target.pk == leave.project_id or target.pm_id == leave.manager_id:
            raise SchedulingConflict("SAME_PROJECT", current_version=leave.version)
        require_work_project(target, starts_on, current_version=leave.version)
        _require_management_window(period, starts_on, ends_on, version=leave.version)
        code, conflict = find_secondment_conflict(
            item.person_id, starts_on, ends_on, unreturned_only=True
        )
        if code:
            raise SchedulingConflict(code, current_version=leave.version, conflict=conflict)
        _loan_conflicts(item.person_id, starts_on, ends_on)
        loan = PersonnelArrangement.objects.create(
            person_id=item.person_id,
            project=target,
            manager_id=target.pm_id,
            actor=item.request.actor,
            kind=LOAN_KIND,
            status="PENDING",
            starts_on=starts_on,
            ends_on=ends_on,
            version=1,
            leave_record=leave,
            occupies_leave=True,
            source={
                "original_project_id": leave.project_id,
                "original_pm_id": leave.manager_id,
                "planned_ends_on": ends_on.isoformat(),
                "planned_rest_ends_on": leave.ends_on.isoformat() if leave.ends_on else "",
                "loan_subtype": "PLANNED_REST_BORROW",
                "leave_record_id": leave.pk,
                "management_evidence_id": period.evidence_id,
                "request_item_id": item.pk,
            },
        )
        return _save_loan(item, loan, "loan_requested")

    return scheduling_operation(
        actor,
        request_key,
        "intern_rest_loan_request",
        rows,
        authorize,
        apply,
        authorize_row=authorize_row,
    )


def _decision_values(row, version):
    approved = row.get("approved")
    reason = row.get("reason", "")
    if type(approved) is not bool or not isinstance(reason, str) or len(reason) > 1000:
        raise ValueError("invalid decision")
    if not approved and not reason.strip():
        raise SchedulingConflict("REJECTION_REASON_REQUIRED", current_version=version)
    return approved, reason.strip() if not approved else ""


def _is_planned_rest_borrow(loan) -> bool:
    return (
        loan.leave_record_id is not None or loan.source.get("loan_subtype") == "PLANNED_REST_BORROW"
    )


def _revalidate_live_loan(loan, person, today, *, booking=True):
    is_rest_borrow = _is_planned_rest_borrow(loan)
    expected_class = "INTERN" if is_rest_borrow else "FULL_TIME"
    try:
        period = require_scheduling_person(person, expected_class, day=today)
    except (SchedulingConflict, SchedulingVerificationRequired) as exc:
        exc.current_version = loan.version
        raise
    if is_rest_borrow:
        allowed_leave_statuses = (
            {"CONFIRMED", "ACTIVE"}
            if loan.status == "PENDING"
            else {"CONFIRMED", "ACTIVE", "CLAIMED"}
        )
        leave = PersonnelArrangement.objects.filter(
            pk=loan.leave_record_id,
            person_id=person.pk,
            kind="LEAVE",
            rest_mode="PLANNED",
        ).first()
        if (
            leave is None
            or leave.restored_on is not None
            or leave.status not in allowed_leave_statuses
            or leave.manager_id != period.manager_id
        ):
            raise SchedulingConflict("REST_UNAVAILABLE", current_version=loan.version)
        _, target = _authorize_rest_loan_project(loan.actor, loan.project_id, loan.manager_id)
    else:
        original = Project.objects.get(pk=handling_project(loan))
        _require_origin(person.pk, original, period, today)
        _, target = personnel_schedule_project(
            loan.actor, loan.project_id, loan.manager_id, "request"
        )
    require_work_project(target, loan.starts_on, current_version=loan.version)
    _require_management_window(period, loan.starts_on, loan.ends_on, version=loan.version)
    _loan_conflicts(person.pk, loan.starts_on, loan.ends_on, loan=loan, booking=booking)
    return period


def _pending_decision(loan, row):
    check_version(loan, row.get("version"))
    if loan.status != "PENDING":
        raise SchedulingConflict("INVALID_STATE", current_version=loan.version)
    return _decision_values(row, loan.version)


def _apply_decision(
    item, loan, *, represented_pm_id, approved, reason, approval_status, historical_basis=None
):
    before = {**arrangement_snapshot(loan), **_loan_details(loan)}
    decided_at = timezone.now().isoformat()
    loan.status = approval_status if approved else "REJECTED"
    loan.version += 1
    loan.source = {
        **loan.source,
        "decided_at": decided_at,
        "decision_actor_id": item.request.actor_id,
        "decision_reason": reason,
    }
    if approved:
        loan.source["confirmed_at"] = decided_at
        if historical_basis is not None:
            loan.source["return_mode"] = "HISTORICAL_BACKFILL"
            if approval_status == "ENDED" and loan.ends_on is not None:
                loan.source["actual_returned_on"] = loan.ends_on.isoformat()
            loan.source["historical_confirmation"] = {
                "actor_id": item.request.actor_id,
                "represented_pm_id": represented_pm_id,
                "confirmed_at": decided_at,
                "starts_on": loan.starts_on.isoformat(),
                "ends_on": loan.ends_on.isoformat(),
                **historical_basis,
            }
    if not approved and loan.occupies_leave:
        loan.occupies_leave = False
    loan.save(update_fields=["status", "version", "source", "occupies_leave"])
    return _save_loan(
        item,
        loan,
        "loan_confirmed" if approved else "loan_rejected",
        represented_pm_id=represented_pm_id,
        before=before,
        decided_at=decided_at,
        decision_reason=reason,
    )


def decide_personnel_loans(actor, *, request_key, rows):
    def authorize_row(row):
        authorize_live_decision(actor, row, "SECONDMENT")

    def authorize(item, row):
        authorize_live_decision(actor, row, "SECONDMENT", lock=True)

    def apply(item, row):
        loan = arrangement_for(item, row, LOAN_KIND)
        approved, reason = _pending_decision(loan, row)
        loan.source = {**loan.source, **live_route(loan)}
        if approved:
            if row["project_id"] == loan.project_id:
                raise SchedulingConflict("SAME_PROJECT", current_version=loan.version)
            if loan.starts_on < schedule_today():
                raise SchedulingConflict("PAST_DATE", current_version=loan.version)
            period = _revalidate_live_loan(loan, item.person, schedule_today())
            loan.source["handling_management_evidence_id"] = period.evidence_id
            if loan.leave_record_id is not None:
                leave = PersonnelArrangement.objects.select_for_update().get(
                    pk=loan.leave_record_id
                )
                leave.status = "CLAIMED"
                leave.version += 1
                leave.save(update_fields=["status", "version"])
        return _apply_decision(
            item,
            loan,
            represented_pm_id=row["represented_pm_id"],
            approved=approved,
            reason=reason,
            approval_status="CONFIRMED",
        )

    return scheduling_operation(
        actor, request_key, "loan_decide", rows, authorize, apply, authorize_row=authorize_row
    )


def _finish_loans(actor, request_key, rows, *, action):
    def authorize_row(row):
        loan = require_arrangement_scope(row, LOAN_KIND, project_id=row["project_id"])
        if action == "change" and "historical_evidence" in loan.source:
            authorize_historical_cancel(actor, loan, row["represented_pm_id"])
        else:
            authorize_project_row(actor, row, action)

    def authorize(item, row):
        loan = arrangement_for(item, row, LOAN_KIND)
        lock_schedule_projects(loan.project_id, handling_project(loan))
        authorize_row(row)

    def apply(item, row):
        loan = arrangement_for(item, row, LOAN_KIND)
        check_version(loan, row.get("version"))
        before = {**arrangement_snapshot(loan), **_loan_details(loan)}
        if action == "change" and loan.status in {"PENDING", "CONFIRMED"}:
            loan.status = "CANCELLED"
            if loan.leave_record_id is not None and loan.occupies_leave:
                from .intern_rests import (
                    _close_members_and_work,
                    _entry_snapshot,
                    _evidence,
                    _intern_management,
                    _prepare_rest_projects,
                    employment_type_evidence,
                    restore_planned_rest_origin,
                )

                leave = PersonnelArrangement.objects.select_for_update().get(
                    pk=loan.leave_record_id
                )
                loan.occupies_leave = False
                if leave.status in {"CONFIRMED", "ACTIVE", "CLAIMED"} and leave.restored_on is None:
                    today = schedule_today()
                    leave_src = dict(leave.source) if isinstance(leave.source, dict) else {}
                    if leave.starts_on <= today and "evidence_id" not in leave_src:
                        period = _intern_management(item.person, today)
                        classification_ev = employment_type_evidence(item.person)
                        work_to_close = _prepare_rest_projects(leave)
                        members, closed_work = _close_members_and_work(leave, work_to_close)
                        snapshot = _entry_snapshot(
                            leave, period, classification_ev, members, closed_work
                        )
                        entry_ev = _evidence(leave, snapshot)
                        leave_src["evidence_id"] = entry_ev.pk
                        leave.source = leave_src
                    if leave.ends_on is not None and leave.ends_on < today:
                        restored_on = leave.ends_on + today.resolution
                        evidence, _, _ = restore_planned_rest_origin(
                            leave, item.person, restored_on, actor=leave.actor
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
                                "source",
                                "version",
                            ]
                        )
                    else:
                        leave.status = "ACTIVE" if leave.starts_on <= today else "CONFIRMED"
                        leave.version += 1
                        leave.save(update_fields=["status", "source", "version"])
        elif action == "return" and loan.status == "ACTIVE":
            today = schedule_today()
            # 当前借调到期不自动结束，超过计划截止日仍须由借入方归还；归还当日为实际最后一天。
            # 历史补办的借调仍按截止日自动结束，只能在计划区间内提前归还。
            if (
                loan.ends_on is None
                or today < loan.starts_on
                or ("historical_evidence" in loan.source and today > loan.ends_on)
            ):
                raise SchedulingConflict("OUTSIDE_LOAN_WINDOW", current_version=loan.version)
            if (
                today > loan.ends_on
                and effective_secondments(loan.person_id)
                .exclude(pk=loan.pk)
                .filter(starts_on__gt=loan.ends_on, starts_on__lte=today)
                .exists()
            ):
                raise SchedulingConflict("FOLLOWING_PLAN_EXISTS", current_version=loan.version)
            loan.status = "RETURNED"
            loan.ends_on = today
            loan.source = {
                **loan.source,
                "actual_returned_on": today.isoformat(),
                "return_mode": "MANUAL_RETURN",
            }
        else:
            raise SchedulingConflict("INVALID_STATE", current_version=loan.version)
        loan.version += 1
        loan.save(update_fields=["status", "ends_on", "version", "source", "occupies_leave"])
        result = _save_loan(
            item,
            loan,
            f"loan_{loan.status.lower()}",
            represented_pm_id=row["represented_pm_id"],
            before=before,
        )
        if loan.status == "RETURNED":
            today = schedule_today()
            origin_pid = handling_project(loan)
            origin_pm_id = loan.source.get("handling_pm_id") or loan.source.get("original_pm_id")
            if _is_planned_rest_borrow(loan) and loan.leave_record_id is not None:
                from .intern_rests import restore_planned_rest_origin

                leave = PersonnelArrangement.objects.select_for_update().get(
                    pk=loan.leave_record_id
                )
                resume_day = today + today.resolution
                restore_planned_rest_origin(
                    leave,
                    item.person,
                    resume_day,
                    actor=item.request.actor,
                    emit_ended_notice=False,
                )
                raw_planned_rest_end = loan.source.get("planned_rest_ends_on")
                if isinstance(raw_planned_rest_end, str) and raw_planned_rest_end:
                    planned_rest_end = schedule_date(raw_planned_rest_end)
                    if today < planned_rest_end:
                        from .personnel_notices import system_event

                        system_event(
                            f"planned_rest_early_returned:{loan.pk}:{loan.version}",
                            "planned_rest_early_returned",
                            {
                                **arrangement_snapshot(loan),
                                "original_pm_id": origin_pm_id,
                                "original_project_id": origin_pid,
                                "actual_returned_on": today.isoformat(),
                                "resume_work_on": resume_day.isoformat(),
                                "planned_rest_ends_on": planned_rest_end.isoformat(),
                            },
                            origin_pm_id,
                        )
            origin_project = Project.objects.filter(pk=origin_pid).first() if origin_pid else None
            origin_ended = origin_project is None
            if origin_project is not None:
                try:
                    require_work_project(origin_project, today)
                except (SchedulingConflict, SchedulingVerificationRequired):
                    origin_ended = True
            if origin_ended:
                from .personnel_notices import system_event

                system_event(
                    f"return_origin_project_ended:{loan.pk}:{loan.version}",
                    "return_origin_project_ended",
                    {
                        **arrangement_snapshot(loan),
                        "original_pm_id": origin_pm_id,
                        "original_project_id": origin_pid,
                    },
                    origin_pm_id,
                )
        return result

    return scheduling_operation(
        actor, request_key, f"loan_{action}", rows, authorize, apply, authorize_row=authorize_row
    )


def cancel_personnel_loans(actor, *, request_key, rows):
    return _finish_loans(actor, request_key, rows, action="change")


def return_personnel_loans(actor, *, request_key, rows):
    return _finish_loans(actor, request_key, rows, action="return")


def _require_start_authority(loan, person, today):
    # 已确认的计划开始时按计划区间复核；仍在使用中的其他借调由调用方先行拦截。
    period = _revalidate_live_loan(loan, person, today, booking=False)
    validate_approved_route(loan, period, today)
    if loan.source.get("release_id") is not None or _is_planned_rest_borrow(loan):
        approver = User.objects.get(pk=loan.source["decision_actor_id"])
        personnel_schedule_project(approver, handling_project(loan), period.manager_id, "confirm")
    else:
        personnel_schedule_project(loan.actor, handling_project(loan), period.manager_id, "request")
    return period


@transaction.atomic
def _run_loan_plan(arrangement_id, version, *, start):
    person_id = (
        PersonnelArrangement.objects.filter(pk=arrangement_id, kind=LOAN_KIND)
        .values_list("person_id", flat=True)
        .first()
    )
    if person_id is None:
        return {"status": "STALE"}
    person = Person.objects.select_for_update(no_key=True).get(pk=person_id)
    loan = PersonnelArrangement.objects.select_for_update().get(pk=arrangement_id)
    expected = "CONFIRMED" if start else "ACTIVE"
    if type(version) is not int or loan.version != version or loan.status != expected:
        return {"status": "STALE", "version": loan.version}
    blocked = {"status": "BLOCKED", "version": loan.version}
    if loan.ends_on is None or not isinstance(loan.source, dict):
        return {**blocked, "error_code": "LOAN_SOURCE_UNVERIFIED"}
    today = schedule_today()
    if (start and loan.starts_on > today) or (not start and loan.ends_on >= today):
        return {"status": "NOT_DUE", "version": loan.version}
    request_item_id = loan.source.get("request_item_id")
    original_project_id = handling_project(loan)
    authorized_actor_id = loan.source.get("decision_actor_id")
    if any(
        type(pk) is not int for pk in (request_item_id, original_project_id, authorized_actor_id)
    ):
        return {**blocked, "error_code": "LOAN_SOURCE_UNVERIFIED"}
    item = PersonnelScheduleItem.objects.filter(
        pk=request_item_id,
        person_id=loan.person_id,
        request__actor_id=loan.actor_id,
        request__action__in=[
            "loan_request",
            "historical_loan_request",
            "intern_rest_loan_request",
        ],
        result__arrangement_id=loan.pk,
    ).first()
    if item is None:
        return {**blocked, "error_code": "LOAN_SOURCE_UNVERIFIED"}
    if not start and "historical_evidence" not in loan.source:
        # 当前借调到期只提醒，须借入 PM 或其项目 PA 主动归还。
        return {**blocked, "error_code": "RETURN_REQUIRED"}
    try:
        lock_schedule_projects(loan.project_id, original_project_id)
        if start:
            # 上线前已存在的后续预订：前一段借调归还前不开始。
            if (
                unreturned_secondments(person.pk)
                .filter(status="ACTIVE")
                .exclude(pk=loan.pk)
                .exists()
            ):
                raise SchedulingConflict("AWAITING_RETURN")
            if loan.ends_on < today:
                raise SchedulingConflict("LOAN_WINDOW_ELAPSED")
            start_period = _require_start_authority(loan, person, today)
    except (SchedulingConflict, SchedulingVerificationRequired) as exc:
        return {**blocked, "error_code": exc.code}
    except (PermissionDenied, ObjectDoesNotExist):
        return {**blocked, "error_code": "FORBIDDEN"}
    if start and loan.leave_record_id is not None:
        from .intern_rests import (
            _close_members_and_work,
            _entry_snapshot,
            _evidence,
            _prepare_rest_projects,
            employment_type_evidence,
        )

        leave = PersonnelArrangement.objects.select_for_update().get(pk=loan.leave_record_id)
        leave_src = dict(leave.source) if isinstance(leave.source, dict) else {}
        if leave.status == "CONFIRMED" or "evidence_id" not in leave_src:
            try:
                work_to_close = _prepare_rest_projects(leave)
                classification_ev = employment_type_evidence(person)
            except (SchedulingConflict, SchedulingVerificationRequired) as exc:
                return {**blocked, "error_code": exc.code}
            members, closed_work = _close_members_and_work(leave, work_to_close)
            snapshot = _entry_snapshot(leave, start_period, classification_ev, members, closed_work)
            entry_ev = _evidence(leave, snapshot)
            leave_src["evidence_id"] = entry_ev.pk
        leave.status = "RESTORED"
        leave.resolution_kind = "BORROWED_END"
        leave.restored_on = max(leave.starts_on, loan.starts_on)
        leave.source = leave_src
        leave.version += 1
        leave.save(update_fields=["status", "resolution_kind", "restored_on", "source", "version"])
    before = {**arrangement_snapshot(loan), **_loan_details(loan)}
    loan.status = "ACTIVE" if start else "ENDED"
    if not start and "historical_evidence" in loan.source:
        loan.source = {
            **loan.source,
            "return_mode": "HISTORICAL_BACKFILL",
            "actual_returned_on": loan.ends_on.isoformat(),
        }
    loan.version += 1
    loan.save(update_fields=["status", "version", "source"])
    return record_arrangement_change(
        item,
        loan,
        "loan_started" if start else "loan_ended",
        actor=loan.actor,
        before=before,
        system=True,
        authorized_actor_id=authorized_actor_id,
        **_loan_details(loan),
    )


def start_personnel_loan(arrangement_id, *, version):
    return _run_loan_plan(arrangement_id, version, start=True)


def expire_personnel_loan(arrangement_id, *, version):
    return _run_loan_plan(arrangement_id, version, start=False)


def personnel_project_loans(actor, *, project_id, day=None):
    personnel_schedule_project(actor, project_id, None, "read")
    day = schedule_today() if day is None else schedule_date(day)
    loans = covering_secondments(
        PersonnelArrangement.objects.filter(
            project_id=project_id,
            kind=LOAN_KIND,
            status__in=EXECUTED_SECONDMENT_STATUSES,
            ends_on__isnull=False,
        ),
        day,
    )
    return [arrangement_snapshot(loan) for loan in loans.order_by("person_id", "pk")]


def _historical_project_pm(project_id, starts_on, ends_on):
    project = Project.objects.get(pk=project_id)
    periods = list(
        SchedulingProjectManagerPeriod.objects.filter(
            project=project, starts_on__lte=ends_on, superseded_at__isnull=True
        )
        .filter(Q(ends_on__isnull=True) | Q(ends_on__gte=starts_on))
        .select_related("evidence")[:2]
    )
    return verified_project_pm_period(project.pm_id, periods, starts_on, ends_on)


def verified_project_pm_period(current_pm_id, periods, starts_on, ends_on):
    """Validate a single covering period against the complete set of overlaps."""
    if len(periods) == 1:
        period = periods[0]
        if (
            period.evidence.verified
            and period.starts_on <= starts_on
            and (
                period.ends_on >= ends_on if period.ends_on else period.manager_id == current_pm_id
            )
        ):
            return period
    raise SchedulingVerificationRequired("PROJECT_PM_UNVERIFIED")


def _authorize_historical_project(actor, project_id, represented_pm_id, action, dates):
    actor = active_schedule_actor(actor)
    actor_person_id = active_person_id(actor)
    if actor_person_id is None:
        raise PermissionDenied
    require_business_permission(
        actor, f"annotation.{action}_personnel_schedule", owner_person_id=actor_person_id
    )
    try:
        period = _historical_project_pm(project_id, *dates)
    except SchedulingVerificationRequired:
        # The live operator may learn that evidence is missing, never infer historical ownership.
        personnel_schedule_project(actor, project_id, represented_pm_id, action)
        raise
    if period.manager_id != represented_pm_id:
        raise PermissionDenied
    if (
        actor_person_id != represented_pm_id
        and not ProjectRoleAssignment.objects.filter(
            project_id=project_id, person_id=actor_person_id, role="PA"
        ).exists()
    ):
        raise PermissionDenied
    return period


def authorize_historical_cancel(actor, plan, represented_pm_id):
    if represented_pm_id != plan.manager_id:
        raise PermissionDenied
    end = plan.ends_on or schedule_date(plan.source.get("verified_through"))
    _authorize_historical_project(
        actor, plan.project_id, represented_pm_id, "change", (plan.starts_on, end)
    )


def _historical_evidence(row, dates):
    ids = row.get("evidence_ids")
    if (
        not isinstance(ids, list)
        or not ids
        or any(type(pk) is not int or pk <= 0 for pk in ids)
        or len(ids) != len(set(ids))
    ):
        raise PermissionDenied
    evidence = list(
        PersonnelScheduleEvidence.objects.filter(
            pk__in=ids, verified=True, source_system=OUTPUT_EVIDENCE_SOURCE
        ).order_by("pk")
    )
    if len(evidence) != len(ids):
        raise PermissionDenied
    snapshots = []
    for proof in evidence:
        fields = proof.snapshot
        if not isinstance(fields, dict) or not isinstance(fields.get("attendance_hours"), str):
            raise PermissionDenied
        try:
            day = schedule_date(fields.get("work_date"))
            hours = Decimal(fields.get("attendance_hours"))
        except (ValueError, TypeError, InvalidOperation):
            raise PermissionDenied from None
        if (
            type(fields.get("person_id")) is not int
            or type(fields.get("project_id")) is not int
            or fields["person_id"] != row["person_id"]
            or fields.get("project_id") != row["project_id"]
            or fields.get("confirmation_status") != "已确认"
            or not proof.source_key
            or not proof.source_version
            or not all(
                isinstance(fields.get(key), str) and fields[key].strip()
                for key in ("logical_source_id", "source_record_key")
            )
            or not hours.is_finite()
            or hours <= 0
            or not dates[0] <= day <= dates[1]
        ):
            raise PermissionDenied
        snapshots.append(
            {
                "id": proof.pk,
                "source_system": proof.source_system,
                "source_key": proof.source_key,
                "source_version": proof.source_version,
                "snapshot": fields,
            }
        )
    return snapshots


def _historical_origin(person_id, project_id, dates, *, version=0, allow_planned_rest_intern=False):
    starts_on, ends_on = dates
    original = _historical_project_pm(project_id, starts_on, ends_on)
    management = management_on(person_id, starts_on)
    _require_management_window(management, starts_on, ends_on, version=version)
    if management.classification == "UNKNOWN":
        raise SchedulingVerificationRequired("CLASSIFICATION_UNVERIFIED", current_version=version)
    planned_leave_ev_ids: list[int] = []
    if management.classification == "INTERN":
        if not allow_planned_rest_intern:
            raise SchedulingConflict("CLASSIFICATION_INELIGIBLE", current_version=version)
        planned_leaves = PersonnelArrangement.objects.filter(
            person_id=person_id,
            project_id=project_id,
            manager_id=management.manager_id,
            kind="LEAVE",
            rest_mode="PLANNED",
            starts_on__lte=starts_on,
        )
        if not planned_leaves.exists():
            raise SchedulingConflict("CLASSIFICATION_INELIGIBLE", current_version=version)
        planned_leave_ev_ids = [
            pk
            for pk in planned_leaves.values_list("source__evidence_id", flat=True)
            if type(pk) is int
        ]
    elif management.classification != "FULL_TIME":
        raise SchedulingConflict("CLASSIFICATION_INELIGIBLE", current_version=version)
    work = PersonnelArrangement.objects.filter(
        person_id=person_id,
        project_id=project_id,
        manager_id=management.manager_id,
        kind="WORK",
        status__in=["ACTIVE", "ENDED"],
        starts_on__lte=starts_on,
    ).filter(Q(ends_on__isnull=True) | Q(ends_on__gte=ends_on))
    evidence_ids = [
        pk for pk in work.values_list("source__evidence_id", flat=True) if type(pk) is int
    ]
    if not evidence_ids and planned_leave_ev_ids:
        evidence_ids = planned_leave_ev_ids
    verified_work_evidence = list(
        PersonnelScheduleEvidence.objects.filter(pk__in=evidence_ids, verified=True)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    if original.manager_id != management.manager_id or not verified_work_evidence:
        raise SchedulingVerificationRequired(
            "HISTORICAL_ORIGIN_UNVERIFIED", current_version=version
        )
    return original, management, verified_work_evidence


def request_historical_personnel_loans(actor, *, request_key, rows, require_exception=False):
    """Internal entry for the reconciliation flow after validating actual output evidence."""

    def authorize_row(row):
        dates = _loan_dates(row)
        _authorize_historical_project(
            actor, row["project_id"], row["represented_pm_id"], "recheck", dates
        )
        _historical_evidence(row, dates)

    def authorize(item, row):
        lock_schedule_projects(row["project_id"], row["original_project_id"])
        authorize_row(row)

    def apply(item, row):
        dates = _loan_dates(row)
        if require_exception:
            from .personnel_backfills import require_uncovered

            require_uncovered(row)
        if dates[1] > schedule_today():
            raise SchedulingConflict("FUTURE_HISTORICAL_DATE")
        if row["project_id"] == row["original_project_id"]:
            raise SchedulingConflict("SAME_PROJECT")
        if item.person.person_type != "INTERNAL":
            raise SchedulingConflict("PERSON_INELIGIBLE")
        target = _historical_project_pm(row["project_id"], *dates)
        original, management, _ = _historical_origin(
            item.person_id,
            row["original_project_id"],
            dates,
            allow_planned_rest_intern=True,
        )
        source = {
            "original_pm_id": original.manager_id,
            "management_evidence_id": management.evidence_id,
            "project_manager_period_ids": [original.pk, target.pk],
            "historical_evidence": _historical_evidence(row, dates),
        }
        return _new_loan(item, target.manager_id, row, dates, source, status="PENDING")

    return scheduling_operation(
        actor,
        request_key,
        "historical_loan_request",
        rows,
        authorize,
        apply,
        authorize_row=authorize_row,
    )


def decide_historical_personnel_loans(actor, *, request_key, rows):
    """Confirm the actual inclusive loan period against historical authority and evidence."""

    def authorize_row(row):
        loan = require_arrangement_scope(
            row,
            LOAN_KIND,
            source__original_project_id=row["project_id"],
            source__historical_evidence__isnull=False,
        )
        _authorize_historical_project(
            actor,
            row["project_id"],
            row["represented_pm_id"],
            "confirm",
            (loan.starts_on, loan.ends_on),
        )

    def authorized_origin(loan, row):
        original, management, work_evidence_ids = _historical_origin(
            loan.person_id,
            row["project_id"],
            (loan.starts_on, loan.ends_on),
            version=loan.version,
            allow_planned_rest_intern=True,
        )
        if original.manager_id != row["represented_pm_id"]:
            raise PermissionDenied
        return original, management, work_evidence_ids

    def authorize(item, row):
        loan = arrangement_for(item, row, LOAN_KIND)
        lock_schedule_projects(loan.project_id, handling_project(loan))
        authorize_row(row)
        if item.status != "PENDING":
            authorized_origin(loan, row)

    def apply(item, row):
        loan = arrangement_for(item, row, LOAN_KIND)
        original, management, work_evidence_ids = authorized_origin(loan, row)
        approved, reason = _pending_decision(loan, row)
        historical_basis = None
        if approved:
            dates = (loan.starts_on, loan.ends_on)
            target = _authorize_historical_project(
                loan.actor, loan.project_id, loan.manager_id, "recheck", dates
            )
            try:
                snapshots = _historical_evidence(
                    {
                        "person_id": loan.person_id,
                        "project_id": loan.project_id,
                        "evidence_ids": [
                            proof["id"] for proof in loan.source["historical_evidence"]
                        ],
                    },
                    dates,
                )
            except PermissionDenied:
                snapshots = None
            if snapshots != loan.source["historical_evidence"]:
                raise SchedulingVerificationRequired(
                    "LOAN_EVIDENCE_CHANGED", current_version=loan.version
                )
            _loan_conflicts(loan.person_id, *dates, loan=loan, booking=False)
            historical_basis = {
                "project_manager_period_ids": [original.pk, target.pk],
                "project_manager_period_versions": [original.version, target.version],
                "project_manager_evidence_ids": [original.evidence_id, target.evidence_id],
                "management_period_id": management.pk,
                "management_period_version": management.version,
                "management_evidence_id": management.evidence_id,
                "work_evidence_ids": work_evidence_ids,
            }
        return _apply_decision(
            item,
            loan,
            represented_pm_id=row["represented_pm_id"],
            approved=approved,
            reason=reason,
            approval_status="ACTIVE" if loan.ends_on == schedule_today() else "ENDED",
            historical_basis=historical_basis,
        )

    return scheduling_operation(
        actor,
        request_key,
        "historical_loan_decide",
        rows,
        authorize,
        apply,
        authorize_row=authorize_row,
    )
