"""Cash inputs enforce currency precision; outputs transmit decimal strings."""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal
from uuid import UUID

from ninja import Schema
from pydantic import BeforeValidator, Field, model_validator

from erp_server.business import StrictSchema
from modules.iam.types import FinanceFieldAccessMap

MAX_BUSINESS_MONEY = Decimal("999999999999.99")
_SIGNED_MONEY_RE = re.compile(r"^-?(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?$")
_NEG_ZERO_RE = re.compile(r"^-0(?:\.0{1,2})?$")


def cash_money(value):
    if isinstance(value, (bool, float)) or not isinstance(value, (str, int, Decimal)):
        raise ValueError("金额必须是十进制字符串")
    if isinstance(value, str):
        text = value.strip()
        if _NEG_ZERO_RE.fullmatch(text):
            raise ValueError("不能输入负零，请输入 0")
        if not _SIGNED_MONEY_RE.fullmatch(text):
            raise ValueError("金额格式无效，不支持前导零且最多 12 位整数和 2 位小数")
        value = text
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("金额无效") from exc
    if not amount.is_finite():
        raise ValueError("金额无效")
    if amount == 0 and amount.is_signed():
        raise ValueError("不能输入负零，请输入 0")
    if amount.as_tuple().exponent < -2:
        raise ValueError("金额最多两位小数")
    if abs(amount) > MAX_BUSINESS_MONEY:
        raise ValueError("金额超出业务上限（最大 999999999999.99）")
    return amount


CashAmount = Annotated[
    Decimal,
    BeforeValidator(cash_money),
    Field(
        ge=0,
        le=MAX_BUSINESS_MONEY,
        max_digits=14,
        decimal_places=2,
        allow_inf_nan=False,
    ),
]
Version = Annotated[int, Field(gt=0)]


class CashAllocationInput(StrictSchema):
    id: UUID | None = None
    category: str = Field(default_factory=str, max_length=200)
    object_key: str = Field(default_factory=str, max_length=300)
    amount: CashAmount
    receivable_id: int | None = Field(default=None, gt=0)
    finance_approval_id: int | None = Field(default=None, gt=0)


CashPurpose = Literal[
    "BUSINESS",
    "SALARY",
    "BONUS",
    "SOCIAL_INSURANCE",
    "BANK_FEE",
    "INTEREST_INCOME",
    "OTHER_INCOME",
    "OTHER_EXPENSE",
    "EMPLOYEE_LOAN",
    "COMPANY_LOAN_RECEIVED",
    "COMPANY_LOAN_REPAID",
]


class CashEntryCreate(StrictSchema):
    bank_account_id: int | None = Field(default=None, gt=0)
    purpose: CashPurpose = Field(default_factory=lambda: "BUSINESS")
    evidence_reference: str = Field(default_factory=str, max_length=1000)
    transaction_reference: str = Field(default_factory=str, max_length=200)
    reference_scope: str = Field(default_factory=str, max_length=200)
    currency: Literal["CNY"] = Field(default_factory=lambda: "CNY")
    business_date: date
    payer: str = Field(default_factory=str, max_length=200)
    summary: str = Field(min_length=1, max_length=1000)
    income: CashAmount = Field(default_factory=lambda: Decimal("0.00"))
    expense: CashAmount = Field(default_factory=lambda: Decimal("0.00"))
    is_opening: bool = Field(default_factory=bool)
    remarks: str = Field(default_factory=str, max_length=10000)
    allocations: list[CashAllocationInput] = Field(default_factory=list, max_length=200)
    idempotency_key: str = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def single_direction(self):
        if bool(self.income) == bool(self.expense):
            raise ValueError("一笔流水必须且只能登记一项正数收入或支出")
        if not self.payer.strip() or not self.summary.strip():
            raise ValueError("收付款人和摘要不能为空")
        if self.is_opening:
            raise ValueError("期初资料待确认，不能人工登记期初记录")
        if self.purpose == "COMPANY_LOAN_REPAID":
            raise ValueError("借款归还必须选择原流水办理实际归还")
        if self.purpose == "BUSINESS" and not self.allocations:
            raise ValueError("首次登记至少关联一条有效业务")
        if self.purpose != "BUSINESS" and not self.evidence_reference.strip():
            raise ValueError("实际收付必须填写依据")
        incoming = {"INTEREST_INCOME", "OTHER_INCOME", "COMPANY_LOAN_RECEIVED"}
        if self.purpose != "BUSINESS" and bool(self.income) != (self.purpose in incoming):
            raise ValueError("资金用途与方向不一致")
        if bool(self.transaction_reference.strip()) != bool(self.reference_scope.strip()):
            raise ValueError("交易参考号与来源范围必须同时填写")
        if not self.idempotency_key.strip():
            raise ValueError("请求标识不能为空")
        return self


class CashAllocationAppend(StrictSchema):
    version: Version
    idempotency_key: str = Field(min_length=1, max_length=128)
    allocations: list[CashAllocationInput] = Field(min_length=1, max_length=200)


