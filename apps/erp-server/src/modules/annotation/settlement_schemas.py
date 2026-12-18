import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from ninja import Schema
from pydantic import BeforeValidator, Field

from erp_server.business import PositiveId, StrictSchema
from modules.iam.types import FinanceFieldAccessMap

from .cash_schemas import MAX_BUSINESS_MONEY, CashAmount

_POSITIVE_MONEY_RE = re.compile(r"^(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?$")
_POSITIVE_MEASURE_RE = re.compile(r"^(?:0|[1-9]\d{0,13})(?:\.\d{1,4})?$")


def settlement_money(value):
    if isinstance(value, (float, bool)) or not isinstance(value, (str, int, Decimal)):
        raise ValueError("金额必须是十进制字符串")
    if isinstance(value, str):
        text = value.strip()
        if not _POSITIVE_MONEY_RE.fullmatch(text):
            raise ValueError("金额格式无效，不支持前导零且最多 12 位整数和 2 位小数")
        value = text
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("金额无效") from exc
    if not amount.is_finite() or amount <= 0 or amount > MAX_BUSINESS_MONEY:
        raise ValueError("金额必须大于零且不超过业务上限（999999999999.99）")
    if amount.as_tuple().exponent < -2:
        raise ValueError("金额最多两位小数")
    return amount.quantize(Decimal("0.01"))


def invoice_positive_measure(value):
    if isinstance(value, (float, bool)) or not isinstance(value, (str, int, Decimal)):
        raise ValueError("数值必须是十进制字符串")
    if isinstance(value, str):
        text = value.strip()
        if not _POSITIVE_MEASURE_RE.fullmatch(text):
            raise ValueError("数值格式无效，须大于 0，不支持前导零，最多 14 位整数和 4 位小数")
        value = text
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("数值无效") from exc
    if not number.is_finite() or number <= 0 or number >= Decimal("100000000000000"):
        raise ValueError("数值必须大于零且不超过 14 位整数")
    if number.as_tuple().exponent < -4:
        raise ValueError("数值最多四位小数")
    return number


SettlementMoney = Annotated[Decimal, BeforeValidator(settlement_money)]
InvoiceMeasure = Annotated[
    Decimal,
    BeforeValidator(invoice_positive_measure),
    Field(gt=0, max_digits=18, decimal_places=4, allow_inf_nan=False),
]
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
    evidence_url: str = Field(default_factory=str, max_length=2000)
    idempotency_key: SettlementText
    allocations: list[SettlementInvoiceLine] = Field(min_length=1, max_length=100)
    invoice_file_id: PositiveId
    invoice_type: str = Field(default_factory=str, max_length=32)
    invoice_serial_number: str = Field(default_factory=str, max_length=128)
    quantity: InvoiceMeasure | None = None
    unit_price: InvoiceMeasure | None = None
    is_tax_inclusive: bool | None = None
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)


class SettlementGroupInvoiceCreate(StrictSchema):
    group_id: PositiveId
    invoice_no: SettlementText
    issued_on: date
    amount: SettlementMoney
    evidence_url: str = Field(default_factory=str, max_length=2000)
    idempotency_key: SettlementText
    allocations: list[SettlementGroupInvoiceLine] = Field(min_length=1, max_length=100)
    invoice_file_id: PositiveId
    invoice_type: str = Field(default_factory=str, max_length=32)
    invoice_serial_number: str = Field(default_factory=str, max_length=128)
    quantity: InvoiceMeasure | None = None
    unit_price: InvoiceMeasure | None = None
    is_tax_inclusive: bool | None = None
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)


class BillingApplicationInvoiceCreate(StrictSchema):
    application_id: PositiveId
    version: PositiveId
    invoice_no: SettlementText
    issued_on: date
    invoice_file_id: PositiveId
    idempotency_key: SettlementText
    invoice_type: str = Field(default_factory=str, max_length=32)
    invoice_serial_number: str = Field(default_factory=str, max_length=128)
    quantity: InvoiceMeasure | None = None
    unit_price: InvoiceMeasure | None = None
    is_tax_inclusive: bool | None = None
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)


class SettlementReceiptCreate(StrictSchema):
    bank_account_id: int | None = Field(default=None, gt=0)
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
    cash_entry_id: PositiveId | None = None
    cash_entry_version: PositiveId | None = None
    confirm_new_income: bool = False
    bank_account_id: int | None = Field(default=None, gt=0)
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
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    project_id: int | None = None
    project_name: str | None = None
    id: int
    batch_id: int | None = None
    batch_title: str | None = None
    amount: str | None = None
    due_date: date | None = None
    receivable_id: int | None = None
    project_code: str | None = None
    acceptance_no: str | None = None
    ocr_remark: str | None = None
    pm_name: str | None = None
    previous_pm_name: str | None = None
    mentor_pm_name: str | None = None
    parent_project_name: str | None = None
    project_started_on: date | None = None
    project_ended_on: date | None = None
    is_final: bool | None = None
    period_start: date | None = None
    period_end: date | None = None
    approved_at: datetime | None = None
    quantity_description: str | None = None
    evidence_file_id: int | None = None
    acceptance_file_id: int | None = None
    acceptance_url: str | None = None
    received_amount: str | None = None
    outstanding_amount: str | None = None
    customer_full_name: str | None = None
    taxpayer_id: str | None = None
    invoice_project_name: str | None = None
    tax_classification_code: str | None = None


