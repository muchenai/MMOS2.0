"""Initial schedules are confirmed from explicit dates and source evidence."""

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.db.models.functions import TruncDate

from modules.annotation.models import (
    PersonnelArrangement,
    PersonnelScheduleEvidence,
    Project,
    ProjectMember,
    SchedulingProjectManagerPeriod,
)
from modules.hr.models import Person
from modules.iam.services import (
    active_person_id,
    business_permission_scope,
    require_business_permission,
)

from .personnel_scheduling import SchedulingConflict, SchedulingVerificationRequired
from .personnel_scheduling_access import active_schedule_actor, personnel_schedule_project
from .personnel_scheduling_state import (
    BUSINESS_ZONE,
    EMPLOYMENT_TYPE_EVIDENCE_SOURCE,
    OUTPUT_EVIDENCE_SOURCE,
    PERSON_MANAGER_EVIDENCE_SOURCE,
    REST_EVIDENCE_SOURCE,
    TRANSFER_EVIDENCE_SOURCE,
    actual_intern_rests,
    effective_management_periods,
    employment_type_evidence,
    lock_schedule_projects,
    record_schedule_event,
    schedule_date,
    schedule_today,
    scheduling_classification,
    scheduling_operation,
)


def _interval(row, *, prefix=""):
    starts_on = schedule_date(row.get(f"{prefix}starts_on"))
    value = row.get(f"{prefix}ends_on")
    ends_on = schedule_date(value) if value is not None else None
    if ends_on is not None and ends_on < starts_on:
        raise ValueError("invalid date interval")
    return starts_on, ends_on


def _overlap(query, starts_on, ends_on):
    query = query.filter(Q(ends_on__isnull=True) | Q(ends_on__gte=starts_on))
    return query.filter(starts_on__lte=ends_on) if ends_on is not None else query


def _roster_evidence(row):
    data = row.get("evidence")
    if not isinstance(data, dict):
        raise SchedulingVerificationRequired("ROSTER_EVIDENCE_REQUIRED")
    values = {}
    for key, limit in (("source_system", 64), ("source_key", 255), ("source_version", 128)):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise SchedulingVerificationRequired("ROSTER_EVIDENCE_REQUIRED")
        values[key] = value
    # 系统内部生成的证据来源不能由名单确认的调用方伪造。
    if values["source_system"] in {
        TRANSFER_EVIDENCE_SOURCE,
        OUTPUT_EVIDENCE_SOURCE,
        PERSON_MANAGER_EVIDENCE_SOURCE,
        REST_EVIDENCE_SOURCE,
        EMPLOYMENT_TYPE_EVIDENCE_SOURCE,
        "project_pm_change",
        "personnel_output_review",
    }:
        raise SchedulingConflict("ROSTER_EVIDENCE_CONFLICT")
    snapshot = data.get("snapshot")
    if not isinstance(snapshot, dict) or not snapshot:
        raise SchedulingVerificationRequired("ROSTER_EVIDENCE_REQUIRED")
    evidence, _ = PersonnelScheduleEvidence.objects.get_or_create(
        **values, defaults={"snapshot": snapshot, "verified": True}
    )
    if not evidence.verified or evidence.snapshot != snapshot:
        raise SchedulingConflict("ROSTER_EVIDENCE_CONFLICT")
    return evidence


def _roster_scope(actor, row):
    actor = active_schedule_actor(actor)
    person_id = active_person_id(actor)
    if person_id is None:
        raise PermissionDenied
    target_pm_id = row.get("represented_pm_id")
    projects = row.get("projects", [])
    if not isinstance(projects, list) or any(not isinstance(project, dict) for project in projects):
        raise ValueError("invalid projects")
    permission = "annotation.confirm_personnel_schedule"
    if (
        business_permission_scope(actor, permission) == "all"
        and business_permission_scope(actor, "annotation.view_project") == "all"
    ):
        return True
    require_business_permission(actor, permission, owner_person_id=person_id)
    if person_id != target_pm_id or any(
        project.get("manager_id") != person_id for project in projects
    ):
        raise PermissionDenied
    if not projects:
        raise SchedulingVerificationRequired("ROSTER_SCOPE_UNVERIFIED")
    for project in projects:
        personnel_schedule_project(actor, project.get("project_id"), target_pm_id, "confirm")
    return False


