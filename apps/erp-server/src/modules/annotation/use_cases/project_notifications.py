from urllib.parse import urlsplit

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.iam.services import business_permissions_enabled, project_has_permission

from ..models.notifications import (
    ProjectNotification,
    ProjectNotificationRead,
    ProjectOutputConfiguration,
    ProjectOutputConfigurationEvent,
)
from .access import manages_projects, project_for_actor, visible_projects
from .project_read_authorization import ProjectReadAuthorization
from .settlement_access import operation_allowed, operation_rows, require_operation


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
    if not authorization.granular and not manages_projects(actor, authorization=authorization):
        raise PermissionDenied
    projects = visible_projects(actor, authorization=authorization)
    if authorization.granular:
        projects = operation_rows(
            actor,
            projects,
            "annotation.view_project_notifications",
            "pm_id",
            authorization=authorization,
        )
    return (
        ProjectNotification.objects.filter(project__in=projects)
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


def _configuration_result(actor, project, row, *, authorization=None):
    authorization = authorization if authorization is not None else ProjectReadAuthorization(actor)
    return {
        "project_id": project.pk,
        "table_url": row.table_url if row else "",
        "version": row.version if row else 0,
        "can_edit": operation_allowed(
            actor,
            project,
            "annotation.manage_project_output_configuration",
            authorization=authorization,
        ),
        "collection_status": "NOT_CONNECTED",
    }


def output_configuration(actor, project_id):
    authorization = ProjectReadAuthorization(actor)
    project = project_for_actor(actor, project_id, authorization=authorization)
    row = ProjectOutputConfiguration.objects.filter(project=project).first()
    return _configuration_result(actor, project, row, authorization=authorization)


@transaction.atomic
def update_output_configuration(actor, project_id, data):
    project = project_for_actor(actor, project_id, lock=True)
    require_operation(actor, project, "annotation.manage_project_output_configuration")
    url = data["table_url"].strip()
    if url:
        try:
            parsed = urlsplit(url)
            host = (parsed.hostname or "").lower()
            allowed = any(
                host == domain or host.endswith("." + domain)
                for domain in ("feishu.cn", "larkoffice.com", "larksuite.com")
            )
            if (
                parsed.scheme != "https"
                or not allowed
                or parsed.username
                or parsed.password
                or not parsed.path.startswith(("/base/", "/wiki/"))
            ):
                raise ValueError
        except ValueError:
            raise HttpError(422, "请填写飞书多维表格或知识库的 HTTPS 链接") from None
    row = ProjectOutputConfiguration.objects.filter(project=project).first()
    if data["version"] != (row.version if row else 0):
        raise HttpError(409, "产出配置已更新，请刷新重试")
    before = row.table_url if row else ""
    if row:
        row.table_url = url
        row.version += 1
        row.updated_by = actor
        row.save()
    else:
        row = ProjectOutputConfiguration.objects.create(
            project=project, table_url=url, updated_by=actor
        )
    ProjectOutputConfigurationEvent.objects.create(
        configuration=row, actor=actor, before_url=before, after_url=url
    )
    return _configuration_result(actor, project, row)
