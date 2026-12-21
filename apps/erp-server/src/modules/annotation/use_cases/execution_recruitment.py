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
    direct_project_read = authorization.has_permission(
        actor, "annotation.view_project", owner_person_id=project.pm_id
    )
    if not direct_project_read and not (
        {"recruitment_read", "recruitment"}
        & member_permissions_for_project(authorization, actor, project.pk)
    ):
        raise PermissionDenied
    return hr_services.execution_recruitment_demands(project.pk)
