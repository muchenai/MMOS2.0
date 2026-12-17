"""受控薪资汇总及 XLSX 回执均禁止缓存。"""

from django.http import HttpResponse
from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .schemas_funding import (
    FundingDetail,
    FundingGenerateIn,
    FundingList,
    FundingMonthIn,
    FundingRetryOut,
    FundingStamp,
    FundingWorkbook,
)
from .schemas_monthly_trial import MonthText

router = Router(tags=["payroll"])


@router.get("/estimates", response={200: FundingList, **ERRORS})
def funding_estimates(request, response: HttpResponse, month: MonthText):
    response["Cache-Control"] = "private, no-store"
    return services.funding.list_estimates(request.auth, month=month)


@router.get("/estimates/{estimate_id}", response={200: FundingDetail, **ERRORS})
def funding_detail(request, response: HttpResponse, estimate_id: PositiveId):
    response["Cache-Control"] = "private, no-store"
    return services.funding.detail(request.auth, estimate_id=estimate_id)


@router.post("/estimates", response={200: FundingStamp, **ERRORS})
def generate_funding_estimate(request, response: HttpResponse, payload: FundingGenerateIn):
    response["Cache-Control"] = "private, no-store"
    return services.funding.generate(request.auth, **payload.model_dump())


@router.post("/estimates/{estimate_id}/export", response={200: FundingWorkbook, **ERRORS})
def export_funding_estimate(request, response: HttpResponse, estimate_id: PositiveId):
    response["Cache-Control"] = "private, no-store"
    return services.funding.export_estimate(request.auth, estimate_id=estimate_id)


@router.post("/approval-attachment", response={200: FundingWorkbook, **ERRORS})
def export_salary_approval_attachment(request, response: HttpResponse, payload: FundingMonthIn):
    response["Cache-Control"] = "private, no-store"
    return services.funding.approval_attachment(request.auth, month=payload.month)


@router.post("/notices/{notice_id}/retry", response={200: FundingRetryOut, **ERRORS})
def retry_funding_notice(request, response: HttpResponse, notice_id: PositiveId):
    response["Cache-Control"] = "private, no-store"
    return services.funding.retry_own_notice(request.auth, notice_id)
