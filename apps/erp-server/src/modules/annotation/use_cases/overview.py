"""Permission-scoped counts for the project management overview."""

from django.db.models import Count

from modules.iam.services import active_person_id

from ..project_status import ProjectStatus
from .access import filter_project_list_search, visible_projects
from .applications import applications

PROJECT_STAGES = {
    "TRIAL": (
        ProjectStatus.WAITING_TRIAL,
        ProjectStatus.TRIAL,
        ProjectStatus.TRIAL_SUCCEEDED,
        ProjectStatus.RETROSPECTIVE,
        ProjectStatus.TRIAL_FAILED,
    ),
    "QUOTING": (ProjectStatus.QUOTING,),
    "OPERATING": (ProjectStatus.ESTABLISHED, ProjectStatus.OPERATING),
    "ACCEPTING": (ProjectStatus.ACCEPTING,),
}


def project_overview_summary(actor, *, mine=False, search=""):
    person_id = active_person_id(actor)
    rows = visible_projects(actor)
    if mine:
        rows = rows.filter(pm_id=person_id) if person_id else rows.none()
    rows = filter_project_list_search(rows, search)
    counts = dict(rows.values("status").annotate(total=Count("pk")).values_list("status", "total"))
    pending = (
        applications(
            actor,
            stage="PENDING",
            limit=0,
            search=search,
            pm_id=person_id if mine and person_id else None,
        )["count"]
        if not mine or person_id
        else 0
    )
    return {
        "projects": sum(counts.values()),
        "applications": pending,
        "trials": sum(counts.get(status, 0) for status in PROJECT_STAGES["TRIAL"]),
        "quotations": counts.get(ProjectStatus.QUOTING, 0),
        "operating": sum(counts.get(status, 0) for status in PROJECT_STAGES["OPERATING"]),
        "accepting": counts.get(ProjectStatus.ACCEPTING, 0),
    }
