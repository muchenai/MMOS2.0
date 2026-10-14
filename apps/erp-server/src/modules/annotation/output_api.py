from ninja import Router
from ninja.errors import HttpError

from erp_server.business import ERRORS

from . import services
from .output_schemas import (
    OutputConfigurationInput,
    OutputConfigurationOut,
    OutputProjectOptions,
    OutputSourcePage,
)

router = Router(tags=["project-output-sources"])


@router.get(
    "/projects/{project_id}/output-config", response={200: OutputConfigurationOut, **ERRORS}
)
def get_output_config(request, project_id: int):
    return services.project_output_configuration(request.auth, project_id)


@router.put(
    "/projects/{project_id}/output-config", response={200: OutputConfigurationOut, **ERRORS}
)
def put_output_config(request, project_id: int, payload: OutputConfigurationInput):
    return services.save_output_source(request.auth, project_id, payload.model_dump())


@router.get("/output-sources", response={200: OutputSourcePage, **ERRORS})
def list_output_sources(
    request, search: str = "", state: str = "", offset: int = 0, limit: int = 20
):
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")
    return services.output_sources(
        request.auth, search=search, state=state, offset=offset, limit=limit
    )


@router.get("/output-sources/project-options", response={200: OutputProjectOptions, **ERRORS})
def output_project_options(request, search: str = ""):
    return services.output_source_project_options(request.auth, search=search)
