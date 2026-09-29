from django.core.exceptions import PermissionDenied
from django.db import transaction
from ninja.errors import HttpError
from pydantic import ValidationError

from erp_server.business import validated
from modules.audit.services import business_operations_for_object, record_business_operation
from modules.iam.services import project_has_permission
from modules.organization.services import lock_structure_mutation

from ..project_status import ProjectStatus
from ..schemas import ProjectUpdate, ReassignInput, VoidInput
from .access import (
    check_dates,
    check_url,
    check_version,
    manages_projects,
    project_for_actor,
    project_result,
    project_snapshot,
    require_pmo,
    search_projects,
    visible_projects,
)
from .creation import valid_pm
from .preflight import downstream_blockers
from .status import transition_project_status


def projects(actor, *, search="", status=None, offset=0, limit=50):
    rows = search_projects(visible_projects(actor), search).select_related(
        "customer", "requirement", "pm", "parent"
    )
    if status is not None:
        rows = rows.filter(status=status)
    return {
        "count": rows.count(),
        "items": [
            project_result(actor, p) for p in rows.order_by("-project_id")[offset : offset + limit]
        ],
    }


def project_detail(actor, project_id):
    return project_result(actor, project_for_actor(actor, project_id))


def project_history(actor, project_id):
    project = project_for_actor(actor, project_id)
    application = project.initiation
    snapshot = dict(application.snapshot)
    operations = list(
        business_operations_for_object(actor=actor, object_type="project", object_id=project.pk)
    )
    if not manages_projects(actor):
        snapshot["parent_id"] = None
        for operation in operations:
            operation.before = {k: v for k, v in operation.before.items() if k != "parent_id"}
            operation.after = {k: v for k, v in operation.after.items() if k != "parent_id"}
    return {
        "application": {
            "id": application.pk,
            "actor_id": application.actor_id,
            "created_at": application.created_at,
            "source": "ERP_WEB",
            "status": application.status,
            "version": application.version,
            "snapshot": snapshot,
            "reviews": application.details.get("review_history", []),
        },
        "statuses": list(project.status_history.order_by("history_id")),
        "operations": operations,
    }


@transaction.atomic
def update_project(actor, project_id, data):
    lock_structure_mutation()
    project = project_for_actor(actor, project_id, lock=True)
    if not project_has_permission(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    ):
        raise PermissionDenied
    try:
        data = ProjectUpdate.model_validate(data).model_dump(exclude_unset=True)
    except ValidationError:
        raise HttpError(422, "字段值不合法") from None
    version = data.pop("version")
    if not data:
        raise HttpError(422, "至少修改一个字段")
    if not manages_projects(actor) and set(data) - {
        "remarks",
        "management_document_url",
        "key_progress",
    }:
        raise PermissionDenied
    check_version(project, version)
    check_dates(data.get("started_on", project.started_on), data.get("ended_on", project.ended_on))
    check_url(data.get("management_document_url", ""))
    before = project_snapshot(project)
    for key, value in data.items():
        setattr(project, key, value)
    project.version += 1
    project.save()
    record_business_operation(
        actor=actor,
        action="project.updated",
        object_type="project",
        object_id=project.pk,
        before=before,
        after=project_snapshot(project),
    )
    return project_result(actor, project)


@transaction.atomic
def reassign_project(actor, project_id, data):
    lock_structure_mutation()
    require_pmo(actor)
    data = validated(ReassignInput, data)
    pm = valid_pm(data["pm_id"])
    project = project_for_actor(actor, project_id, lock=True)
    if not project_has_permission(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    ):
        raise PermissionDenied
    check_version(project, data["version"])
    if project.pm_id == pm.pk:
        raise HttpError(422, "新 PM 与当前 PM 相同")
    before = {"pm_id": project.pm_id, "version": project.version}
    project.pm = pm
    project.version += 1
    project.save()
    record_business_operation(
        actor=actor,
        action="project.reassigned",
        object_type="project",
        object_id=project.pk,
        before=before,
        after={"pm_id": pm.pk, "version": project.version},
        reason=data["reason"],
    )
    return project_result(actor, project)


@transaction.atomic
def void_project(actor, project_id, data):
    lock_structure_mutation()
    require_pmo(actor)
    data = validated(VoidInput, data)
    project = project_for_actor(actor, project_id, lock=True)
    if not project_has_permission(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    ):
        raise PermissionDenied
    check_version(project, data["version"])
    if project.status != ProjectStatus.WAITING_TRIAL:
        raise HttpError(409, "仅待试标项目可以作废")
    if project.children.exclude(status=ProjectStatus.VOIDED).exists():
        raise HttpError(409, "存在有效子项目，不能作废")
    if downstream_blockers(project):
        raise HttpError(409, "存在下游业务或未回填的历史关联；请执行 project_v1_preflight 检查")
    transition_project_status(
        actor,
        project,
        to_status=ProjectStatus.VOIDED,
        expected_version=data["version"],
        reason=data["reason"],
        action="project.voided",
    )
    return project_result(actor, project)