def _project_pm_covers(project_id, manager_id, starts_on, through, today):
    periods = SchedulingProjectManagerPeriod.objects.filter(
        project_id=project_id, superseded_at__isnull=True
    )
    matches = list(_overlap(periods, starts_on, through).select_related("evidence")[:2])
    if not matches:
        # Current project ownership was checked by _roster_scope.
        return starts_on == through == today
    return (
        len(matches) == 1
        and matches[0].manager_id == manager_id
        and matches[0].evidence.verified
        and matches[0].starts_on <= starts_on
        and (matches[0].ends_on is None or matches[0].ends_on >= through)
    )


def _membership_covers(person_id, project_id, starts_on, ends_on, today):
    through = ends_on if ends_on is not None else today
    if starts_on > through or through > today:
        return False
    members = ProjectMember.objects.filter(
        person_id=person_id, project_id=project_id, member_type=ProjectMember.MemberType.INTERNAL
    ).alias(
        joined_on=TruncDate("joined_at", tzinfo=BUSINESS_ZONE),
        exited_on=TruncDate("exited_at", tzinfo=BUSINESS_ZONE),
    )
    active = Q(status="ACTIVE", exited_at__isnull=True)
    covered = active if ends_on is None else active | Q(exited_on__gt=through)
    return members.filter(covered, joined_on__lte=starts_on).exists()


def _require_roster_scope(person_id, row):
    today = schedule_today()
    manager_id = row["represented_pm_id"]
    starts_on, ends_on = _interval(row)
    management_covered = False
    for data in row["projects"]:
        project_id = data["project_id"]
        work_start, work_end = _interval(data)
        if not _membership_covers(person_id, project_id, work_start, work_end, today) or not (
            _project_pm_covers(project_id, manager_id, work_start, work_end or today, today)
        ):
            raise SchedulingVerificationRequired("ROSTER_SCOPE_UNVERIFIED")
        if data.get("manager_starts_on") is not None:
            pm_start, pm_end = _interval(data, prefix="manager_")
            if not _project_pm_covers(project_id, manager_id, pm_start, pm_end or today, today):
                raise SchedulingVerificationRequired("ROSTER_SCOPE_UNVERIFIED")
        if _membership_covers(person_id, project_id, starts_on, ends_on, today) and (
            _project_pm_covers(project_id, manager_id, starts_on, ends_on or today, today)
        ):
            management_covered = True
    if not management_covered:
        raise SchedulingVerificationRequired("ROSTER_SCOPE_UNVERIFIED")


def _authorize_roster_row(actor, row):
    if not _roster_scope(actor, row):
        _require_roster_scope(row["person_id"], row)


def _authorize_roster(item, row):
    projects = row.get("projects", [])
    lock_schedule_projects(*(project.get("project_id") for project in projects))
    _authorize_roster_row(item.request.actor, row)


def _save_project_period(item, data, evidence, *, project, manager_id):
    if data.get("manager_starts_on") is None:
        if data.get("manager_ends_on") is not None:
            raise ValueError("missing project PM start date")
        return None
    starts_on, ends_on = _interval(data, prefix="manager_")
    scopes = SchedulingProjectManagerPeriod.objects.filter(
        project=project, superseded_at__isnull=True
    )
    overlaps = list(_overlap(scopes, starts_on, ends_on)[:2])
    if overlaps:
        existing = overlaps[0]
        if (
            len(overlaps) != 1
            or (existing.manager_id, existing.starts_on, existing.ends_on)
            != (manager_id, starts_on, ends_on)
            or not existing.evidence.verified
        ):
            raise SchedulingConflict("PROJECT_PM_PERIOD_OVERLAP", current_version=existing.version)
        return existing
    from .personnel_reconciliation import queue_project_recheck

    period = scopes.create(
        project=project,
        manager_id=manager_id,
        starts_on=starts_on,
        ends_on=ends_on,
        evidence=evidence,
        confirmed_by=item.request.actor,
        version=1,
    )
    queue_project_recheck(project.pk, starts_on, ends_on)
    return period


