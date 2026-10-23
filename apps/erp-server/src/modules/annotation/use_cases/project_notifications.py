from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404

from modules.iam.services import business_permissions_enabled, project_has_permission

from ..models.notifications import (
    ProjectNotification,
    ProjectNotificationRead,
)
from .access import manages_projects, project_for_actor, visible_projects
from .project_read_authorization import ProjectReadAuthorization
from .settlement_access import operation_rows, require_operation


def record_project_notification(*, actor, project_id, event, reason=""):
    project = project_for_actor(actor, project_id)
    if event not in {"PAUSE", "RESUME"}:
        raise ValueError("unsupported project notification")
    if business_permissions_enabled():
        require_operation(
            actor,
            project,
            "annotation.pause_project_execution"
            if event == "PAUSE"
            else "annotation.resume_project_execution",
        )
    elif not project_has_permission(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    ):
        raise PermissionDenied
    return ProjectNotification.objects.create(
        project_id=project_id, actor=actor, event=event, reason=reason
    )


def _notifications(actor):
    authorization = ProjectReadAuthorization(actor)
    projects = visible_projects(actor, authorization=authorization)
    own = (
        projects.filter(flow_revision__gte=7, pm_id=authorization.person_id)
        if authorization.person_id
        else projects.none()
    )
    allowed = Q(project__in=own, event="QUOTE_READY")
    if authorization.granular:
        try:
            managed = operation_rows(
                actor,
                projects,
                "annotation.view_project_notifications",
                "pm_id",
                authorization=authorization,
            )
            allowed |= Q(project__in=managed)
        except PermissionDenied:
            if not own.exists():
                raise
    elif manages_projects(actor, authorization=authorization):
        allowed |= Q(project__in=projects)
    elif not own.exists():
        raise PermissionDenied
    return (
        ProjectNotification.objects.filter(project__in=projects)
        .filter(allowed)
        .select_related("project", "actor")
        .annotate(
            is_read=Exists(
                ProjectNotificationRead.objects.filter(notification_id=OuterRef("pk"), user=actor)
            )
        )
    )


def notification_list(actor, *, offset=0, limit=20):
    rows = _notifications(actor)
    return {
        "count": rows.count(),
        "unread_count": rows.filter(is_read=False).count(),
        "items": [
            {
                "id": row.pk,
                "project_id": row.project_id,
                "project_name": row.project.project_name,
                "event": row.event,
                "reason": row.reason,
                "actor_name": row.actor.get_full_name() or row.actor.username,
                "created_at": row.created_at,
                "is_read": row.is_read,
            }
            for row in rows[offset : offset + limit]
        ],
    }


@transaction.atomic
def notification_read(actor, notification_id):
    row = get_object_or_404(_notifications(actor), pk=notification_id)
    ProjectNotificationRead.objects.get_or_create(notification=row, user=actor)
    return {"ok": True}


# Compatibility exports for callers of the original public use case.


def output_configuration(actor, project_id):
    from .output_sources import output_configuration as execute

    return execute(actor, project_id)


def update_output_configuration(actor, project_id, data):
    from .output_sources import save_output_source

    return save_output_source(actor, project_id, data)
