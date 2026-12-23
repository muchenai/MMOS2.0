"""财务提成核对路由；领域服务负责鉴权、版本与原子过账。"""

from uuid import UUID

from django.http import HttpResponse
from ninja import File, Router
from ninja.files import UploadedFile

from erp_server.business import ERRORS, PositiveId

from . import commissions_services as commissions
from .schemas_commissions import (
    CommissionAssessmentsParseOut,
    CommissionBatchOut,
    CommissionConfirmIn,
    CommissionCostReceipt,
    CommissionCostUpload,
    CommissionExportOut,
    CommissionPersonOptionsOut,
    CommissionTrialIn,
)
from .schemas_monthly_trial import MonthText

router = Router(tags=["payroll"])

XLSX_OPENAPI_EXTRA = {
    "responses": {
        200: {
            "content": {
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {
                    "schema": {"type": "string", "format": "binary"}
                }
            }
        }
    }
}


@router.get("/person-options", response={200: CommissionPersonOptionsOut, **ERRORS})
def profit_commission_person_options(request, response: HttpResponse, keyword: str = ""):
    response["Cache-Control"] = "private, no-store"
    return commissions.commission_person_options(request.auth, keyword=keyword)


@router.get("/{month}", response={200: CommissionBatchOut, **ERRORS})
def profit_commission_month(
    request, response: HttpResponse, month: MonthText, version: PositiveId | None = None
):
    response["Cache-Control"] = "private, no-store"
    return commissions.get_batch(request.auth, month, version=version)


@router.get(
    "/{month}/cost-evidence/template",
    response={200: None, **ERRORS},
    openapi_extra=XLSX_OPENAPI_EXTRA,
)
def profit_commission_cost_template(request, month: MonthText):
    return commissions.build_cost_evidence_template(request.auth, month)


@router.post("/{month}/cost-evidence/upload", response={200: CommissionCostReceipt, **ERRORS})
def upload_profit_commission_costs_excel(
    request,
    response: HttpResponse,
    month: MonthText,
    idempotency_key: UUID,
    file: File[UploadedFile],
):
    response["Cache-Control"] = "private, no-store"
    return commissions.upload_cost_evidence_excel(
        request.auth, month, uploaded_file=file, idempotency_key=idempotency_key
    )


@router.post("/{month}/cost-evidence", response={200: CommissionCostReceipt, **ERRORS})
def stage_profit_commission_costs(
    request, response: HttpResponse, month: MonthText, payload: CommissionCostUpload
):
    response["Cache-Control"] = "private, no-store"
    return commissions.stage_cost_evidence(request.auth, month, **payload.model_dump())


@router.get(
    "/{month}/assessments/template",
    response={200: None, **ERRORS},
    openapi_extra=XLSX_OPENAPI_EXTRA,
)
def profit_commission_assessments_template(request, month: MonthText):
    return commissions.build_assessments_template(request.auth, month)


@router.post("/{month}/assessments/parse", response={200: CommissionAssessmentsParseOut, **ERRORS})
def parse_profit_commission_assessments(
    request,
    response: HttpResponse,
    month: MonthText,
    file: File[UploadedFile],
):
    response["Cache-Control"] = "private, no-store"
    return commissions.parse_assessments_file(request.auth, month, uploaded_file=file)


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
