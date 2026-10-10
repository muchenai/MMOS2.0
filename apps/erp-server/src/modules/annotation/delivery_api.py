from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .delivery_schemas import DeliveryAction, DeliveryActionResult, ProjectSettlementSummary

router = Router(tags=["project-delivery"])


@router.get(
    "projects/{project_id}/settlement-summary", response={200: ProjectSettlementSummary, **ERRORS}
)
def settlement_summary(request, project_id: PositiveId):
    return services.project_settlement_summary(request.auth, project_id)


@router.post(
    "projects/{project_id}/delivery-action",
    response={200: ProjectSettlementSummary | DeliveryActionResult, **ERRORS},
)
def delivery_action(request, project_id: PositiveId, payload: DeliveryAction):
    return services.project_delivery_action(request.auth, project_id, payload.model_dump())
