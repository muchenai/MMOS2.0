from ninja import Router

from erp_server.business import ERRORS

from . import services
from .operating_sources_schemas import (
    ExternalRateInput,
    ExternalRateOut,
    MonthDaysInput,
    MonthDaysOut,
    OperatingSourceOptionsOut,
    OperatingSourcesOut,
    SourceMappingInput,
    SourceMappingOut,
)

router = Router(tags=["operating-sources"])


@router.get("/options", response={200: OperatingSourceOptionsOut, **ERRORS})
def options(request):
    return services.operating_source_options(request.auth)


@router.get("/{project_id}", response={200: OperatingSourcesOut, **ERRORS})
def operating_sources(request, project_id: int):
    return services.list_operating_sources(request.auth, project_id)


@router.post("/{project_id}/rates", response={200: ExternalRateOut, **ERRORS})
def save_rate(request, project_id: int, payload: ExternalRateInput):
    return services.save_operating_external_rate(request.auth, project_id, **payload.model_dump())


@router.post("/{project_id}/monthly-days", response={200: MonthDaysOut, **ERRORS})
def save_days(request, project_id: int, payload: MonthDaysInput):
    return services.save_operating_month_days(request.auth, project_id, **payload.model_dump())


@router.put("/{project_id}/mapping", response={200: SourceMappingOut, **ERRORS})
def save_mapping(request, project_id: int, payload: SourceMappingInput):
    return services.save_operating_source_mapping(request.auth, project_id, **payload.model_dump())
