"""工资条管理台 API。文件经鉴权服务下载，不提供 storage key 或媒体 URL。"""

from django.http import HttpResponse
from ninja import Query, Router

from erp_server.business import ERRORS, Error, PositiveId

from . import services
from .schemas_monthly_trial import MonthText
from .schemas_payslips import (
    BankOptionsOut,
    EmployeeSlipOut,
    InternalSlipOut,
    SalarySettlementIn,
    SlipCountOut,
    SlipExportIn,
    SlipExportListOut,
    SlipExportOut,
    SlipExportReceiptOut,
    SlipKeyIn,
    SlipLedgerOut,
    SlipPeriodOut,
    SlipQuery,
    SlipRegisterIn,
    SlipRetryGenerationIn,
    SlipSummaryOut,
)

router = Router(tags=["payroll"])
_FAILURES = {**ERRORS, 503: Error}
_BINARY = {
    "responses": {
        200: {
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            }
        }
    }
}


def private(response):
    response["Cache-Control"] = "private, no-store"
    return services.payslips


@router.get("period", response={200: SlipPeriodOut, **_FAILURES})
def payslip_period(request, response: HttpResponse, month: MonthText):
    return private(response).period(request.auth, month)


@router.get("entries", response={200: SlipLedgerOut, **_FAILURES})
def payslip_ledger(request, response: HttpResponse, query: Query[SlipQuery]):
    return private(response).ledger(request.auth, **query.model_dump())


@router.get("summary", response={200: SlipSummaryOut, **_FAILURES})
def payslip_summary(request, response: HttpResponse, month: MonthText):
    return private(response).summary(request.auth, month)


@router.post("retry-generation", response={200: SlipCountOut, **_FAILURES})
def payslip_retry_generation(request, response: HttpResponse, payload: SlipRetryGenerationIn):
    return private(response).retry_generation(request.auth, **payload.model_dump())


@router.get("entries/{entry_id}/preview", response={200: EmployeeSlipOut, **_FAILURES})
def payslip_preview(request, response: HttpResponse, entry_id: PositiveId):
    return private(response).preview(request.auth, entry_id)


@router.get("entries/{entry_id}/reconcile", response={200: InternalSlipOut, **_FAILURES})
def payslip_reconcile(request, response: HttpResponse, entry_id: PositiveId):
    return private(response).reconcile(request.auth, entry_id)


@router.post("entries/{entry_id}/register", response={200: SlipCountOut, **_FAILURES})
def payslip_register(
    request, response: HttpResponse, entry_id: PositiveId, payload: SlipRegisterIn
):
    return private(response).register(request.auth, entry_id, **payload.model_dump())


@router.post("exports", response={200: SlipExportReceiptOut, **_FAILURES})
def payslip_export_create(request, response: HttpResponse, payload: SlipExportIn):
    return private(response).request_export(request.auth, formal=False, **payload.model_dump())


@router.get("exports", response={200: SlipExportListOut, **_FAILURES})
def payslip_export_list(request, response: HttpResponse, month: MonthText):
    return private(response).listed(request.auth, month=month, formal=False)


@router.get("exports/{job_id}", response={200: SlipExportOut, **_FAILURES})
def payslip_export_job(request, response: HttpResponse, job_id: PositiveId):
    return private(response).status(request.auth, job_id, formal=False)


@router.post("exports/{job_id}/retry", response={200: SlipExportReceiptOut, **_FAILURES})
def payslip_export_retry(request, response: HttpResponse, job_id: PositiveId, payload: SlipKeyIn):
    return private(response).retry_export(
        request.auth, job_id, formal=False, **payload.model_dump()
    )


@router.get("exports/{job_id}/download", response={200: None, **_FAILURES}, openapi_extra=_BINARY)
def payslip_export_download(request, job_id: PositiveId):
    return services.payslips.download(request.auth, job_id, formal=False)


@router.get("bank-options", response={200: BankOptionsOut, **_FAILURES})
def bank_options(request, response: HttpResponse, month: MonthText):
    return private(response).bank_options(request.auth, month)


@router.post("settlements", response={200: SlipExportReceiptOut, **_FAILURES})
def settlement_create(request, response: HttpResponse, payload: SalarySettlementIn):
    return private(response).request_export(request.auth, formal=True, **payload.model_dump())


@router.get("settlements", response={200: SlipExportListOut, **_FAILURES})
def settlement_list(request, response: HttpResponse, month: MonthText):
    return private(response).listed(request.auth, month=month, formal=True)


@router.get("settlements/{job_id}", response={200: SlipExportOut, **_FAILURES})
def settlement_job(request, response: HttpResponse, job_id: PositiveId):
    return private(response).status(request.auth, job_id, formal=True)


@router.post("settlements/{job_id}/retry", response={200: SlipExportReceiptOut, **_FAILURES})
def settlement_retry(request, response: HttpResponse, job_id: PositiveId, payload: SlipKeyIn):
    return private(response).retry_export(request.auth, job_id, formal=True, **payload.model_dump())


@router.get(
    "settlements/{job_id}/download", response={200: None, **_FAILURES}, openapi_extra=_BINARY
)
def settlement_download(request, job_id: PositiveId):
    return services.payslips.download(request.auth, job_id, formal=True)
