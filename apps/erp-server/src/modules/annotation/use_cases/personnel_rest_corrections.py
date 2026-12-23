"""A source correction can supersede only the selected leave's own restoration."""

from contextlib import suppress
from datetime import date

from django.core.exceptions import PermissionDenied
from django.db import models, transaction
from django.utils import timezone

from modules.audit.services import record_business_operation
from modules.hr import services as hr_services
from modules.hr.models import EmploymentAssignment

from ..models import (
    PersonnelArrangement,
    PersonnelManagementPeriod,
    PersonnelOutputObservation,
    PersonnelScheduleEvent,
    PersonnelScheduleEvidence,
    ProjectMember,
)
from .intern_rests import _entry_evidence, _plan_item
from .personnel_loans import _historical_project_pm
from .personnel_scheduling import SchedulingConflict, SchedulingVerificationRequired
from .personnel_scheduling_access import personnel_schedule_project
from .personnel_scheduling_state import (
    day_start,
    effective_management_periods,
    require_work_project,
    schedule_today,
)


def _retire_bridge(state):
    if state.get("period_id"):
        period = PersonnelManagementPeriod.objects.get(pk=state["period_id"])
        period.superseded_at = timezone.now()
        period.version += 1
        period.save(update_fields=["superseded_at", "version"])
    if state.get("work_id"):
        work = PersonnelArrangement.objects.get(pk=state["work_id"])
        work.status = "SUPERSEDED"
        work.version += 1
        work.save(update_fields=["status", "version"])
    if state.get("member_id"):
        member = ProjectMember.objects.get(pk=state["member_id"])
        member.exited_at = member.joined_at
        member.status = "EXITED"
        member.save(update_fields=["exited_at", "status"])


def _bridge(person, observation, claim, entry, end, version):
    """The authorized claim proves destination. Output alone cannot establish ownership."""
    if claim.status != "ACTIVE":
        try:
            personnel_schedule_project(claim.actor, claim.project_id, claim.manager_id, "extract")
        except PermissionDenied:
            return {"ownership_reason": "CLAIM_AUTHORITY_REVOKED"}
    day = observation.work_date
    if (
        effective_management_periods(person.pk)
        .filter(starts_on__lte=day)
        .filter(models.Q(ends_on__gte=day) | models.Q(ends_on__isnull=True))
        .exists()
    ):
        return {}
    future = (
        effective_management_periods(person.pk)
        .filter(starts_on__gt=day)
        .order_by("starts_on")
        .first()
    )
    limits = [value for value in (end, future.starts_on if future else None) if value]
    existing = PersonnelArrangement.objects.filter(
        person=person, kind="WORK", status__in=("ACTIVE", "ENDED")
    ).filter(models.Q(ends_on__isnull=True) | models.Q(ends_on__gte=day))
    if existing.filter(starts_on__lte=day).exists():
        return {}
    next_work = existing.order_by("starts_on").first()
    if next_work:
        limits.append(next_work.starts_on)
    members = ProjectMember.objects.filter(person=person, member_type="INTERNAL").filter(
        models.Q(exited_at__isnull=True) | models.Q(exited_at__gt=day_start(day))
    )
    if members.filter(joined_at__lte=day_start(day)).exists():
        return {}
    next_member = members.order_by("joined_at").first()
    if next_member:
        limits.append(timezone.localdate(next_member.joined_at))
    try:
        require_work_project(claim.project, schedule_today())
        live_project = True
    except (SchedulingConflict, SchedulingVerificationRequired):
        live_project = False
    if not live_project or person.employment_status != "EMPLOYED" or person.status != "ACTIVE":
        # The effective attendance is historical. No continuing/projected appointment is approved.
        if day >= schedule_today():
            return {}
        limits.append(day + date.resolution)
    until = min(limits) if limits else None
    if until and until <= day:
        return {}
    if (
        until is None
        and claim.manager_id != person.manager_id
        and not EmploymentAssignment.objects.filter(
            person=person, is_primary=True, effective_from__gt=day
        ).exists()
    ):
        try:
            with transaction.atomic():
                hr_services.update_person_manager_for_rest_resume(
                    claim.actor,
                    person.pk,
                    manager_id=claim.manager_id,
                    effective_date=day,
                    rest_id=claim.pk,
                )
        except hr_services.PersonManagerSyncError as exc:
            return {"ownership_reason": exc.code}
    last_day = until - date.resolution if until else None
    proof = PersonnelScheduleEvidence.objects.create(
        source_system="personnel_rest",
        source_key=f"output:{claim.leave_record_id}",
        source_version=str(version),
        verified=True,
        snapshot={
            "person_id": person.pk,
            "claim_id": claim.pk,
            "claim_version": claim.version,
            "entry_evidence_id": entry.pk,
            "attendance_evidence_id": observation.evidence_id,
            "classification": "INTERN",
            "classification_evidence_id": entry.snapshot["classification_evidence_id"],
            "project_id": claim.project_id,
            "manager_id": claim.manager_id,
            "actor_kind": "SYSTEM",
            "authorized_actor_id": claim.actor_id,
            "starts_on": day.isoformat(),
        },
    )
    period = PersonnelManagementPeriod.objects.create(
        person=person,
        manager_id=claim.manager_id,
        starts_on=day,
        ends_on=last_day,
        classification="INTERN",
        evidence=proof,
        confirmed_by=claim.actor,
        version=1,
    )
    work = PersonnelArrangement.objects.create(
        person=person,
        project_id=claim.project_id,
        manager_id=claim.manager_id,
        actor=claim.actor,
        kind="WORK",
        status="ENDED" if until else "ACTIVE",
        starts_on=day,
        ends_on=last_day,
        version=1,
        source={"resume_id": claim.pk, "evidence_id": proof.pk, "output_correction": True},
    )
    member = ProjectMember.objects.create(
        person=person,
        project_id=claim.project_id,
        member_type="INTERNAL",
        joined_at=day_start(day),
        exited_at=day_start(until) if until else None,
        status="EXITED" if until else "ACTIVE",
        name_snapshot=person.name,
        employee_no_snapshot=person.employee_no,
    )
    return {"period_id": period.pk, "work_id": work.pk, "member_id": member.pk}


