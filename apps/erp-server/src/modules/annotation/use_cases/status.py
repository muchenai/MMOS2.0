from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation

from ..models import ProjectStatusHistory
from ..project_status import (
    TERMINAL_PROJECT_STATUSES,
    ProjectStatus,
    can_transition_project_status,
    is_open_project_status_transition,
)
from .access import check_version, project_snapshot


def transition_project_status(
    actor,
    project,
    *,
    to_status: ProjectStatus,
    expected_version: int,
    reason: str,
    action: str,
):
    check_version(project, expected_version)
    from_status = project.status
    if not can_transition_project_status(from_status, to_status):
        raise HttpError(409, "当前项目状态不允许此流转")
    if not is_open_project_status_transition(from_status, to_status):
        raise HttpError(409, "该项目状态流转尚未开放")
    before = project_snapshot(project)
    project.status = to_status
    project.version += 1
    project.save(update_fields=["status", "version", "updated_at"])
    from ..services import sync_project_quotation_work, sync_project_signing_work

    sync_project_signing_work(project)
    sync_project_quotation_work(project)
    ProjectStatusHistory.objects.create(
        project=project,
        from_status=from_status,
        to_status=to_status,
        changed_by_id=actor.pk,
        reason=reason,
    )
    if to_status in TERMINAL_PROJECT_STATUSES:
        from ..services import end_project_members

        end_project_members(
            actor=actor,
            project_id=project.pk,
            effective_at=timezone.now(),
            source=f"project_status:{from_status}->{to_status}",
        )
    record_business_operation(
        actor=actor,
        action=action,
        object_type="project",
        object_id=project.pk,
        before=before,
        after=project_snapshot(project),
        reason=reason,
    )
    from .feishu_project_master_sync import schedule_project_feishu_master_sync

    schedule_project_feishu_master_sync(project.pk)
    return project
