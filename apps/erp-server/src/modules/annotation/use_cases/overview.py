"""Permission-scoped counts for the project management overview."""

from django.db.models import CharField, Count, F, Value
from ninja.errors import HttpError

from ..models import ProjectInitiationRequest
from ..project_status import CURRENT_PROJECT_STATUS_VALUES, ProjectStatus
from .access import filter_project_list_search, visible_projects
from .applications import visible_applications
from .project_read_authorization import ProjectReadAuthorization

PROJECT_STAGES = {
    "TRIAL": (
        ProjectStatus.TRIAL,
        ProjectStatus.RETROSPECTIVE,
        ProjectStatus.ENDED,
    ),
    "QUOTING": (ProjectStatus.QUOTING, ProjectStatus.WAITING_QUOTE),
    "OPERATING": (
        ProjectStatus.ESTABLISHED,
        ProjectStatus.WAITING_START,
        ProjectStatus.OPERATING,
        ProjectStatus.PAUSED,
        ProjectStatus.STAGE_DELIVERED,
        ProjectStatus.FINAL_DELIVERED,
    ),
    "ACCEPTING": (ProjectStatus.ACCEPTING,),
    "SETTLING": (ProjectStatus.SETTLING,),
    "CLOSED": (ProjectStatus.CLOSED,),
}


def _overview_sources(actor, *, mine=False, search="", status=None):
    if status not in (None, "SUBMITTED") and status not in CURRENT_PROJECT_STATUS_VALUES:
        raise HttpError(422, "项目状态筛选不合法")
    authorization = ProjectReadAuthorization(actor)
    person_id = authorization.person_id
    rows = visible_projects(actor, authorization=authorization, include_members=True)
    if mine:
        rows = rows.filter(pm_id=person_id) if person_id else rows.none()
    rows = filter_project_list_search(rows, search, actor=actor, authorization=authorization)
    pending = (
        visible_applications(
            actor,
            stage="PENDING",
            search=search,
            pm_id=person_id if mine and person_id else None,
            authorization=authorization,
        )
        if not authorization.granular
        or authorization.has_permission(actor, "annotation.view_application")
        else ProjectInitiationRequest.objects.none()
    ).filter(project__isnull=True)
    if mine and not person_id:
        pending = pending.none()
    if status:
        rows = rows.filter(status=status)
        pending = pending.filter(status=status)
    return rows, pending


def project_overview_summary(actor, *, mine=False, search="", status=None):
    rows, pending = _overview_sources(actor, mine=mine, search=search, status=status)
    counts = dict(rows.values("status").annotate(total=Count("pk")).values_list("status", "total"))
    return {
        "projects": sum(counts.values()),
        "applications": pending.count(),
        "trials": sum(counts.get(status, 0) for status in PROJECT_STAGES["TRIAL"]),
        "quotations": sum(counts.get(status, 0) for status in PROJECT_STAGES["QUOTING"]),
        "operating": sum(counts.get(status, 0) for status in PROJECT_STAGES["OPERATING"]),
        "accepting": counts.get(ProjectStatus.ACCEPTING, 0),
    }


def project_overview(actor, *, mine=False, search="", stage=None, status=None, offset=0, limit=50):
    """Paginate the combined identity projection in PostgreSQL, not per source."""
    projects, pending = _overview_sources(actor, mine=mine, search=search, status=status)
    if stage == "applications":
        projects = projects.none()
    elif stage:
        projects = projects.filter(status__in=PROJECT_STAGES[stage])
        pending = pending.none()
    project_keys = (
        projects.order_by()
        .annotate(entry_id=F("project_id"), kind=Value("PROJECT", output_field=CharField()))
        .values("entry_id", "kind", "updated_at")
    )
    application_keys = (
        pending.order_by()
        .annotate(
            entry_id=F("id"),
            kind=Value("APPLICATION", output_field=CharField()),
        )
        .values("entry_id", "kind", "updated_at")
    )
    combined = project_keys.union(application_keys, all=True).order_by(
        "-updated_at", "-entry_id", "kind"
    )
    count = combined.count()
    page = list(combined[offset : offset + limit])
    project_ids = [row["entry_id"] for row in page if row["kind"] == "PROJECT"]
    application_ids = [row["entry_id"] for row in page if row["kind"] == "APPLICATION"]
    project_map = {
        row.pk: row for row in projects.filter(pk__in=project_ids).select_related("customer", "pm")
    }
    application_map = {row.pk: row for row in pending.filter(pk__in=application_ids)}
    items = []
    for key in page:
        entry_id = key["entry_id"]
        if key["kind"] == "PROJECT":
            project = project_map.get(entry_id)
            if project is None:
                continue
            item = {
                "project_type": project.project_type,
                "project_id": project.pk,
                "application_id": None,
                "project_code": project.project_code,
                "project_name": project.project_name,
                "customer_name": project.customer.customer_name,
                "pm_name": project.pm.name,
                "status": project.status,
            }
        else:
            application = application_map.get(entry_id)
            if application is None:
                continue
            snapshot = application.snapshot
            item = {
                "project_type": application.project_type,
                "project_id": None,
                "application_id": application.pk,
                "project_code": None,
                "project_name": str(snapshot.get("project_name") or snapshot.get("name") or "—"),
                "customer_name": str(snapshot.get("customer_name") or "—"),
                "pm_name": str(snapshot.get("pm_name") or "—"),
                "status": application.status,
            }
        items.append({**item, "kind": key["kind"], "row_key": f"{key['kind']}:{entry_id}"})
    return {
        "count": count,
        "items": items,
    }
