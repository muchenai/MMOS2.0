"""财务提成核对路由；领域服务负责鉴权、版本与原子过账。"""

from django.http import HttpResponse
from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import commissions_services as commissions
from .schemas_commissions import (
    CommissionBatchOut,
    CommissionConfirmIn,
    CommissionCostReceipt,
    CommissionCostUpload,
    CommissionExportOut,
    CommissionTrialIn,
)
from .schemas_monthly_trial import MonthText

router = Router(tags=["payroll"])


@router.get("/{month}", response={200: CommissionBatchOut, **ERRORS})
def profit_commission_month(
    request, response: HttpResponse, month: MonthText, version: PositiveId | None = None
):
    response["Cache-Control"] = "private, no-store"
    return commissions.get_batch(request.auth, month, version=version)


@router.post("/{month}/cost-evidence", response={200: CommissionCostReceipt, **ERRORS})
def stage_profit_commission_costs(
    request, response: HttpResponse, month: MonthText, payload: CommissionCostUpload
):
    response["Cache-Control"] = "private, no-store"
    return commissions.stage_cost_evidence(request.auth, month, **payload.model_dump())


@router.post("/{month}/trial", response={200: CommissionBatchOut, **ERRORS})
def trial_profit_commissions(
    request, response: HttpResponse, month: MonthText, payload: CommissionTrialIn
):
    response["Cache-Control"] = "private, no-store"
    return commissions.trial(request.auth, month, **payload.model_dump())


@router.post("/{month}/confirm", response={200: CommissionBatchOut, **ERRORS})
def confirm_profit_commissions(
    request, response: HttpResponse, month: MonthText, payload: CommissionConfirmIn
):
    response["Cache-Control"] = "private, no-store"
    return commissions.confirm(request.auth, month, **payload.model_dump())


@router.get("/{month}/export", response={200: CommissionExportOut, **ERRORS})
def export_profit_commissions(request, response: HttpResponse, month: MonthText):
    response["Cache-Control"] = "private, no-store"
    return commissions.export_results(request.auth, month)
