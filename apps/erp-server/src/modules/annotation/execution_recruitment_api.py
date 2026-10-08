from datetime import datetime

from ninja import Router
from pydantic import Field

from erp_server.business import ERRORS, NonEmpty, StrictSchema

from . import services

router = Router(tags=["annotation-execution-recruitment"])


class ExecutionRecruitmentInput(StrictSchema):
    headcount: int = Field(gt=0, le=10000)
    requirement_text: NonEmpty = Field(max_length=4000)
    idempotency_key: NonEmpty = Field(max_length=128)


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


@router.post(
    "projects/{project_id}/recruitment-demands", response={200: ExecutionRecruitmentOut, **ERRORS}
)
def create_execution_recruitment(request, project_id: int, payload: ExecutionRecruitmentInput):
    return services.create_execution_recruitment_request(
        request.auth, project_id, payload.model_dump()
    )


@router.post(
    "projects/{project_id}/recruitment-demands/{demand_id}/retry",
    response={200: ExecutionRecruitmentOut, **ERRORS},
)
def retry_execution_recruitment(request, project_id: int, demand_id: int):
    return services.retry_execution_recruitment_request(request.auth, project_id, demand_id)