def _planned_rest_bridge(person, observation, leave, end, version):
    """Restore original PM's project relationship when an unborrowed planned rest ends early."""
    from ..models import Project

    day = observation.work_date
    target_pid = leave.project_id
    try:
        obs_pm = _historical_project_pm(observation.project_id, day, day).manager_id
    except SchedulingVerificationRequired:
        obs_pm = None
    if obs_pm == leave.manager_id:
        target_pid = observation.project_id
    proj = Project.objects.filter(pk=target_pid, pm_id=leave.manager_id).first()
    if proj is None:
        return {}
    existing = PersonnelArrangement.objects.filter(
        person=person, kind="WORK", status__in=("ACTIVE", "ENDED")
    ).filter(models.Q(ends_on__isnull=True) | models.Q(ends_on__gte=day))
    if existing.filter(project_id=target_pid, starts_on__lte=day).exists():
        return {}
    limits = [value for value in (end,) if value]
    next_work = existing.filter(starts_on__gt=day).order_by("starts_on").first()
    if next_work:
        limits.append(next_work.starts_on)
    members = ProjectMember.objects.filter(person=person, member_type="INTERNAL").filter(
        models.Q(exited_at__isnull=True) | models.Q(exited_at__gt=day_start(day))
    )
    next_member = (
        members.filter(project_id=target_pid, joined_at__gt=day_start(day))
        .order_by("joined_at")
        .first()
    )
    if next_member:
        limits.append(timezone.localdate(next_member.joined_at))
    try:
        require_work_project(proj, schedule_today())
        live_project = True
    except (SchedulingConflict, SchedulingVerificationRequired):
        live_project = False
    if not live_project or person.employment_status != "EMPLOYED" or person.status != "ACTIVE":
        if day >= schedule_today():
            return {}
        limits.append(day + date.resolution)
    until = min(limits) if limits else None
    if until and until <= day:
        return {}
    last_day = until - date.resolution if until else None
    proof = PersonnelScheduleEvidence.objects.create(
        source_system="personnel_rest",
        source_key=f"output_planned:{leave.pk}",
        source_version=str(version),
        verified=True,
        snapshot={
            "person_id": person.pk,
            "leave_record_id": leave.pk,
            "attendance_evidence_id": observation.evidence_id,
            "classification": "INTERN",
            "project_id": target_pid,
            "manager_id": leave.manager_id,
            "actor_kind": "SYSTEM",
            "starts_on": day.isoformat(),
        },
    )
    work = PersonnelArrangement.objects.create(
        person=person,
        project_id=target_pid,
        manager_id=leave.manager_id,
        actor=leave.actor,
        kind="WORK",
        status="ENDED" if until else "ACTIVE",
        starts_on=day,
        ends_on=last_day,
        version=1,
        source={
            "restored_from_rest_id": leave.pk,
            "evidence_id": proof.pk,
            "output_correction": True,
        },
    )
    result = {"work_id": work.pk}
    if not members.filter(project_id=target_pid, joined_at__lte=day_start(day)).exists():
        member = ProjectMember.objects.create(
            person=person,
            project_id=target_pid,
            member_type="INTERNAL",
            joined_at=day_start(day),
            exited_at=day_start(until) if until else None,
            status="EXITED" if until else "ACTIVE",
            name_snapshot=person.name,
            employee_no_snapshot=person.employee_no,
        )
        result["member_id"] = member.pk
    return result


