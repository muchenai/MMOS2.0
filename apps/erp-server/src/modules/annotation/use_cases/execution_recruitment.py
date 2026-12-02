from modules.hr import services as hr_services

from .access import project_for_actor
from .project_read_authorization import ProjectReadAuthorization


def execution_recruitment_demands(actor, project_id):
    project = project_for_actor(actor, project_id, authorization=ProjectReadAuthorization(actor))
    return hr_services.execution_recruitment_demands(project.pk)
