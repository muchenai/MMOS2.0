"""New acceptance candidates; historical query access remains unchanged."""

from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef, Q

from modules.iam.services import (
    active_person_id,
    business_permissions_enabled,
    project_has_permission,
)

from ..models import AcceptanceBatch, Project
from .access import search_projects, visible_projects
from .project_read_authorization import ProjectReadAuthorization
from .quotation_timing import effective_quotes

PRE_REV7_CREATION_STATES = {"OPERATING", "PAUSED"}
REV7_CREATION_STATES = {"OPERATING", "PAUSED", "STAGE_DELIVERED", "FINAL_DELIVERED"}

MEMBER_ACCEPTANCE_ACTIONS = {
    "create_acceptance",
    "edit_acceptance",
    "submit_acceptance",
    "withdraw_acceptance",
}


def delegated_acceptance_action(actor, project, operation, *, batch=None, authorization=None):
    if operation not in MEMBER_ACCEPTANCE_ACTIONS or (batch and batch.recorded_by_id != actor.pk):
        return False
    if authorization:
        from .project_read_authorization import member_permissions_for_project

        return "acceptance" in member_permissions_for_project(authorization, actor, project.pk)
    from .member_permissions import member_allows

    return member_allows(actor, project, "acceptance")


def allowed_acceptance_quote(actor, project, authorization, *, standing):
    authorization = authorization or ProjectReadAuthorization(actor)
    code = "annotation.view_quotation"
    if authorization.explicitly_denied(code, owner_person_id=project.pm_id):
        return False
    from .project_read_authorization import member_permissions_for_project

    return (
        standing
        or authorization.has_permission(actor, code, owner_person_id=project.pm_id)
        or "quote" in member_permissions_for_project(authorization, actor, project.pk)
    )


def supplementary_projects():
    """Only manual closure permits new work on an ended project's existing delivery."""
    return Project.objects.filter(
        Exists(effective_quotes().filter(project_id=OuterRef("pk"), is_legacy=False)),
        ~Exists(
            AcceptanceBatch.objects.filter(
                project_id=OuterRef("pk"),
                is_final=True,
                status="ACCEPTED",
            )
        ),
        is_legacy=False,
        status="CLOSED",
        flow_revision__gte=7,
        manual_closure__isnull=False,
    )


def creation_status_allowed(project):
    if project.status == "CLOSED":
        if hasattr(project, "_can_supplement_acceptance"):
            return project._can_supplement_acceptance
        return supplementary_projects().filter(pk=project.pk).exists()
    if project.flow_revision >= 7:
        return not project.is_legacy and project.status in REV7_CREATION_STATES
    return not project.is_legacy and project.status in PRE_REV7_CREATION_STATES


def can_create_acceptance(actor, project, *, authorization=None):
    if not creation_status_allowed(project):
        return False
    if delegated_acceptance_action(
        actor, project, "create_acceptance", authorization=authorization
    ):
        return True
    person_id = authorization.person_id if authorization else active_person_id(actor)
    if project.flow_revision >= 7 and person_id != project.pm_id:
        return False
    if authorization.granular if authorization else business_permissions_enabled():
        from .settlement_access import operation_allowed

        return operation_allowed(
            actor, project, "annotation.create_acceptance", authorization=authorization
        )
    permitted = authorization.has_permission if authorization else project_has_permission
    return permitted(actor, "annotation.change_project", owner_person_id=project.pm_id)


def acceptance_project_options(actor, *, search="", offset=0, limit=20):
    authorization = ProjectReadAuthorization(actor)
    visible = visible_projects(actor, authorization=authorization, include_members=True)
    member_ids = [
        key
        for key, actions in authorization.member_permissions(actor).items()
        if "acceptance" in actions
    ]
    try:
        rows = visible_projects(actor, authorization=authorization)
    except PermissionDenied:
        if not member_ids:
            raise
        rows = visible.none()
    if authorization.granular:
        from .settlement_access import operation_rows

        try:
            rows = operation_rows(
                actor, rows, "annotation.create_acceptance", "pm_id", authorization=authorization
            )
        except PermissionDenied:
            if not member_ids:
                raise
            rows = visible.none()
        scope = "all"
    else:
        scope = authorization.scopes.get("annotation.change_project", "none")
    person_id = authorization.person_id
    if scope == "none":
        if not member_ids:
            raise PermissionDenied
        rows = visible.none()
    if scope == "all_except_self":
        rows = rows.exclude(pm_id=person_id) if person_id else rows
    elif scope != "all":
        rows = rows.filter(pm_id=person_id) if person_id else rows.none()
    allowed = Q(flow_revision__lt=7, status__in=PRE_REV7_CREATION_STATES) | Q(
        flow_revision__gte=7, status__in=REV7_CREATION_STATES
    )
    allowed |= Q(pk__in=supplementary_projects())
    rows = rows.filter(Q(flow_revision__lt=7) | Q(pm_id=person_id)) | visible.filter(
        pk__in=member_ids
    )
    rows = search_projects(rows.filter(allowed), search).order_by("project_id")
    return {
        "count": rows.count(),
        "items": [
            {"id": row.pk, "label": f"{row.project_code} · {row.project_name}"}
            for row in rows[offset : offset + limit]
        ],
    }
