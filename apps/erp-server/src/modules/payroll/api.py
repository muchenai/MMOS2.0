from ninja import Query, Router

from erp_server.business import ERRORS

from . import services
from .schemas import (
    PositionCostCreate,
    PositionCostImport,
    PositionCostImportOut,
    PositionCostPage,
    PositionCostQuery,
    PositionCostRow,
)

router = Router(tags=["payroll"])


@router.get("position-costs", response={200: PositionCostPage, **ERRORS})
def position_costs(request, query: Query[PositionCostQuery]):
    return services.list_position_costs(request.auth, **query.model_dump())


@router.post("position-costs/versions", response={200: PositionCostRow, **ERRORS})
def position_cost_create(request, payload: PositionCostCreate):
    return services.create_position_cost(request.auth, **payload.model_dump())


@router.post("position-costs/import", response={200: PositionCostImportOut, **ERRORS})
def position_cost_import(request, payload: PositionCostImport):
    return services.import_position_costs(request.auth, **payload.model_dump())
