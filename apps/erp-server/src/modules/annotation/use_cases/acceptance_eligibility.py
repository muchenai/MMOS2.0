"""New acceptance candidates; historical query access remains unchanged."""

from django.core.exceptions import PermissionDenied
from django.db.models import Q

from modules.iam.services import (
    active_person_id,
    business_permissions_enabled,
    project_has_permission,
)

from .access import search_projects, visible_projects
from .project_read_authorization import ProjectReadAuthorization

CREATION_STATES = {1: {"OPERATING"}, 2: {"OPERATING", "PAUSED"}}
REV7_CREATION_STATES = {"OPERATING", "PAUSED", "STAGE_DELIVERED", "FINAL_DELIVERED"}


def creation_status_allowed(project):
    if project.flow_revision >= 7:
        return not project.is_legacy and project.status in REV7_CREATION_STATES
    return not project.is_legacy and project.status in CREATION_STATES.get(
        project.commercial_workflow_version, set()
    )


def can_create_acceptance(actor, project, *, authorization=None):
    person_id = authorization.person_id if authorization else active_person_id(actor)
    if project.flow_revision >= 7 and person_id != project.pm_id:
        return False
    if authorization.granular if authorization else business_permissions_enabled():
        from .settlement_access import operation_allowed

        return creation_status_allowed(project) and operation_allowed(
            actor, project, "annotation.create_acceptance", authorization=authorization
        )
    permitted = authorization.has_permission if authorization else project_has_permission
    return creation_status_allowed(project) and permitted(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    )


def acceptance_project_options(actor, *, search="", offset=0, limit=20):
    authorization = ProjectReadAuthorization(actor)
    rows = visible_projects(actor, authorization=authorization)
    if authorization.granular:
        from .settlement_access import operation_rows

        rows = operation_rows(
            actor, rows, "annotation.create_acceptance", "pm_id", authorization=authorization
        )
        scope = "all"
    else:
        scope = authorization.scopes.get("annotation.change_project", "none")
    person_id = authorization.person_id
    if scope == "none":
        raise PermissionDenied
    if scope == "all_except_self":
        rows = rows.exclude(pm_id=person_id) if person_id else rows
    elif scope != "all":
        rows = rows.filter(pm_id=person_id) if person_id else rows.none()
    allowed = Q(pk__in=[])
    for version, states in CREATION_STATES.items():
        allowed |= Q(flow_revision__lt=7, commercial_workflow_version=version, status__in=states)
    allowed |= Q(flow_revision__gte=7, status__in=REV7_CREATION_STATES, pm_id=person_id)
    rows = search_projects(rows.filter(allowed), search).order_by("project_id")
    return {
        "count": rows.count(),
        "items": [
            {"id": row.pk, "label": f"{row.project_code} · {row.project_name}"}
            for row in rows[offset : offset + limit]
        ],
    }
