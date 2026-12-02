from typing import Literal

from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .schemas import Limit, Offset
from .settlement_schemas import (
    BillingApplicationInvoiceCreate,
    InvoiceReceiptRegister,
    SettlementAllocate,
    SettlementAllocationOptions,
    SettlementBillingTrend,
    SettlementGroupInvoiceCreate,
    SettlementInvoiceCreate,
    SettlementInvoiceOptions,
    SettlementInvoiceOut,
    SettlementInvoicePage,
    SettlementInvoiceSummary,
    SettlementReceiptCreate,
    SettlementReceiptOut,
    SettlementReceiptPage,
    SettlementReceiptSummary,
    SettlementReceivableAging,
    SettlementReceivablePage,
    SettlementReceivableSummary,
    SettlementReverse,
)

router = Router(tags=["annotation-settlement"])


@router.get("settlement/invoice-options", response={200: SettlementInvoiceOptions, **ERRORS})
def invoice_options(
    request, project_id: PositiveId, search: str = "", offset: Offset = 0, limit: Limit = 50
):
    return services.settlement_invoice_options(
        request.auth, project_id=project_id, search=search, offset=offset, limit=limit
    )


@router.get("settlement/allocation-options", response={200: SettlementAllocationOptions, **ERRORS})
def allocation_options(
    request, project_id: PositiveId, search: str = "", offset: Offset = 0, limit: Limit = 50
):
    return services.settlement_allocation_options(
        request.auth, project_id=project_id, search=search, offset=offset, limit=limit
    )


