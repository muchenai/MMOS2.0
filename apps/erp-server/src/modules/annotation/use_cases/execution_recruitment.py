from django.core.exceptions import PermissionDenied

from modules.hr import services as hr_services
from modules.iam.services import authorization_read_scope

from .access import project_for_actor
from .project_read_authorization import ProjectReadAuthorization, member_permissions_for_project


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