def _correct_planned_rest(person, leave, next_start, observations):
    if (
        leave.resolution_kind == "BORROWED_END"
        or PersonnelArrangement.objects.filter(
            leave_record=leave,
            kind="SECONDMENT",
            status__in=["CONFIRMED", "ACTIVE", "RETURNED", "ENDED"],
        ).exists()
    ):
        return
    try:
        _entry_evidence(leave)
    except SchedulingVerificationRequired:
        return
    state = leave.source.get("output_correction", {})
    original = state.get("baseline") or {
        "status": leave.status,
        "day": leave.restored_on.isoformat() if leave.restored_on else None,
        "evidence_id": leave.restoration_evidence_id,
        "resolution_kind": leave.resolution_kind,
    }
    baseline_day = date.fromisoformat(original["day"]) if original["day"] else None
    candidates = [
        row
        for row in observations
        if not row.reason
        and row.work_date >= leave.starts_on
        and (not leave.ends_on or row.work_date <= leave.ends_on)
        and (not next_start or row.work_date < next_start)
        and (not baseline_day or row.work_date < baseline_day)
    ]
    first = candidates[0] if candidates else None
    if state.get("trigger_id") == (first.evidence_id if first else None):
        return
    before = {
        "restored_on": leave.restored_on.isoformat() if leave.restored_on else None,
        "evidence_id": leave.restoration_evidence_id,
        "resolution_kind": leave.resolution_kind,
        "version": leave.version,
        **state,
    }
    _retire_bridge(state)
    observed_pms = set()
    same_pm = False
    if first:
        for pid in {row.project_id for row in candidates if row.work_date == first.work_date}:
            with suppress(SchedulingVerificationRequired):
                observed_pms.add(
                    _historical_project_pm(pid, first.work_date, first.work_date).manager_id
                )
        same_pm = observed_pms == {leave.manager_id}
        bridge = _planned_rest_bridge(person, first, leave, next_start, leave.version + 1)
        correction = {
            "baseline": original,
            "trigger_id": first.evidence_id,
            "match": same_pm,
            **bridge,
        }
        leave.source = {**leave.source, "output_correction": correction}
        leave.status = "RESTORED"
        leave.restored_on = first.work_date
        leave.resolution_kind = "ATTENDANCE_EARLY_RESUME"
        leave.restoration_evidence_id = first.evidence_id
    else:
        correction = {}
        leave.source = {k: v for k, v in leave.source.items() if k != "output_correction"}
        leave.status = original["status"]
        leave.restored_on = baseline_day
        leave.resolution_kind = original.get("resolution_kind", "")
        leave.restoration_evidence_id = original["evidence_id"]
    leave.version += 1
    leave.save(
        update_fields=[
            "source",
            "status",
            "restored_on",
            "resolution_kind",
            "restoration_evidence",
            "version",
        ]
    )
    details = {
        "person_id": person.pk,
        "project_id": leave.project_id,
        "arrangement_id": leave.pk,
        "manager_id": leave.manager_id,
        "original_pm_id": leave.manager_id,
        "rest_mode": "PLANNED",
        "resolution_kind": leave.resolution_kind,
        "target_project_id": first.project_id if first else None,
        "restored_on": leave.restored_on.isoformat() if leave.restored_on else None,
        "prior_trigger_id": state.get("trigger_id"),
        "evidence_id": leave.restoration_evidence_id,
        "version": leave.version,
        "actor_kind": "SYSTEM",
        **correction,
    }
    record_business_operation(
        actor=None,
        action="personnel_schedule.rest_corrected",
        object_type="personnel_schedule",
        object_id=leave.pk,
        before=before,
        after=details,
    )
    event = PersonnelScheduleEvent.objects.create(
        item=_plan_item(leave),
        actor=None,
        represented_pm_id=leave.manager_id,
        event_key=f"rest_correction:{leave.pk}:{leave.version}",
        action="rest_corrected",
        payload={
            **details,
            "observed_pm_ids": sorted(observed_pms),
            "ownership_uncertain": bool(first and not same_pm),
            "planned_receiver_id": leave.manager_id,
            "planned_restoration": leave.ends_on.isoformat() if leave.ends_on else None,
        },
    )
    from .personnel_notices import prepare_schedule_notices

    prepare_schedule_notices(event, system=True)


