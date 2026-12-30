from django.core.exceptions import PermissionDenied

from modules.hr import services as hr_services
from modules.iam.services import authorization_read_scope

from ..models import TrialStatus
from ..project_status import ProjectStatus
from .access import project_for_actor, project_operation
from .project_read_authorization import ProjectReadAuthorization, member_permissions_for_project
from .trials import trial_operation


def can_submit_project_recruitment(actor, project, *, trial_id=None, replay=False):
    """Check the live stage for a new request, or its saved stage for a verified replay."""
    authorization = ProjectReadAuthorization(actor)
    if any(
        authorization.explicitly_denied(code, owner_person_id=authorization.person_id)
        for code in ("hr.view_recruitment_requests", "hr.submit_recruitment_request")
    ):
        return False
    delegated = "recruitment" in authorization.member_permissions_for_project(actor, project.pk)
    trial_request = trial_id is not None if replay else project.status == ProjectStatus.TRIAL
    if trial_request:
        trial = getattr(project, "trial", None)
        if not trial or (trial_id is not None and trial.pk != trial_id):
            return False
        if not replay and (trial.status != TrialStatus.IN_PROGRESS or trial.result):
            return False
        return delegated or trial_operation(
            actor, project, "request_trial_recruitment", authorization=authorization
        )
    return (
        trial_id is None
        and (replay or project.status == ProjectStatus.OPERATING)
        and (
            delegated
            or project_operation(
                actor, project, "request_execution_recruitment", authorization=authorization
            )
        )
    )


@authorization_read_scope
def execution_recruitment_demands(actor, project_id):
    authorization = ProjectReadAuthorization(actor)
    project = project_for_actor(
        actor, project_id, authorization=authorization, include_members=True
    )
    if authorization.has_permission(
        actor, "annotation.view_project", owner_person_id=project.pm_id
    ):
        return hr_services.execution_recruitment_demands(project.pk)
    if "recruitment_read" not in member_permissions_for_project(authorization, actor, project.pk):
        raise PermissionDenied
    # Keep the legacy shape without exposing request text or diagnostics.
    return [
        {**item, "requirement_text": "", "error_code": ""}
        for item in hr_services.execution_recruitment_demands(project.pk)
    ]
