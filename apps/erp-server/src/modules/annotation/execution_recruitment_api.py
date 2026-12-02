from datetime import datetime

from ninja import Router

from erp_server.business import ERRORS, StrictSchema

from . import services

router = Router(tags=["annotation-execution-recruitment"])


class ExecutionRecruitmentOut(StrictSchema):
    demand_id: int
    demand_type: str
    project_id: int
    trial_id: int | None
    application_id: int
    headcount: int
    requirement_text: str
    status: str
    dispatch_status: str
    can_retry: bool
    error_code: str
    confirmed_count: int
    version: int
    created_at: datetime


@router.get(
    "projects/{project_id}/recruitment-demands",
    response={200: list[ExecutionRecruitmentOut], **ERRORS},
)
def list_execution_recruitment(request, project_id: int):
    return services.execution_recruitment_demands(request.auth, project_id)
