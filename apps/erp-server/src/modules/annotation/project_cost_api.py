from datetime import date

from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .project_cost_schemas import ProjectCostProfitOut, ProjectMemberFinancialSummaryOut
from .schemas import Limit, Offset

router = Router(tags=["project-cost-profit"])


@router.get(
    "/projects/{project_id}/member-financial-summary",
    response={200: ProjectMemberFinancialSummaryOut, **ERRORS},
)
def project_member_financial_summary(request, project_id: PositiveId):
    return services.project_member_financial_summary(request.auth, project_id)


@router.get("/projects/{project_id}/cost-profit", response={200: ProjectCostProfitOut, **ERRORS})
def project_cost_profit(
    request,
    project_id: PositiveId,
    date_from: date | None = None,
    date_to: date | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.project_cost_profit(
        request.auth, project_id, date_from=date_from, date_to=date_to, offset=offset, limit=limit
    )