class CashAllocationUnlink(StrictSchema):
    version: Version
    idempotency_key: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def nonblank(self):
        if not self.reason.strip() or not self.idempotency_key.strip():
            raise ValueError("更正原因与请求标识不能为空")
        return self


class CashAllocationChange(CashAllocationUnlink):
    finance_approval_id: int = Field(gt=0)
    amount: CashAmount


class CashTargetOut(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    id: int
    kind: Literal["RECEIVABLE", "FINANCE_APPROVAL"]
    label: str | None = None
    project_name: str | None = None
    invoice_id: int | None = None
    invoice_no: str | None = None
    currency: str | None = None
    available_amount: str | None = None
    approval_type: str | None = None


class CashTargetPage(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    items: list[CashTargetOut]
    total: int


class CashEntryUpdate(StrictSchema):
    version: Version
    business_date: date | None = None
    payer: str | None = Field(default=None, max_length=200)
    summary: str | None = Field(default=None, min_length=1, max_length=1000)
    income: CashAmount | None = None
    expense: CashAmount | None = None
    is_opening: bool | None = None
    remarks: str | None = Field(default=None, max_length=10000)
    allocations: list[CashAllocationInput] | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def nonnull_patch(self):
        if any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("日记账字段不能设为 null")
        return self


class CashEntryVoid(StrictSchema):
    version: Version
    reason: str = Field(min_length=1, max_length=1000)


class CashAllocationBusinessOut(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    kind: Literal["INVOICE", "FINANCE_APPROVAL"]
    label: str | None = None
    detail_path: str | None = None
    project_name: str | None = None
    project_code: str | None = None
    acceptance_no: str | None = None
    approval_type: str | None = None


class CashAllocationOut(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    id: str
    category: str | None = None
    object_key: str | None = None
    amount: str | None = None
    receivable_id: int | None = None
    finance_approval_id: int | None = None
    business: CashAllocationBusinessOut | None = None


class CashSnapshot(Schema):
    legacy_funds_kind: str | None = None
    bank_import_batch_id: int | None = None
    bank_import_row_id: int | None = None
    bank_account_id: int | None = None
    account_label: str | None = None
    account_balance: str | None = None
    transfer_id: int | None = None
    transfer_status: str | None = None
    purpose: str | None = None
    evidence_reference: str | None = None
    transaction_reference: str | None = None
    reference_scope: str | None = None
    original_entry_id: int | None = None
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    id: int
    version: int
    business_date: date | None = None
    payer: str | None = None
    summary: str | None = None
    income: str | None = None
    expense: str | None = None
    is_opening: bool | None = None
    remarks: str | None = None
    status: Literal["ACTIVE", "VOIDED"] | None = None
    allocations: list[CashAllocationOut]


class CashRevisionOut(Schema):
    evidence_reference: str | None = None
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    version: int
    actor_id: int | None = None
    action: str
    reason: str | None = None
    created_at: datetime
    snapshot: CashSnapshot


class CashEntryOut(CashSnapshot):
    replacement_entry_id: int | None = None
    can_manage_transfer: bool = False
    can_correct: bool = False
    can_refund: bool = False
    can_repay: bool = False
    can_review_history: bool = False
    refundable_amount: str | None = None
    repayable_amount: str | None = None
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    source_kind: str | None = None
    created_at: datetime
    updated_at: datetime
    allocation_status: str | None = None
    selected_category_amount: str | None = None
    history: list[CashRevisionOut] = Field(default_factory=list)
    allocated_amount: str | None = None
    unallocated_amount: str | None = None
    balance: str | None = None
    balance_status: str | None = None
    balance_before: str | None = None
    inclusion_state: str | None = None
    recorded_actor: int | None = None
    recorded_actor_name: str | None = None


class CashEntryPage(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    items: list[CashEntryOut]
    total: int


class CashTrendPoint(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    period: str | None = None
    income: str | None = None
    expense: str | None = None
    net: str | None = None


class CashCategory(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    category: str | None = None
    amount: str | None = None


class CashPayer(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    payer: str | None = None
    label: str | None = None
    amount: str | None = None


class CashExclusion(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    id: int
    reason: str | None = None


class CashOverviewOut(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    income: str | None = None
    expense: str | None = None
    net: str | None = None
    count: int | None = None
    coverage: str | None = None
    trend: list[CashTrendPoint]
    composition: list[CashCategory]
    payers: list[CashPayer]
    exclusions: list[CashExclusion]
    computed_at: datetime | None = None
    source_note: str | None = None


class CashJournalSummary(Schema):
    """Null means a field the figure is computed from is not fully readable.

    The count is the journal list filtered to 待核对; the amounts are 未关联金额 summed
    over the entries the overview counts, split by direction.
    """

    pending_review_count: int | None
    unallocated_income_amount: str | None
    unallocated_expense_amount: str | None
    as_of: date
