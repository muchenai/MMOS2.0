from ninja import Router

from erp_server.business import ERRORS

from . import services
from .dto.project_groups import (
    GroupConfigurationInput,
    GroupConfigurationOptions,
    GroupConfigurationOut,
    ProjectGroupResult,
)

router = Router()


@router.get("configurations", response={200: list[GroupConfigurationOut], **ERRORS})
def project_group_configurations(request):
    return services.project_group_configurations(request.auth)


@router.get(
    "configurations/{sync_config_id}/options", response={200: GroupConfigurationOptions, **ERRORS}
)
def project_group_configuration_options(request, sync_config_id: int, search: str = ""):
    return services.project_group_configuration_options(request.auth, sync_config_id, search=search)


@router.put("configurations/{sync_config_id}", response={200: GroupConfigurationOut, **ERRORS})
def update_project_group_configuration(
    request, sync_config_id: int, payload: GroupConfigurationInput
):
    return services.update_project_group_configuration(
        request.auth, sync_config_id, payload.model_dump()
    )


@router.get("projects/{project_id}", response={200: ProjectGroupResult, **ERRORS})
def project_group_result(request, project_id: int):
    return services.project_group_result(request.auth, project_id)
