"""算薪草稿、导入复核和对账路由。只做 DTO 和服务分发。"""

from typing import Annotated, Literal

from django.http import HttpResponse
from ninja import File, Query, Router
from ninja.files import UploadedFile
from pydantic import Field

from erp_server.business import ERRORS, Error, PositiveId

from . import services
from .schemas_monthly_trial import (
    DraftEntityList,
    MonthText,
    RateApprovalIn,
    RateApprovalOut,
    SalaryAdjustmentIn,
    SalaryAdjustmentOut,
    SalaryReconciliationOut,
)
from .schemas_statutory_batches import (
    StatutoryBatchConfirmIn,
    StatutoryBatchListOut,
    StatutoryBatchListQuery,
    StatutoryBatchOut,
    StatutoryRowReviewIn,
)

router = Router(tags=["payroll"])


@router.post("monthly-trial/adjustments/{person_id}", response={200: SalaryAdjustmentOut, **ERRORS})
def save_adjustment(
    request, response: HttpResponse, person_id: PositiveId, payload: SalaryAdjustmentIn
):
    response["Cache-Control"] = "private, no-store"
    return services.save_monthly_adjustment(request.auth, person_id, **payload.model_dump())


@router.post("monthly-trial/rate-approvals/{person_id}", response={200: RateApprovalOut, **ERRORS})
def save_rate_approval(
    request, response: HttpResponse, person_id: PositiveId, payload: RateApprovalIn
):
    response["Cache-Control"] = "private, no-store"
    return services.save_monthly_rate_approval(request.auth, person_id, **payload.model_dump())


@router.get("monthly-trial/reconciliation", response={200: SalaryReconciliationOut, **ERRORS})
def reconcile_month(request, response: HttpResponse, month: MonthText):
    response["Cache-Control"] = "private, no-store"
    return services.monthly_salary_reconciliation(request.auth, month=month)


@router.get("statutory-batches/entities", response={200: DraftEntityList, **ERRORS})
def statutory_entities(request, response: HttpResponse):
    response["Cache-Control"] = "private, no-store"
    return services.statutory_entity_options(request.auth)


@router.get("statutory-batches", response={200: StatutoryBatchListOut, **ERRORS})
def statutory_batch_list(request, response: HttpResponse, query: Query[StatutoryBatchListQuery]):
    response["Cache-Control"] = "private, no-store"
    return services.list_statutory_batches(request.auth, **query.model_dump())


@router.post("statutory-batches/stage", response={200: StatutoryBatchOut, 503: Error, **ERRORS})
def statutory_batch_stage(
    request,
    response: HttpResponse,
    salary_month: MonthText,
    fee_month: MonthText,
    entity_id: PositiveId,
    idempotency_key: Annotated[str, Field(min_length=1, max_length=128)],
    files: File[list[UploadedFile]],
    corrects_version: Annotated[int, Field(ge=0)] | None = None,
    fund_contribution_type: Literal["NORMAL", "BACKPAY"] | None = None,
):
    response["Cache-Control"] = "private, no-store"
    return services.stage_statutory_batch(
        request.auth,
        salary_month=salary_month,
        fee_month=fee_month,
        entity_id=entity_id,
        idempotency_key=idempotency_key,
        corrects_version=corrects_version,
        fund_contribution_type=fund_contribution_type,
        files=files,
    )


@router.get("statutory-batches/{batch_id}", response={200: StatutoryBatchOut, **ERRORS})
def statutory_batch_detail(request, response: HttpResponse, batch_id: PositiveId):
    response["Cache-Control"] = "private, no-store"
    return services.get_statutory_batch(request.auth, batch_id)


@router.post(
    "statutory-batches/{batch_id}/review", response={200: StatutoryBatchOut, 503: Error, **ERRORS}
)
def statutory_batch_review(
    request, response: HttpResponse, batch_id: PositiveId, payload: StatutoryRowReviewIn
):
    response["Cache-Control"] = "private, no-store"
    return services.review_statutory_row(request.auth, batch_id, **payload.model_dump())


@router.post(
    "statutory-batches/{batch_id}/confirm", response={200: StatutoryBatchOut, 503: Error, **ERRORS}
)
def statutory_batch_post(
    request, response: HttpResponse, batch_id: PositiveId, payload: StatutoryBatchConfirmIn
):
    response["Cache-Control"] = "private, no-store"
    return services.confirm_statutory_batch(request.auth, batch_id, **payload.model_dump())
