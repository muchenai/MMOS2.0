"""申报准备和申报文件。"""

from django.http import HttpResponse
from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .schemas_filing import FilingDecision, FilingJob, FilingLedger, FilingReceipt, FilingRequest
from .schemas_monthly_trial import MonthText

router = Router(tags=["payroll"])


def private(response):
    response["Cache-Control"] = "private, no-store"
    return services.tax_filings


@router.get("", response={200: FilingLedger, **ERRORS})
def tax_filing_ledger(request, response: HttpResponse, month: MonthText):
    return private(response).ledger(request.auth, month)


@router.post("/confirm", response={200: FilingReceipt, **ERRORS})
def tax_filing_confirm(request, response: HttpResponse, payload: FilingDecision):
    return private(response).confirm(request.auth, **payload.model_dump())


@router.post("/exports", response={200: FilingJob, **ERRORS})
def tax_filing_export(request, response: HttpResponse, payload: FilingRequest):
    return private(response).request_export(request.auth, **payload.model_dump())


@router.get("/exports/{job_id}", response={200: FilingJob, **ERRORS})
def tax_filing_status(request, response: HttpResponse, job_id: PositiveId):
    return private(response).status(request.auth, job_id)


@router.get(
    "/exports/{job_id}/download",
    response={200: None, **ERRORS},
    openapi_extra={
        "responses": {
            200: {
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
                }
            }
        }
    },
)
def tax_filing_download(request, job_id: PositiveId):
    return services.tax_filings.download(request.auth, job_id)
