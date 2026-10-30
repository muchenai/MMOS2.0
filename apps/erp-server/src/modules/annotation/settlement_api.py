from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .schemas import Limit, Offset
from .settlement_schemas import (
    InvoiceReceiptRegister,
    SettlementAllocate,
    SettlementAllocationOptions,
    SettlementGroupInvoiceCreate,
    SettlementInvoiceCreate,
    SettlementInvoiceOptions,
    SettlementInvoiceOut,
    SettlementInvoicePage,
    SettlementReceiptCreate,
    SettlementReceiptOut,
    SettlementReceiptPage,
    SettlementReceivablePage,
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
    project_id: PositiveId | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.settlement_invoices(
        request.auth, search=search, project_id=project_id, offset=offset, limit=limit
    )


@router.post("settlement/invoices", response={200: SettlementInvoiceOut, **ERRORS})
def create_invoice(request, payload: SettlementInvoiceCreate):
    return services.settlement_create_invoice(request.auth, payload.model_dump())


@router.post("settlement/invoices/from-group", response={200: SettlementInvoiceOut, **ERRORS})
def create_group_invoice(request, payload: SettlementGroupInvoiceCreate):
    return services.create_group_invoice(request.auth, payload.model_dump())


@router.get("settlement/invoices/{invoice_id}", response={200: SettlementInvoiceOut, **ERRORS})
def invoice_detail(request, invoice_id: PositiveId):
    return services.settlement_invoice_detail(request.auth, invoice_id)


@router.post(
    "settlement/invoices/{invoice_id}/receipts", response={200: SettlementInvoiceOut, **ERRORS}
)
def register_invoice_receipt(request, invoice_id: PositiveId, payload: InvoiceReceiptRegister):
    return services.register_invoice_receipt(request.auth, invoice_id, payload.model_dump())


@router.post(
    "settlement/invoices/{invoice_id}/reverse", response={200: SettlementInvoiceOut, **ERRORS}
)
def reverse_invoice(request, invoice_id: PositiveId, payload: SettlementReverse):
    return services.settlement_reverse_invoice(request.auth, invoice_id, payload.model_dump())


@router.get("settlement/receipts", response={200: SettlementReceiptPage, **ERRORS})
def receipts(
    request,
    search: str = "",
    project_id: PositiveId | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.settlement_receipts(
        request.auth, search=search, project_id=project_id, offset=offset, limit=limit
    )


@router.post("settlement/receipts", response={200: SettlementReceiptOut, **ERRORS})
def create_receipt(request, payload: SettlementReceiptCreate):
    return services.settlement_create_receipt(request.auth, payload.model_dump())


@router.get("settlement/receipts/{receipt_id}", response={200: SettlementReceiptOut, **ERRORS})
def receipt_detail(request, receipt_id: PositiveId):
    return services.settlement_receipt_detail(request.auth, receipt_id)


@router.post(
    "settlement/receipts/{receipt_id}/allocate", response={200: SettlementReceiptOut, **ERRORS}
)
def allocate_receipt(request, receipt_id: PositiveId, payload: SettlementAllocate):
    return services.settlement_allocate_receipt(request.auth, receipt_id, payload.model_dump())


@router.post(
    "settlement/receipts/{receipt_id}/reverse", response={200: SettlementReceiptOut, **ERRORS}
)
def reverse_receipt(request, receipt_id: PositiveId, payload: SettlementReverse):
    return services.settlement_reverse_receipt(request.auth, receipt_id, payload.model_dump())


@router.post(
    "settlement/allocations/{allocation_id}/reverse", response={200: SettlementReceiptOut, **ERRORS}
)
def reverse_allocation(request, allocation_id: PositiveId, payload: SettlementReverse):
    return services.settlement_reverse_allocation(request.auth, allocation_id, payload.model_dump())


@router.get("settlement/receivables", response={200: SettlementReceivablePage, **ERRORS})
def receivables(
    request,
    search: str = "",
    project_id: PositiveId | None = None,
    outstanding_only: bool = False,
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.settlement_receivables(
        request.auth,
        search=search,
        project_id=project_id,
        outstanding_only=outstanding_only,
        offset=offset,
        limit=limit,
    )
