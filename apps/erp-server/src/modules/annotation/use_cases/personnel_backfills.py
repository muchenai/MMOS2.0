"""Historical arrangements are approved against the two PMs at their business dates."""

from datetime import date

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.utils import timezone

from modules.hr import services as hr_services

from ..models import PersonnelArrangement, PersonnelOutputObservation, ProjectMember
from .personnel_loans import (
    _authorize_historical_project,
    _historical_evidence,
    _historical_origin,
    _loan_conflicts,
    _loan_dates,
    _pending_decision,
    decide_historical_personnel_loans,
    request_historical_personnel_loans,
)
from .personnel_notices import system_event
from .personnel_reconciliation import output_coverage, pending_output_requests
from .personnel_scheduling import SchedulingConflict, SchedulingVerificationRequired
from .personnel_scheduling_state import (
    arrangement_for,
    arrangement_snapshot,
    covering_day,
    day_start,
    effective_management_periods,
    lock_schedule_projects,
    require_arrangement_scope,
    require_work_project,
    schedule_date,
    schedule_today,
    scheduling_operation,
)
from .personnel_transfers import _apply_management_period, _save_transfer, _transfer_evidence


def require_uncovered(row):
    ids = row.get("evidence_ids", [])
    obs = list(
        PersonnelOutputObservation.objects.filter(
            current=True,
            evidence_id__in=ids,
            person_id=row["person_id"],
            project_id=row["project_id"],
        )
    )
    if not ids or len(obs) != len(ids):
        raise SchedulingVerificationRequired("OUTPUT_EXCEPTION_CHANGED")
    for item in obs:
        reason, owner, pm = output_coverage(item)
        if reason != "UNCOVERED" or pm != row["represented_pm_id"]:
            raise SchedulingVerificationRequired("OUTPUT_EXCEPTION_CHANGED")
        if any(pending_output_requests(item, owner, pm)):
            raise SchedulingConflict("PENDING_REQUEST_EXISTS")


def request_personnel_backfills(actor, *, kind, request_key, rows):
    if kind == "SECONDMENT":
        return request_historical_personnel_loans(
            actor, request_key=request_key, rows=rows, require_exception=True
        )
    if kind != "TRANSFER":
        raise ValueError("invalid backfill kind")

    def transfer_dates(row):
        if row.get("verified_through") is None:
            # Older callers supplied the verification interval as ends_on.
            return _loan_dates(row)
        start = schedule_date(row.get("starts_on"))
        through = schedule_date(row["verified_through"])
        if row.get("ends_on") is not None or through < start:
            raise SchedulingConflict("INVALID_HISTORICAL_INTERVAL")
        return start, through

    def scope(row):
        _authorize_historical_project(
            actor, row["project_id"], row["represented_pm_id"], "recheck", transfer_dates(row)
        )

    def authorize(item, row):
        lock_schedule_projects(row["project_id"], row["original_project_id"])
        scope(row)

    def apply(item, row):
        dates = transfer_dates(row)
        if dates[1] > schedule_today() or row["project_id"] == row["original_project_id"]:
            raise SchedulingConflict("INVALID_HISTORICAL_INTERVAL")
        require_uncovered(row)
        original, management, work = _historical_origin(
            item.person_id, row["original_project_id"], dates
        )
        snapshots = _historical_evidence(row, dates)
        if row.get("verified_through") is not None and dates[1] != max(
            schedule_date(proof["snapshot"]["work_date"]) for proof in snapshots
        ):
            raise SchedulingConflict("INVALID_HISTORICAL_INTERVAL")
        transfer = PersonnelArrangement.objects.create(
            person=item.person,
            project_id=row["project_id"],
            manager_id=row["represented_pm_id"],
            actor=actor,
            kind="TRANSFER",
            status="PENDING",
            starts_on=dates[0],
            version=1,
            source={
                "historical_evidence": snapshots,
                "verified_through": dates[1].isoformat(),
                "original_project_id": row["original_project_id"],
                "original_pm_id": original.manager_id,
                "management_evidence_id": management.evidence_id,
                "work_evidence_ids": work,
                "request_item_id": item.pk,
            },
        )
        return _save_transfer(item, transfer, "transfer_requested")

    return scheduling_operation(
        actor,
        request_key,
        "historical_transfer_request",
        rows,
        authorize,
        apply,
        authorize_row=scope,
    )