@router.get("settlement/invoices", response={200: SettlementInvoicePage, **ERRORS})
def invoices(
    request,
    search: str = "",
    project_search: str = "",
    project_id: PositiveId | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.settlement_invoices(
        request.auth,
        search=search,
        project_search=project_search,
        project_id=project_id,
        offset=offset,
        limit=limit,
    )


@router.post("settlement/invoices", response={200: SettlementInvoiceOut, **ERRORS})
def create_invoice(request, payload: SettlementInvoiceCreate):
    return services.settlement_create_invoice(request.auth, payload.model_dump(exclude_unset=True))


@router.post("settlement/invoices/from-group", response={200: SettlementInvoiceOut, **ERRORS})
def create_group_invoice(request, payload: SettlementGroupInvoiceCreate):
    return services.create_group_invoice(request.auth, payload.model_dump(exclude_unset=True))


@router.post(
    "settlement/invoices/from-billing-application", response={200: SettlementInvoiceOut, **ERRORS}
)
def create_application_invoice(request, payload: BillingApplicationInvoiceCreate):
    return services.create_billing_application_invoice(
        request.auth, payload.model_dump(exclude_unset=True)
    )


@router.get("settlement/invoices/summary", response={200: SettlementInvoiceSummary, **ERRORS})
def invoice_summary(request):
    return services.settlement_invoice_summary(request.auth)


@router.get("settlement/invoices/{invoice_id}", response={200: SettlementInvoiceOut, **ERRORS})
def invoice_detail(request, invoice_id: PositiveId):
    return services.settlement_invoice_detail(request.auth, invoice_id)


@router.post(
    "settlement/invoices/{invoice_id}/receipts", response={200: SettlementInvoiceOut, **ERRORS}
)
def register_invoice_receipt(request, invoice_id: PositiveId, payload: InvoiceReceiptRegister):
    return services.register_invoice_receipt(
        request.auth, invoice_id, payload.model_dump(exclude_unset=True)
    )


@router.post(
    "settlement/invoices/{invoice_id}/reverse", response={200: SettlementInvoiceOut, **ERRORS}
)
def reverse_invoice(request, invoice_id: PositiveId, payload: SettlementReverse):
    return services.settlement_reverse_invoice(
        request.auth, invoice_id, payload.model_dump(exclude_unset=True)
    )


@router.get("settlement/receipts", response={200: SettlementReceiptPage, **ERRORS})
def receipts(
    request,
    search: str = "",
    project_search: str = "",
    project_id: PositiveId | None = None,
    status: Literal["POSTED", "REVERSED"] | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.settlement_receipts(
        request.auth,
        search=search,
        project_search=project_search,
        project_id=project_id,
        status=status,
        offset=offset,
        limit=limit,
    )


@router.post("settlement/receipts", response={200: SettlementReceiptOut, **ERRORS})
def create_receipt(request, payload: SettlementReceiptCreate):
    return services.settlement_create_receipt(request.auth, payload.model_dump(exclude_unset=True))


@router.get("settlement/receipts/summary", response={200: SettlementReceiptSummary, **ERRORS})
def receipt_summary(request):
    return services.settlement_receipt_summary(request.auth)


@router.get("settlement/receipts/{receipt_id}", response={200: SettlementReceiptOut, **ERRORS})
def receipt_detail(request, receipt_id: PositiveId):
    return services.settlement_receipt_detail(request.auth, receipt_id)


@router.post(
    "settlement/receipts/{receipt_id}/allocate", response={200: SettlementReceiptOut, **ERRORS}
)
def allocate_receipt(request, receipt_id: PositiveId, payload: SettlementAllocate):
    return services.settlement_allocate_receipt(
        request.auth, receipt_id, payload.model_dump(exclude_unset=True)
    )


@router.post(
    "settlement/receipts/{receipt_id}/reverse", response={200: SettlementReceiptOut, **ERRORS}
)
def reverse_receipt(request, receipt_id: PositiveId, payload: SettlementReverse):
    return services.settlement_reverse_receipt(
        request.auth, receipt_id, payload.model_dump(exclude_unset=True)
    )


@router.post(
    "settlement/allocations/{allocation_id}/reverse", response={200: SettlementReceiptOut, **ERRORS}
)
def reverse_allocation(request, allocation_id: PositiveId, payload: SettlementReverse):
    return services.settlement_reverse_allocation(
        request.auth, allocation_id, payload.model_dump(exclude_unset=True)
    )


@router.get("settlement/receivables", response={200: SettlementReceivablePage, **ERRORS})
def receivables(
    request,
    search: str = "",
    project_search: str = "",
    project_id: PositiveId | None = None,
    outstanding_only: bool = False,
    overdue_only: bool = False,
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.settlement_receivables(
        request.auth,
        search=search,
        project_search=project_search,
        project_id=project_id,
        outstanding_only=outstanding_only,
        overdue_only=overdue_only,
        offset=offset,
        limit=limit,
    )


@router.get("settlement/receivables/summary", response={200: SettlementReceivableSummary, **ERRORS})
def receivable_summary(request):
    return services.settlement_receivable_summary(request.auth)


@router.get("settlement/receivables/aging", response={200: SettlementReceivableAging, **ERRORS})
def receivable_aging(request):
    return services.settlement_receivable_aging(request.auth)


@router.get("settlement/billing-trend", response={200: SettlementBillingTrend, **ERRORS})
def billing_trend(request):
    return services.settlement_billing_trend(request.auth)


def _project_query(request, allowed):
    from ninja.errors import HttpError

    if set(request.GET) - set(allowed):
        raise HttpError(422, "项目只读入口不接受额外筛选参数")


@router.get(
    "projects/{project_id}/settlement/invoices", response={200: SettlementInvoicePage, **ERRORS}
)
def project_invoices(
    request, project_id: PositiveId, search: str = "", offset: Offset = 0, limit: Limit = 50
):
    _project_query(request, ("search", "offset", "limit"))
    return services.project_settlement_invoices(
        request.auth, project_id, search=search, offset=offset, limit=limit
    )


@router.get(
    "projects/{project_id}/settlement/invoices/{invoice_id}",
    response={200: SettlementInvoiceOut, **ERRORS},
)
def project_invoice_detail(request, project_id: PositiveId, invoice_id: PositiveId):
    _project_query(request, ())
    return services.project_settlement_invoice_detail(request.auth, project_id, invoice_id)


@router.get(
    "projects/{project_id}/settlement/receipts", response={200: SettlementReceiptPage, **ERRORS}
)
def project_receipts(
    request, project_id: PositiveId, search: str = "", offset: Offset = 0, limit: Limit = 50
):
    _project_query(request, ("search", "offset", "limit"))
    return services.project_settlement_receipts(
        request.auth, project_id, search=search, offset=offset, limit=limit
    )


@router.get(
    "projects/{project_id}/settlement/receipts/{receipt_id}",
    response={200: SettlementReceiptOut, **ERRORS},
)
def project_receipt_detail(request, project_id: PositiveId, receipt_id: PositiveId):
    _project_query(request, ())
    return services.project_settlement_receipt_detail(request.auth, project_id, receipt_id)


@router.get(
    "projects/{project_id}/settlement/receivables",
    response={200: SettlementReceivablePage, **ERRORS},
)
def project_receivables(
    request,
    project_id: PositiveId,
    search: str = "",
    outstanding_only: bool = False,
    offset: Offset = 0,
    limit: Limit = 50,
):
    _project_query(request, ("search", "outstanding_only", "offset", "limit"))
    return services.project_settlement_receivables(
        request.auth,
        project_id,
        search=search,
        outstanding_only=outstanding_only,
        offset=offset,
        limit=limit,
    )
