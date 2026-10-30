from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from ninja import Schema
from pydantic import BeforeValidator, Field

from erp_server.business import PositiveId, StrictSchema

from .cash_schemas import CashAmount


def settlement_money(value):
    if isinstance(value, (float, bool)) or not isinstance(value, (str, int, Decimal)):
        raise ValueError("金额必须是十进制字符串")
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("金额无效") from exc
    if not amount.is_finite() or amount <= 0 or amount >= Decimal("10000000000000000"):
        raise ValueError("金额必须大于零且在有效范围")
    if amount.as_tuple().exponent < -2:
        raise ValueError("金额最多两位小数")
    return amount.quantize(Decimal("0.01"))


SettlementMoney = Annotated[Decimal, BeforeValidator(settlement_money)]
SettlementText = Annotated[str, Field(min_length=1, max_length=128)]
SettlementEvidence = Annotated[str, Field(min_length=1, max_length=2000)]


class SettlementInvoiceLine(StrictSchema):
    batch_id: PositiveId
    amount: SettlementMoney
    due_date: date | None = None


class SettlementGroupInvoiceLine(StrictSchema):
    batch_id: PositiveId
    amount: SettlementMoney
    # Accepted for compatibility only; the server derives the date from customer terms.
    due_date: date | None = None
    customer_full_name: str | None = Field(default=None, max_length=200)
    taxpayer_id: str | None = Field(default=None, max_length=64)
    invoice_project_name: str | None = Field(default=None, max_length=200)
    tax_classification_code: str | None = Field(default=None, max_length=64)


class SettlementReceiptLine(StrictSchema):
    receivable_id: PositiveId
    amount: SettlementMoney


class SettlementInvoiceCreate(StrictSchema):
    project_id: PositiveId
    invoice_no: SettlementText
    issued_on: date
    amount: SettlementMoney
    evidence_url: str = Field(default="", max_length=2000)
    idempotency_key: SettlementText
    allocations: list[SettlementInvoiceLine] = Field(min_length=1, max_length=100)
    invoice_file_id: PositiveId
    invoice_type: str = Field(default="", max_length=32)
    invoice_serial_number: str = Field(default="", max_length=128)
    quantity: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    is_tax_inclusive: bool | None = None
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)


class SettlementGroupInvoiceCreate(StrictSchema):
    group_id: PositiveId
    invoice_no: SettlementText
    issued_on: date
    amount: SettlementMoney
    evidence_url: str = Field(default="", max_length=2000)
    idempotency_key: SettlementText
    allocations: list[SettlementGroupInvoiceLine] = Field(min_length=1, max_length=100)
    invoice_file_id: PositiveId
    invoice_type: str = Field(default="", max_length=32)
    invoice_serial_number: str = Field(default="", max_length=128)
    quantity: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    is_tax_inclusive: bool | None = None
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)


class SettlementReceiptCreate(StrictSchema):
    project_id: PositiveId
    received_on: date
    amount: SettlementMoney
    reference: SettlementText
    evidence_url: SettlementEvidence
    idempotency_key: SettlementText
    allocations: list[SettlementReceiptLine] = Field(default_factory=list, max_length=100)


class SettlementAllocate(StrictSchema):
    version: PositiveId
    allocations: list[SettlementReceiptLine] = Field(min_length=1, max_length=100)


class InvoiceReceiptRegister(StrictSchema):
    version: PositiveId
    cumulative_amount: CashAmount
    received_on: date
    payer: str = Field(min_length=1, max_length=200)
    summary: str = Field(default="发票回款", min_length=1, max_length=1000)
    idempotency_key: SettlementText
    allocations: list[SettlementReceiptLine] = Field(default_factory=list, max_length=100)


class SettlementReverse(StrictSchema):
    version: PositiveId
    reason: Annotated[str, Field(min_length=1, max_length=1000)]
    evidence_url: SettlementEvidence


class SettlementInvoiceLineOut(Schema):
    project_id: int | None = None
    project_name: str | None = None
    id: int
    batch_id: int
    batch_title: str
    amount: str
    due_date: date | None
    receivable_id: int | None
    project_code: str = ""
    acceptance_no: str = ""
    ocr_remark: str = ""
    pm_name: str = ""
    previous_pm_name: str = ""
    mentor_pm_name: str = ""
    parent_project_name: str = ""
    project_started_on: date | None = None
    project_ended_on: date | None = None
    is_final: bool | None = None
    period_start: date | None = None
    period_end: date | None = None
    approved_at: datetime | None = None
    quantity_description: str = ""
    evidence_file_id: int | None = None
    acceptance_file_id: int | None = None
    acceptance_url: str = ""
    received_amount: str | None = None
    outstanding_amount: str | None = None
    customer_full_name: str = ""
    taxpayer_id: str = ""
    invoice_project_name: str = ""
    tax_classification_code: str = ""


class SettlementReceiptLineOut(Schema):
    id: int
    receivable_id: int
    batch_title: str
    invoice_no: str
    amount: str
    status: str
    version: int
    can_reverse: bool
    reason: str
    evidence_url: str


class SettlementDocumentOut(Schema):
    id: int
    project_id: int
    project_name: str
    currency: Literal["CNY"]
    amount: str
    status: str
    version: int
    evidence_url: str
    reason: str
    reversal_evidence_url: str
    can_reverse: bool


class SettlementInvoiceOut(SettlementDocumentOut):
    project_id: int | None
    group_id: int | None = None
    invoice_no: str
    issued_on: date
    invoice_file_id: int | None = None
    invoice_file_name: str = ""
    invoice_type: str = ""
    invoice_serial_number: str = ""
    quantity: str | None = None
    unit_price: str | None = None
    unit_price_source: str = ""
    is_tax_inclusive: bool | None = None
    tax_rate: str | None = None
    net_amount: str | None = None
    tax_amount: str | None = None
    confirmed_at: datetime | None = None
    confirmed_by_name: str = ""
    can_view_receipts: bool = False
    received_amount: str | None = None
    outstanding_amount: str | None = None
    receipt_status: str | None = None
    allocations: list[SettlementInvoiceLineOut]
    can_record_receipt: bool = False


class SettlementReceiptOut(SettlementDocumentOut):
    cash_entry_id: int | None = None
    cash_amount: str | None = None
    source_kind: str = "BANK_RECEIPT"
    reference: str
    received_on: date
    unallocated_amount: str
    can_allocate: bool
    allocations: list[SettlementReceiptLineOut]


class SettlementReceivableOut(Schema):
    id: int
    project_id: int
    project_name: str
    batch_id: int
    batch_title: str
    invoice_id: int
    invoice_no: str
    currency: Literal["CNY"]
    amount: str
    due_date: date | None
    received_amount: str
    outstanding_amount: str
    overdue_amount: str
    is_overdue: bool


class SettlementInvoicePage(Schema):
    count: int
    items: list[SettlementInvoiceOut]


class SettlementReceiptPage(Schema):
    count: int
    items: list[SettlementReceiptOut]


class SettlementReceivablePage(Schema):
    count: int
    items: list[SettlementReceivableOut]


class SettlementInvoiceOption(Schema):
    id: int
    sequence: int
    title: str
    available_amount: str


class SettlementInvoiceOptions(Schema):
    count: int
    items: list[SettlementInvoiceOption]


class SettlementAllocationOption(Schema):
    id: int
    label: str
    outstanding_amount: str


class SettlementAllocationOptions(Schema):
    count: int
    items: list[SettlementAllocationOption]