class SettlementReceiptLineOut(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    id: int
    receivable_id: int | None = None
    batch_title: str | None = None
    invoice_no: str | None = None
    amount: str | None = None
    status: str | None = None
    version: int
    can_reverse: bool
    reason: str | None = None
    evidence_url: str | None = None


class SettlementDocumentOut(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    id: int
    project_id: int | None = None
    project_name: str | None = None
    currency: Literal["CNY"] | None = None
    amount: str | None = None
    status: str | None = None
    version: int
    evidence_url: str | None = None
    reason: str | None = None
    reversal_evidence_url: str | None = None
    can_reverse: bool


class SettlementInvoiceOut(SettlementDocumentOut):
    billing_application_id: int | None = None
    company_id: int | None = None
    company_snapshot: dict = Field(default_factory=dict)
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    project_id: int | None = None
    group_id: int | None = None
    invoice_no: str | None = None
    issued_on: date | None = None
    invoice_file_id: int | None = None
    invoice_file_name: str | None = None
    invoice_type: str | None = None
    invoice_serial_number: str | None = None
    quantity: str | None = None
    unit_price: str | None = None
    unit_price_source: str | None = None
    is_tax_inclusive: bool | None = None
    tax_rate: str | None = None
    net_amount: str | None = None
    tax_amount: str | None = None
    confirmed_at: datetime | None = None
    confirmed_by_name: str | None = None
    can_view_receipts: bool = False
    received_amount: str | None = None
    outstanding_amount: str | None = None
    receipt_status: str | None = None
    allocations: list[SettlementInvoiceLineOut]
    can_record_receipt: bool = False


class SettlementReceiptOut(SettlementDocumentOut):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    cash_entry_id: int | None = None
    cash_amount: str | None = None
    source_kind: str | None = None
    reference: str | None = None
    received_on: date | None = None
    unallocated_amount: str | None = None
    can_allocate: bool
    allocations: list[SettlementReceiptLineOut]


class SettlementReceivableOut(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    id: int
    project_id: int | None = None
    project_name: str | None = None
    batch_id: int | None = None
    batch_title: str | None = None
    invoice_id: int | None = None
    invoice_no: str | None = None
    currency: Literal["CNY"] | None = None
    amount: str | None = None
    due_date: date | None = None
    received_amount: str | None = None
    outstanding_amount: str | None = None
    overdue_amount: str | None = None
    is_overdue: bool | None = None


class SettlementInvoicePage(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    count: int
    items: list[SettlementInvoiceOut]


class SettlementReceiptPage(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    count: int
    items: list[SettlementReceiptOut]


class SettlementReceivablePage(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    count: int
    items: list[SettlementReceivableOut]


class SettlementReceiptSummary(Schema):
    """Null means no visible project's amount is readable; partial means some were left out."""

    month_received_amount: str | None
    partial: bool
    as_of: date


class SettlementReceivableSummary(Schema):
    """Null means no visible project's amount is readable; partial means some were left out."""

    outstanding_amount: str | None
    overdue_amount: str | None
    partial: bool
    as_of: date


class SettlementInvoiceSummary(Schema):
    """Null means no visible project's amount is readable; partial means some were left out."""

    pending_amount: str | None
    month_issued_amount: str | None
    month_reversed_amount: str | None
    partial: bool
    as_of: date


class SettlementAgingBucket(Schema):
    """Days past due: ``current`` is not yet due (or has no due date), then 1-30 ... 90+."""

    key: Literal["current", "1_30", "31_60", "61_90", "over_90"]
    amount: str | None


class SettlementReceivableAging(Schema):
    """The outstanding total by days past due; null and partial work as in the summaries."""

    buckets: list[SettlementAgingBucket]
    partial: bool
    as_of: date


class SettlementBillingMonth(Schema):
    """``YYYY-MM``; a series is null when it is not listable or no amount is readable."""

    month: str
    issued_amount: str | None
    received_amount: str | None


class SettlementBillingTrend(Schema):
    """Issued invoices against posted bank receipts for the last twelve months."""

    months: list[SettlementBillingMonth]
    partial: bool
    as_of: date


class SettlementInvoiceOption(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    id: int
    sequence: int | None = None
    title: str | None = None
    available_amount: str | None = None


class SettlementInvoiceOptions(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    count: int
    items: list[SettlementInvoiceOption]


class SettlementAllocationOption(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    id: int
    label: str | None = None
    outstanding_amount: str | None = None


class SettlementAllocationOptions(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    count: int
    items: list[SettlementAllocationOption]
