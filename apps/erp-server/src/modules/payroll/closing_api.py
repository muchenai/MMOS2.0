"""所有写入经服务授权与版本校验；HTTP 不接受来源快照、审批状态或后台签名证据。"""

from django.http import HttpResponse
from ninja import Router

from erp_server.business import ERRORS, Error

from . import services
from .schemas_closing import (
    CloseApprovalLink,
    CloseCollect,
    CloseLock,
    CloseNoticeRetry,
    ClosePrepare,
    CloseReopen,
    CloseWaiver,
    ClosingReceipt,
    ClosingStatus,
    MonthText,
)

router = Router(tags=["payroll"])


@router.get("status", response={200: ClosingStatus, **ERRORS})
def salary_close_status(request, response: HttpResponse, month: MonthText):
    response["Cache-Control"] = "private, no-store"
    return services.close_dashboard(request.auth, month=month)


@router.post("collect", response={200: ClosingReceipt, 503: Error, **ERRORS})
def salary_close_collect(request, response: HttpResponse, payload: CloseCollect):
    response["Cache-Control"] = "private, no-store"
    return services.collect_native_inputs(request.auth, **payload.model_dump())


@router.post("tax-waiver", response={200: ClosingReceipt, **ERRORS})
def salary_close_waiver(request, response: HttpResponse, payload: CloseWaiver):
    response["Cache-Control"] = "private, no-store"
    return services.set_tax_waiver(request.auth, **payload.model_dump())


@router.post("calculate", response={200: ClosingReceipt, 503: Error, **ERRORS})
def salary_close_calculate(request, response: HttpResponse, payload: ClosePrepare):
    response["Cache-Control"] = "private, no-store"
    return services.prepare_salary(request.auth, **payload.model_dump())


@router.post("retry-notice", response={200: ClosingReceipt, **ERRORS})
def salary_close_retry_notice(request, response: HttpResponse, payload: CloseNoticeRetry):
    response["Cache-Control"] = "private, no-store"
    return services.retry_close_notice(request.auth, **payload.model_dump())


@router.post("approval-link", response={200: ClosingReceipt, 503: Error, **ERRORS})
def salary_close_approval_link(request, response: HttpResponse, payload: CloseApprovalLink):
    response["Cache-Control"] = "private, no-store"
    return services.bind_salary_approval(request.auth, **payload.model_dump())


@router.post("lock", response={200: ClosingReceipt, 503: Error, **ERRORS})
def salary_close_lock(request, response: HttpResponse, payload: CloseLock):
    response["Cache-Control"] = "private, no-store"
    return services.close_salary_month(request.auth, **payload.model_dump())


@router.post("reopen", response={200: ClosingReceipt, 503: Error, **ERRORS})
def salary_close_reopen(request, response: HttpResponse, payload: CloseReopen):
    response["Cache-Control"] = "private, no-store"
    return services.reopen_salary_month(request.auth, **payload.model_dump())