def _save_project_work(item, data, evidence):
    project = Project.objects.get(pk=data.get("project_id"))
    manager_id = Person.objects.get(pk=data.get("manager_id")).pk
    starts_on, ends_on = _interval(data)
    work = PersonnelArrangement.objects.filter(
        person_id=item.person_id,
        kind="WORK",
        project=project,
        status__in=["ACTIVE", "ENDED"],
    )
    if _overlap(work, starts_on, ends_on).exists():
        raise SchedulingConflict("PROJECT_WORK_OVERLAP")
    pm_period = _save_project_period(item, data, evidence, project=project, manager_id=manager_id)
    arrangement = work.create(
        person_id=item.person_id,
        actor=item.request.actor,
        project=project,
        manager_id=manager_id,
        kind="WORK",
        status="ACTIVE" if ends_on is None else "ENDED",
        starts_on=starts_on,
        ends_on=ends_on,
        version=1,
        source={"evidence_id": evidence.pk, "roster_item_id": item.pk},
    )
    return arrangement, pm_period


def confirm_personnel_roster(actor, *, request_key, rows):
    def apply(item, row):
        if item.person.person_type != "INTERNAL" or not item.person.employee_no:
            raise SchedulingVerificationRequired("PERSON_IDENTITY_UNVERIFIED")
        manager_id = Person.objects.get(pk=row.get("represented_pm_id")).pk
        # 人员类型由人员主库员工类型得出，调用方不再传入；未对应的类型记为待核实。
        classification = scheduling_classification(item.person)
        starts_on, ends_on = _interval(row)
        resting = actual_intern_rests(item.person_id).filter(
            Q(restored_on__isnull=True) | Q(restored_on__gt=starts_on)
        )
        if (resting if ends_on is None else resting.filter(starts_on__lte=ends_on)).exists():
            raise SchedulingConflict("REST_OCCUPIED")
        periods = effective_management_periods(item.person_id)
        overlap = _overlap(periods, starts_on, ends_on).first()
        if overlap is not None:
            raise SchedulingConflict("MANAGEMENT_PERIOD_OVERLAP", current_version=overlap.version)
        evidence = _roster_evidence(row)
        classification_evidence = (
            None if classification == "UNKNOWN" else employment_type_evidence(item.person)
        )
        period = periods.create(
            person_id=item.person_id,
            manager_id=manager_id,
            starts_on=starts_on,
            ends_on=ends_on,
            classification=classification,
            evidence=evidence,
            confirmed_by=actor,
            version=1,
        )
        work_ids, project_manager_ids = [], []
        for project in row.get("projects", []):
            work, project_pm = _save_project_work(item, project, evidence)
            work_ids.append(work.pk)
            if project_pm is not None:
                project_manager_ids.append(project_pm.pk)
        result = {
            "person_id": item.person_id,
            "manager_id": manager_id,
            "classification": classification,
            "classification_evidence_id": (
                classification_evidence.pk if classification_evidence else None
            ),
            "management_period_id": period.pk,
            "work_arrangement_ids": work_ids,
            "project_manager_period_ids": project_manager_ids,
            "evidence_id": evidence.pk,
            "version": period.version,
            "starts_on": starts_on.isoformat(),
            "ends_on": ends_on.isoformat() if ends_on else None,
        }
        item.version = period.version
        item.represented_pm_id = manager_id
        record_schedule_event(
            item, actor=actor, represented_pm_id=manager_id, action="roster_confirmed", after=result
        )
        return result

    return scheduling_operation(
        actor,
        request_key,
        "roster_confirm",
        rows,
        _authorize_roster,
        apply,
        authorize_row=lambda row: _authorize_roster_row(actor, row),
    )
