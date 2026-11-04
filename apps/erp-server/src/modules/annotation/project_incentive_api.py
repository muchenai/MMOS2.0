from datetime import date, datetime
from typing import Annotated

from ninja import Router, Schema
from pydantic import Field

from erp_server.business import ERRORS, PositiveId, StrictSchema

from . import services
from .schemas import Limit, Offset

router = Router()


class IncentivePlanOut(Schema):
    id: int
    project_id: int | None
    source_project_name: str
    serial_number: str
    execution_date: date
    approved_at: datetime | None
    applicant_name: str
    source_status: str
    is_current: bool
    association_status: str
    version: int
    created_at: datetime
    updated_at: datetime
    sync_status: str
    sync_reason: str


class IncentivePlanPage(Schema):
    items: list[IncentivePlanOut]
    total: int


class IncentiveAttachmentOut(Schema):
    id: int
    group: str
    name: str
    size: int | None
    status: str
    download_url: str | None = None


class IncentiveRevisionOut(Schema):
    version: int
    source_status: str
    source_project_name: str
    digest: str
    recorded_at: datetime


class IncentivePlanDetailOut(IncentivePlanOut):
    attachments: list[IncentiveAttachmentOut]
    history: list[IncentiveRevisionOut]
    can_link: bool
    source_entry_url: str | None = None


class IncentiveAssociationInput(StrictSchema):
    project_id: PositiveId
    version: Annotated[int, Field(ge=1)]
    request_id: Annotated[str, Field(min_length=1, max_length=128)]


class IncentiveAssociationOption(Schema):
    id: int
    project_code: str
    project_name: str


class IncentiveAssociationOptions(Schema):
    items: list[IncentiveAssociationOption]
    total: int


@router.get("projects/{project_id}/incentive-plans", response={200: IncentivePlanPage, **ERRORS})
def project_incentive_plans(request, project_id: PositiveId, offset: Offset = 0, limit: Limit = 20):
    return services.project_incentive_plans(request.auth, project_id, offset=offset, limit=limit)


@router.get("incentive-plans/unmatched", response={200: IncentivePlanPage, **ERRORS})
def unmatched_project_incentive_plans(request, offset: Offset = 0, limit: Limit = 20):
    return services.unmatched_project_incentive_plans(request.auth, offset=offset, limit=limit)


@router.get("incentive-plans/{plan_id}", response={200: IncentivePlanDetailOut, **ERRORS})
def project_incentive_plan_detail(request, plan_id: PositiveId):
    return services.project_incentive_plan_detail(request.auth, plan_id)


@router.get(
    "incentive-plans/{plan_id}/association-options",
    response={200: IncentiveAssociationOptions, **ERRORS},
)
def project_incentive_association_options(
    request, plan_id: PositiveId, search: str = "", offset: Offset = 0, limit: Limit = 20
):
    return services.project_incentive_association_options(
        request.auth, plan_id, search=search, offset=offset, limit=limit
    )


@router.post("incentive-plans/{plan_id}/associate", response={200: IncentivePlanOut, **ERRORS})
def associate_project_incentive_plan(
    request, plan_id: PositiveId, payload: IncentiveAssociationInput
):
    return services.associate_project_incentive_plan(request.auth, plan_id, payload.model_dump())
