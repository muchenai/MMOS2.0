from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.hr import services as hr_services
from modules.iam.services import business_permissions_enabled, project_has_permission

from ..models import ProjectInitiationRequest
from ..project_status import ProjectStatus
from .access import project_for_actor
from .project_read_authorization import ProjectReadAuthorization
from .settlement_access import operation_allowed, require_operation


def _editable_project(actor, project_id, *, lock=False, retry=False):
    project = project_for_actor(actor, project_id, lock=lock)
    if business_permissions_enabled():
        require_operation(
            actor,
            project,
            "annotation.retry_execution_recruitment"
            if retry
            else "annotation.request_execution_recruitment",
        )
    elif not project_has_permission(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    ):
        raise PermissionDenied
    if project.status != ProjectStatus.OPERATING:
        raise HttpError(409, "只有进行中的项目可以申请招聘")
    return project


@transaction.atomic
def create_execution_recruitment_request(actor, project_id, data):
    project = _editable_project(actor, project_id, lock=True)
    application = get_object_or_404(ProjectInitiationRequest, project=project)
    return hr_services.create_execution_recruitment(
        actor=actor,
        project_id=project.pk,
        application_id=application.pk,
        command=data,
    )


def execution_recruitment_demands(actor, project_id):
    authorization = ProjectReadAuthorization(actor)
    project = project_for_actor(actor, project_id, authorization=authorization)
    rows = hr_services.execution_recruitment_demands(project_id)
    for row in rows:
        row["can_retry"] = (
            row["can_retry"]
            and project.status == ProjectStatus.OPERATING
            and operation_allowed(
                actor,
                project,
                "annotation.retry_execution_recruitment",
                authorization=authorization,
            )
        )
    return rows


@transaction.atomic
def retry_execution_recruitment_request(actor, project_id, demand_id):
    _editable_project(actor, project_id, lock=True, retry=True)
    # HR owns the demand. The project check prevents crossing into another project's request.
    from modules.hr.models import RecruitmentDemand

    get_object_or_404(
        RecruitmentDemand,
        pk=demand_id,
        project_id=project_id,
        demand_type=RecruitmentDemand.DemandType.EXECUTION,
    )
    return hr_services.retry_execution_recruitment(actor=actor, demand_id=demand_id)
