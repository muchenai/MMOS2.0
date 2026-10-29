from ninja.errors import HttpError

from modules.audit.services import record_business_operation

from ..models import ProjectStatusHistory
from ..project_status import (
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
    from ..services import sync_project_signing_work

    sync_project_signing_work(project)
    ProjectStatusHistory.objects.create(
        project=project,
        from_status=from_status,
        to_status=to_status,
        changed_by_id=actor.pk,
        reason=reason,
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
    return project