def _apply_historical_relationships(transfer, person, proof, end):
    """Change the relations that were present on the effective date only."""
    day = transfer.starts_on
    midnight = day_start(day)
    members = ProjectMember.objects.filter(
        person=person, member_type="INTERNAL", joined_at__lte=midnight
    ).filter(Q(exited_at__isnull=True) | Q(exited_at__gt=midnight))
    for member in members.exclude(project_id=transfer.project_id):
        member.exited_at = midnight
        member.status = "EXITED"
        member.save(update_fields=["status", "exited_at"])
    if not members.filter(project_id=transfer.project_id).exists():
        future = (
            ProjectMember.objects.filter(
                person=person, project_id=transfer.project_id, joined_at__gt=midnight
            )
            .order_by("joined_at")
            .first()
        )
        exits = day_start(end + date.resolution) if end else None
        if future and (not exits or future.joined_at < exits):
            exits = future.joined_at
        ProjectMember.objects.create(
            person=person,
            project_id=transfer.project_id,
            member_type="INTERNAL",
            joined_at=midnight,
            exited_at=exits,
            status="EXITED" if exits else "ACTIVE",
            name_snapshot=person.name,
            employee_no_snapshot=person.employee_no,
        )
    works = PersonnelArrangement.objects.filter(
        person=person, kind="WORK", status__in=["ACTIVE", "ENDED"]
    )
    for work in covering_day(works, day).exclude(project_id=transfer.project_id):
        work.status = "ENDED" if work.starts_on < day else "SUPERSEDED"
        work.ends_on = max(work.starts_on, day - date.resolution)
        work.version += 1
        work.source = {**work.source, "ended_by_transfer_id": transfer.pk}
        work.save()
    # Independent target WORK evidence stays intact. Fill gaps in its verified intervals only.
    later = (
        works.filter(project_id=transfer.project_id, manager_id=transfer.manager_id)
        .filter(Q(ends_on__gte=day) | Q(ends_on__isnull=True))
        .order_by("starts_on")
    )
    cursor = day
    intervals = []
    for work in later:
        if end and work.starts_on > end:
            break
        if work.starts_on > cursor:
            intervals.append((cursor, work.starts_on - date.resolution))
        if work.ends_on is None:
            cursor = None
            break
        cursor = max(cursor, work.ends_on + date.resolution)
    if cursor and (not end or cursor <= end):
        intervals.append((cursor, end))
    for start, last in intervals:
        PersonnelArrangement.objects.create(
            person=person,
            project_id=transfer.project_id,
            manager_id=transfer.manager_id,
            kind="WORK",
            starts_on=start,
            ends_on=last,
            status="ENDED" if last else "ACTIVE",
            version=1,
            actor=transfer.actor,
            source={"transfer_id": transfer.pk, "evidence_id": proof.pk},
        )


