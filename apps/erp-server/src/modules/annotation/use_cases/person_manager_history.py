"""Read-only management history for a person already scoped by HR detail."""

from collections import defaultdict
from datetime import date

from modules.hr.models import Person
from modules.iam.services import business_authorization_summary

from ..models import PersonnelArrangement
from ..project_status import TERMINAL_PROJECT_STATUSES
from .personnel_scheduling_access import readable_schedule_projects
from .personnel_scheduling_state import (
    REST_EVIDENCE_SOURCE,
    TRANSFER_EVIDENCE_SOURCE,
    active_memberships_on,
    effective_management_periods,
    schedule_today,
)


def _receipt_projects(periods):
    """Use the actual confirmation side when a pending request was rerouted."""
    projects = defaultdict(set)
    origins = {}
    for period in periods:
        proof = period.evidence
        if proof.source_system not in {TRANSFER_EVIDENCE_SOURCE, REST_EVIDENCE_SOURCE}:
            continue
        snapshot = proof.snapshot
        projects[period.pk].add(snapshot["project_id"])
        if proof.source_system == TRANSFER_EVIDENCE_SOURCE:
            previous = snapshot["prior_management_period_id"]
            project = snapshot.get("handling_project_id", snapshot["original_project_id"])
            if previous is None:
                # A transfer without a baseline proves the prior manager but not the start date.
                manager = snapshot.get("handling_pm_id", snapshot["original_pm_id"])
                origins[period.pk] = (manager, project)
            elif previous != period.pk:
                # A same-day replacement reuses the period and has no prior covered days.
                projects[previous].add(project)
    return projects, origins


def _overlapping_period_ids(periods):
    conflicts = set()
    latest = None
    for period in reversed(periods):
        if latest and period.starts_on <= (latest.ends_on or date.max):
            conflicts.update((latest.pk, period.pk))
        if not latest or (period.ends_on or date.max) > (latest.ends_on or date.max):
            latest = period
    return conflicts


def person_project_manager_history(actor, person):
    authorization = business_authorization_summary(actor)
    scope = authorization["scopes"].get("annotation.read_personnel_schedule", "none")
    if scope == "none":
        return None
    projects = readable_schedule_projects(scope, authorization["person_id"])
    today = schedule_today()
    current = (
        person.manager
        if person.status == "ACTIVE" and person.employment_status != Person.EmploymentStatus.LEFT
        else None
    )
    periods = list(
        effective_management_periods(person.pk)
        .filter(starts_on__lte=today, evidence__verified=True)
        .select_related("manager", "evidence")
        .only(
            "manager__name", "evidence__source_system", "evidence__snapshot", "starts_on", "ends_on"
        )
        .order_by("-starts_on", "-pk")
    )
    # WORK is formal staffing. A secondment never establishes management ownership.
    work = list(
        PersonnelArrangement.objects.filter(
            person=person,
            kind="WORK",
            status__in=["ACTIVE", "ENDED"],
            starts_on__lte=today,
        ).only("manager_id", "project_id", "starts_on", "ends_on")
    )
    receipts, origins = _receipt_projects(periods)
    conflicts = _overlapping_period_ids(periods)
    current_ids = set()
    if current:
        current_ids = set(
            active_memberships_on(person.pk, today)
            .filter(project__pm_id=current.pk)
            .values_list("project_id", flat=True)
        )
        current_ids.update(
            item.project_id
            for item in work
            if item.manager_id == current.pk and (item.ends_on is None or item.ends_on >= today)
        )
    project_ids = current_ids.union(*receipts.values())
    project_ids.update(item.project_id for item in work)
    project_ids.update(project for _, project in origins.values())
    visible = projects.filter(pk__in=project_ids).only("project_name", "status").in_bulk()
    former = Person.objects.only("name").in_bulk(
        {pm for pm, project in origins.values() if project in visible}
    )
    rows = []
    current_start = current_end = None
    for period in periods:
        end = period.ends_on or date.max
        associated = {
            item.project_id
            for item in work
            if item.manager_id == period.manager_id
            and item.starts_on <= end
            and (item.ends_on is None or item.ends_on >= period.starts_on)
        }
        associated.update(receipts[period.pk])
        names = sorted(visible[pk].project_name for pk in associated if pk in visible)
        # Never expose two current managers, even if HR has since changed the direct manager.
        overlap = period.pk in conflicts
        if current and end >= today and period.manager_id == current.pk and not overlap:
            if names or scope == "all":
                current_start, current_end = period.starts_on, period.ends_on
            current_ids.update(receipts[period.pk])
        elif names or scope == "all":
            rows.append(
                dict(
                    key=f"period:{period.pk}",
                    manager_name=period.manager.name,
                    project_names=names,
                    starts_on=period.starts_on,
                    ends_on=period.ends_on,
                    status="UNCONFIRMED" if overlap or end >= today else "HISTORICAL",
                )
            )
        if period.pk in origins and not overlap:
            pm_id, project_id = origins[period.pk]
            if project_id in visible and pm_id in former:
                rows.append(
                    dict(
                        key=f"origin:{period.pk}",
                        manager_name=former[pm_id].name,
                        project_names=[visible[project_id].project_name],
                        starts_on=None,
                        ends_on=period.starts_on - date.resolution,
                        status="HISTORICAL",
                    )
                )

    if current:
        rows.insert(
            0,
            dict(
                key="current",
                manager_name=current.name,
                project_names=sorted(
                    visible[pk].project_name
                    for pk in current_ids
                    if pk in visible
                    and visible[pk].status not in TERMINAL_PROJECT_STATUSES
                    and not visible[pk].has_final
                ),
                starts_on=current_start,
                ends_on=current_end,
                status="CURRENT",
            ),
        )
    return rows