def _correct(person, leave, next_start, observations):
    if leave.rest_mode == "PLANNED":
        _correct_planned_rest(person, leave, next_start, observations)
        return
    try:
        entry = _entry_evidence(leave)
    except SchedulingVerificationRequired:
        return
    state = leave.source.get("output_correction", {})
    original = state.get("baseline") or {
        "status": leave.status,
        "day": leave.restored_on.isoformat() if leave.restored_on else None,
        "evidence_id": leave.restoration_evidence_id,
    }
    baseline_day = date.fromisoformat(original["day"]) if original["day"] else None
    claim = (
        PersonnelArrangement.objects.filter(
            leave_record=leave, kind="EXTRACT", status__in=["CONFIRMED", "ACTIVE", "SUPERSEDED"]
        )
        .order_by("-pk")
        .first()
    )
    candidates = [
        row
        for row in observations
        if row.work_date >= leave.starts_on
        and (not next_start or row.work_date < next_start)
        and (not baseline_day or row.work_date < baseline_day)
    ]
    first = candidates[0] if candidates else None
    periods = effective_management_periods(person.pk).filter(
        starts_on__range=(leave.starts_on, schedule_today()),
        evidence__verified=True,
    )
    if state.get("period_id"):
        periods = periods.exclude(pk=state["period_id"])
    if next_start:
        periods = periods.filter(starts_on__lt=next_start)
    if baseline_day:
        periods = periods.filter(starts_on__lt=baseline_day)
    if first:
        periods = periods.filter(starts_on__lte=first.work_date)
    independent = periods.order_by("starts_on", "pk").first() if first or state else None
    if independent:
        first = None
    if first and claim:
        # Multiple projects on the first day cannot establish a unique receiving project.
        projects = {row.project_id for row in candidates if row.work_date == first.work_date}
        match = projects == {claim.project_id}
        if match:
            try:
                match = (
                    _historical_project_pm(
                        claim.project_id, first.work_date, first.work_date
                    ).manager_id
                    == claim.manager_id
                )
            except SchedulingVerificationRequired:
                match = False
    else:
        match = False
    if (
        state.get("trigger_id") == (first.evidence_id if first else None)
        and state.get("match", False) == match
        and not independent
    ):
        return
    before = {
        "restored_on": leave.restored_on.isoformat() if leave.restored_on else None,
        "evidence_id": leave.restoration_evidence_id,
        "version": leave.version,
        **state,
    }
    _retire_bridge(state)
    if (
        not independent
        and claim
        and original.get("claim_id") == claim.pk
        and not claim.occupies_leave
    ):
        claim.status = original["claim_status"]
        claim.occupies_leave = True
        claim.version += 1
        claim.save(update_fields=["status", "occupies_leave", "version"])
    if (first or independent) and claim and claim.occupies_leave:
        original["claim_id"] = claim.pk
        original["claim_status"] = claim.status
        if claim.status == "CONFIRMED":
            claim.status = "SUPERSEDED"
        claim.occupies_leave = False
        claim.version += 1
        claim.save(update_fields=["status", "occupies_leave", "version"])
    if first:
        bridge = (
            _bridge(person, first, claim, entry, next_start, leave.version + 1) if match else {}
        )
        correction = {
            "baseline": original,
            "trigger_id": first.evidence_id,
            "match": match,
            **bridge,
        }
        leave.source = {**leave.source, "output_correction": correction}
        leave.status = "RESTORED"
        leave.restored_on = first.work_date
        leave.restoration_evidence_id = first.evidence_id
    else:
        correction = {}
        leave.source = {k: v for k, v in leave.source.items() if k != "output_correction"}
        leave.status = original["status"]
        leave.restored_on = baseline_day
        leave.restoration_evidence_id = original["evidence_id"]
        if independent:
            leave.status = "RESTORED"
            leave.restored_on = independent.starts_on
            leave.restoration_evidence_id = independent.evidence_id
    leave.version += 1
    leave.save(update_fields=["source", "status", "restored_on", "restoration_evidence", "version"])
    details = {
        "person_id": person.pk,
        "project_id": leave.project_id,
        "arrangement_id": leave.pk,
        "manager_id": leave.manager_id,
        "original_pm_id": leave.manager_id,
        "claim_id": claim.pk if claim else None,
        "target_project_id": first.project_id if first else None,
        "restored_on": leave.restored_on.isoformat() if leave.restored_on else None,
        "prior_trigger_id": state.get("trigger_id"),
        "evidence_id": leave.restoration_evidence_id,
        "version": leave.version,
        "actor_kind": "SYSTEM",
        **correction,
    }
    record_business_operation(
        actor=None,
        action="personnel_schedule.rest_corrected",
        object_type="personnel_schedule",
        object_id=leave.pk,
        before=before,
        after=details,
    )
    observed_pms = set()
    uncertain = False
    if first:
        seen_projects = {row.project_id for row in candidates if row.work_date == first.work_date}
        for project_id in seen_projects:
            try:
                observed_pms.add(
                    _historical_project_pm(project_id, first.work_date, first.work_date).manager_id
                )
            except SchedulingVerificationRequired:
                uncertain = True
        uncertain = (
            uncertain
            or len(observed_pms) != 1
            or not match
            or bool(correction.get("ownership_reason"))
        )
    event = PersonnelScheduleEvent.objects.create(
        item=_plan_item(leave),
        actor=None,
        represented_pm_id=leave.manager_id,
        event_key=f"rest_correction:{leave.pk}:{leave.version}",
        action="rest_corrected",
        payload={
            **details,
            "observed_pm_ids": sorted(observed_pms),
            "ownership_uncertain": uncertain,
            "planned_receiver_id": claim.manager_id if claim else None,
            "planned_restoration": claim.starts_on.isoformat() if claim else None,
        },
    )
    from .personnel_notices import prepare_schedule_notices

    prepare_schedule_notices(event, system=True)


def correct_personnel_rests(person):
    rests = list(
        PersonnelArrangement.objects.filter(
            person=person, kind="LEAVE", status__in=("ACTIVE", "CLAIMED", "RESTORED")
        ).order_by("starts_on", "pk")
    )
    if not rests:
        return
    observations = list(
        PersonnelOutputObservation.objects.filter(
            person_id=person.pk,
            current=True,
            evidence__verified=True,
            work_date__range=(rests[0].starts_on, schedule_today()),
        ).order_by("work_date", "pk")
    )
    for index, leave in enumerate(rests):
        next_start = rests[index + 1].starts_on if index + 1 < len(rests) else None
        _correct(person, leave, next_start, observations)