def decide_personnel_backfills(actor, *, kind, request_key, rows):
    if kind == "SECONDMENT":
        return decide_historical_personnel_loans(actor, request_key=request_key, rows=rows)
    if kind != "TRANSFER":
        raise ValueError("invalid backfill kind")

    def scope(row):
        transfer = require_arrangement_scope(
            row,
            "TRANSFER",
            source__original_project_id=row["project_id"],
            source__historical_evidence__isnull=False,
        )
        dates = (transfer.starts_on, date.fromisoformat(transfer.source["verified_through"]))
        _authorize_historical_project(
            actor, row["project_id"], row["represented_pm_id"], "confirm", dates
        )

    def authorize(item, row):
        transfer = arrangement_for(item, row, "TRANSFER")
        lock_schedule_projects(transfer.project_id, row["project_id"])
        scope(row)

    def apply(item, row):
        transfer = arrangement_for(item, row, "TRANSFER")
        before = arrangement_snapshot(transfer)
        approved, reason = _pending_decision(transfer, row)
        dates = (transfer.starts_on, date.fromisoformat(transfer.source["verified_through"]))
        original, period, work = _historical_origin(item.person_id, row["project_id"], dates)
        if original.manager_id != row["represented_pm_id"]:
            raise PermissionDenied
        now = timezone.now().isoformat()
        transfer.source = {
            **transfer.source,
            "decided_at": now,
            "decision_actor_id": actor.pk,
            "decision_reason": reason,
        }
        if approved:
            target = _authorize_historical_project(
                transfer.actor, transfer.project_id, transfer.manager_id, "recheck", dates
            )
            old = transfer.source["historical_evidence"]
            try:
                current = _historical_evidence(
                    {
                        "person_id": item.person_id,
                        "project_id": transfer.project_id,
                        "evidence_ids": [s["id"] for s in old],
                    },
                    dates,
                )
            except PermissionDenied:
                current = None
            if current != old:
                raise SchedulingVerificationRequired(
                    "OUTPUT_EXCEPTION_CHANGED", current_version=transfer.version
                )
            following = (
                effective_management_periods(item.person_id)
                .filter(starts_on__gt=dates[0])
                .order_by("starts_on")
                .first()
            )
            bounds = [
                v
                for v in (
                    period.ends_on,
                    following.starts_on - date.resolution if following else None,
                )
                if v
            ]
            if item.person.employment_status != "EMPLOYED" or item.person.status != "ACTIVE":
                bounds.append(dates[1])
            end = min(bounds) if bounds else None
            _loan_conflicts(item.person_id, dates[0], end or date.max, booking=False)
            transfer.source.update(
                confirmed_at=now,
                historical_confirmation={
                    "actor_id": actor.pk,
                    "represented_pm_id": original.manager_id,
                    "confirmed_at": now,
                    "starts_on": dates[0].isoformat(),
                    "management_period_id": period.pk,
                    "management_evidence_id": period.evidence_id,
                    "project_manager_period_ids": [original.pk, target.pk],
                    "work_evidence_ids": work,
                },
            )
            proof = _transfer_evidence(transfer, period, actor)
            replacement = _apply_management_period(transfer, period, actor, proof)
            replacement.ends_on = end
            replacement.save(update_fields=["ends_on"])
            transfer.source["evidence_id"] = proof.pk
            work_end = end
            try:
                require_work_project(transfer.project, schedule_today())
            except (SchedulingConflict, SchedulingVerificationRequired):
                # Past attendance establishes work through the approved dates only.
                work_end = min(dates[1], end) if end else dates[1]
            _apply_historical_relationships(transfer, item.person, proof, work_end)
            transfer.ends_on = end
            transfer.status = "ENDED" if end and end < schedule_today() else "ACTIVE"
            has_later_period = following is not None or end is not None
            try:
                manager_sync = hr_services.sync_person_manager_for_historical_transfer(
                    actor,
                    item.person_id,
                    manager_id=transfer.manager_id,
                    effective_date=dates[0],
                    transfer_id=transfer.pk,
                    has_later_management_period=has_later_period,
                )
            except hr_services.PersonManagerSyncError as exc:
                raise SchedulingConflict(exc.code, current_version=transfer.version) from exc
        else:
            transfer.status = "REJECTED"
            manager_sync = None
        transfer.version += 1
        transfer.save()
        sync_details = (
            {
                "person_manager_changed": manager_sync["changed"],
                "person_manager_before_id": manager_sync["before_manager_id"],
                "person_manager_after_id": manager_sync["after_manager_id"],
                "person_manager_skipped_reason": manager_sync.get("skipped_reason", ""),
            }
            if manager_sync is not None
            else {}
        )
        result = _save_transfer(
            item,
            transfer,
            "transfer_confirmed" if approved else "transfer_rejected",
            represented_pm_id=original.manager_id,
            before=before,
            confirmed_at=now if approved else None,
            **sync_details,
        )
        if (
            approved
            and manager_sync is not None
            and manager_sync.get("skipped_reason") == "SUPERSEDED_BY_LATER_CHANGE"
            and transfer.manager_id != original.manager_id
        ):
            system_event(
                f"historical_transfer_hr_review:{transfer.pk}:{transfer.version}",
                "historical_transfer_hr_review",
                {
                    **arrangement_snapshot(transfer),
                    "original_pm_id": original.manager_id,
                    "original_project_id": row["project_id"],
                    "skipped_reason": "SUPERSEDED_BY_LATER_CHANGE",
                },
                original.manager_id,
            )
        return result

    return scheduling_operation(
        actor,
        request_key,
        "historical_transfer_decide",
        rows,
        authorize,
        apply,
        authorize_row=scope,
    )
