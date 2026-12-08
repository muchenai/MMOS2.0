"""Full-time availability leaves the actual project and PM relationships in place."""

from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef

from modules.annotation.models import PersonnelArrangement
from modules.iam.services import business_permission_scope

from .personnel_scheduling import SchedulingConflict, SchedulingVerificationRequired
from .personnel_scheduling_access import active_schedule_actor, personnel_schedule_project
from .personnel_scheduling_state import (
    arrangement_conflict,
    arrangement_for,
    arrangement_snapshot,
    authorize_project_row,
    check_version,
    covering_secondments,
    effective_secondments,
    has_work_project,
    live_management_for,
    lock_schedule_projects,
    record_arrangement_change,
    require_arrangement_scope,
    require_scheduling_person,
    schedule_date,
    schedule_today,
    scheduling_operation,
    unreturned_secondments,
)


def published_releases(person_id=None):
    releases = PersonnelArrangement.objects.filter(kind="RELEASE", status="PUBLISHED")
    return releases if person_id is None else releases.filter(person_id=person_id)


def validate_release_context(release, day):
    period = require_scheduling_person(release.person, "FULL_TIME", day=day)
    if (
        period.manager_id != release.manager_id
        or release.project.pm_id != release.manager_id
        or not has_work_project(release.person_id, release.project_id, day)
    ):
        raise SchedulingConflict("RELEASE_SOURCE_CHANGED", current_version=release.version)


def _require_publish_scope(actor, row):
    authorize_project_row(actor, row, "release")
    if not has_work_project(row["person_id"], row["project_id"], schedule_today()):
        raise PermissionDenied


def _authorize_release(item, row, *, existing):
    project_id = row.get("project_id")
    if existing:
        release = arrangement_for(item, row, "RELEASE")
        if release.project_id != project_id:
            raise PermissionDenied
    lock_schedule_projects(project_id)
    if existing:
        authorize_project_row(item.request.actor, row, "release")
    else:
        _require_publish_scope(item.request.actor, row)
    if existing or item.status == "SUCCEEDED":
        period = live_management_for(item.person, schedule_today())
        if period.manager_id != row.get("represented_pm_id"):
            raise PermissionDenied


def publish_personnel_releases(actor, *, request_key, rows):
    def apply(item, row):
        day = schedule_today()
        starts_on = schedule_date(row.get("starts_on"))
        if starts_on < day:
            raise SchedulingConflict("PAST_DATE")
        period = require_scheduling_person(item.person, "FULL_TIME", day=day)
        if period.manager_id != row.get("represented_pm_id"):
            raise PermissionDenied
        existing = published_releases(item.person_id).select_related("project").first()
        if existing:
            raise SchedulingConflict(
                "ALREADY_RELEASED",
                current_version=existing.version,
                conflict=arrangement_conflict(existing),
            )
        release = PersonnelArrangement.objects.create(
            person_id=item.person_id,
            project_id=row["project_id"],
            manager_id=period.manager_id,
            actor=actor,
            kind="RELEASE",
            status="PUBLISHED",
            starts_on=starts_on,
            version=1,
            source={"management_period_id": period.pk, "evidence_id": period.evidence_id},
        )
        item.version = release.version
        item.represented_pm_id = period.manager_id
        return record_arrangement_change(item, release, "release_published")

    return scheduling_operation(
        actor,
        request_key,
        "release_publish",
        rows,
        lambda item, row: _authorize_release(item, row, existing=False),
        apply,
        authorize_row=lambda row: _require_publish_scope(actor, row),
    )


def _update_releases(actor, request_key, rows, *, withdraw):
    def authorize_row(row):
        authorize_project_row(actor, row, "release")
        require_arrangement_scope(row, "RELEASE", project_id=row["project_id"])

    def apply(item, row):
        release = arrangement_for(item, row, "RELEASE")
        check_version(release, row.get("version"))
        if release.status != "PUBLISHED":
            raise SchedulingConflict("INVALID_STATE", current_version=release.version)
        before = arrangement_snapshot(release)
        if withdraw:
            release.status = "WITHDRAWN"
        else:
            day = schedule_today()
            validate_release_context(release, day)
            starts_on = schedule_date(row.get("starts_on"))
            if starts_on < day:
                raise SchedulingConflict("PAST_DATE", current_version=release.version)
            release.starts_on = starts_on
        release.version += 1
        release.save(update_fields=["status", "starts_on", "version"])
        item.version = release.version
        item.represented_pm_id = row["represented_pm_id"]
        return record_arrangement_change(
            item,
            release,
            "release_withdrawn" if withdraw else "release_changed",
            represented_pm_id=item.represented_pm_id,
            before=before,
        )

    return scheduling_operation(
        actor,
        request_key,
        "release_withdraw" if withdraw else "release_change",
        rows,
        lambda item, row: _authorize_release(item, row, existing=True),
        apply,
        authorize_row=authorize_row,
    )


def change_personnel_releases(actor, *, request_key, rows):
    return _update_releases(actor, request_key, rows, withdraw=False)


def withdraw_personnel_releases(actor, *, request_key, rows):
    return _update_releases(actor, request_key, rows, withdraw=True)


def available_personnel_releases(actor, *, project_id=None, represented_pm_id=None):
    if project_id is None:
        fresh = active_schedule_actor(actor)
        if business_permission_scope(fresh, "annotation.read_personnel_schedule") != "all":
            raise PermissionDenied
    else:
        personnel_schedule_project(actor, project_id, represented_pm_id, "read")
    today = schedule_today()
    transfers = PersonnelArrangement.objects.filter(
        person_id=OuterRef("person_id"),
        kind="TRANSFER",
        status="CONFIRMED",
    )
    releases = published_releases().filter(~Exists(transfers)).select_related("person", "project")
    available = []
    for release in releases.order_by("starts_on", "pk"):
        try:
            validate_release_context(release, today)
        except (SchedulingVerificationRequired, SchedulingConflict):
            continue
        # 借调确认后、归还或取消前，此人不出现在全职池中。
        if unreturned_secondments(release.person_id).exists():
            continue
        if covering_secondments(
            effective_secondments(release.person_id), max(today, release.starts_on)
        ).exists():
            continue
        available.append(arrangement_snapshot(release))
    return available
