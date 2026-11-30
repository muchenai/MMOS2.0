from ninja import Query, Router, Status

from erp_server.business import ERRORS

from . import services
from .dto.finance_approval_records import (
    FinanceApprovalDetailOut,
    FinanceApprovalPage,
    FinanceApprovalPaymentSummary,
    FinanceApprovalQuery,
    FinanceApprovalReadJobOut,
    FinanceApprovalRetryInput,
    FinanceApprovalSummaryQuery,
)

router = Router(tags=["finance-approval"])


@router.get("", response={200: FinanceApprovalPage, **ERRORS})
def records(request, query: Query[FinanceApprovalQuery]):
    return services.finance_approval_records(request.auth, **query.model_dump())


@router.get("/summary", response={200: FinanceApprovalPaymentSummary, **ERRORS})
def summary(request, query: Query[FinanceApprovalSummaryQuery]):
    return services.finance_approval_payment_summary(request.auth, **query.model_dump())


@router.get("/{record_id}", response={200: FinanceApprovalDetailOut, **ERRORS})
def detail(request, record_id: int):
    return services.finance_approval_detail(request.auth, record_id)


@router.post("/{record_id}/retry", response={202: FinanceApprovalReadJobOut, **ERRORS})
def retry(request, record_id: int, payload: FinanceApprovalRetryInput):
    return Status(
        202, services.retry_finance_approval_read(request.auth, record_id, payload.model_dump())
    )


@router.get(
    "/{record_id}/attachments/{attachment_index}",
    response={200: bytes, **ERRORS},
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
def attachment(request, record_id: int, attachment_index: int):
    return services.finance_approval_attachment(request.auth, record_id, attachment_index)
