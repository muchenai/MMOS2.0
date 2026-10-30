"""Cash inputs enforce currency precision; outputs transmit decimal strings."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from ninja import Schema
from pydantic import BeforeValidator, Field, model_validator

from erp_server.business import StrictSchema


def cash_money(value):
    if isinstance(value, (bool, float)) or not isinstance(value, (str, int, Decimal)):
        raise ValueError("金额必须是十进制字符串")
    return value


CashAmount = Annotated[
    Decimal,
    BeforeValidator(cash_money),
    Field(ge=0, max_digits=18, decimal_places=2, allow_inf_nan=False),
]
Version = Annotated[int, Field(gt=0)]


class CashAllocationInput(StrictSchema):
    id: UUID | None = None
    category: str = Field(default="", max_length=200)
    object_key: str = Field(default="", max_length=300)
    amount: CashAmount
    receivable_id: int | None = Field(default=None, gt=0)
    finance_approval_id: int | None = Field(default=None, gt=0)


class CashEntryCreate(StrictSchema):
    business_date: date
    payer: str = Field(default="", max_length=200)
    summary: str = Field(min_length=1, max_length=1000)
    income: CashAmount = Decimal("0.00")
    expense: CashAmount = Decimal("0.00")
    is_opening: bool = False
    remarks: str = Field(default="", max_length=10000)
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
        if not self.allocations:
            raise ValueError("首次登记至少关联一条有效业务")
        if not self.idempotency_key.strip():
            raise ValueError("请求标识不能为空")
        return self


class CashAllocationAppend(StrictSchema):
    version: Version
    idempotency_key: str = Field(min_length=1, max_length=128)
    allocations: list[CashAllocationInput] = Field(min_length=1, max_length=200)


class CashTargetOut(Schema):
    id: int
    kind: Literal["RECEIVABLE", "FINANCE_APPROVAL"]
    label: str
    project_name: str = ""
    invoice_id: int | None = None
    invoice_no: str = ""
    currency: str = "CNY"
    available_amount: str | None = None
    approval_type: str = ""


class CashTargetPage(Schema):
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
    kind: Literal["INVOICE", "FINANCE_APPROVAL"]
    label: str
    detail_path: str
    project_name: str = ""
    project_code: str = ""
    acceptance_no: str = ""
    approval_type: str = ""


class CashAllocationOut(Schema):
    id: str
    category: str
    object_key: str
    amount: str
    receivable_id: int | None = None
    finance_approval_id: int | None = None
    business: CashAllocationBusinessOut | None = None


class CashSnapshot(Schema):
    id: int
    version: int
    business_date: date
    payer: str
    summary: str
    income: str
    expense: str
    is_opening: bool
    remarks: str
    status: Literal["ACTIVE", "VOIDED"]
    allocations: list[CashAllocationOut]


class CashRevisionOut(Schema):
    version: int
    actor_id: int
    action: str
    reason: str
    created_at: datetime
    snapshot: CashSnapshot


class CashEntryOut(CashSnapshot):
    source_kind: str = "LEGACY"
    created_at: datetime
    updated_at: datetime
    allocation_status: str
    selected_category_amount: str | None = None
    history: list[CashRevisionOut] = Field(default_factory=list)
    allocated_amount: str = "0.00"
    unallocated_amount: str = "0.00"
    balance: str | None = None
    balance_status: str = "OPENING_UNCONFIRMED"


class CashEntryPage(Schema):
    items: list[CashEntryOut]
    total: int


class CashTrendPoint(Schema):
    period: str
    income: str
    expense: str
    net: str


class CashCategory(Schema):
    category: str
    amount: str


class CashPayer(Schema):
    payer: str
    label: str
    amount: str


class CashExclusion(Schema):
    id: int
    reason: str


class CashOverviewOut(Schema):
    income: str
    expense: str
    net: str
    count: int
    coverage: str
    trend: list[CashTrendPoint]
    composition: list[CashCategory]
    payers: list[CashPayer]
    exclusions: list[CashExclusion]
    computed_at: datetime
    source_note: str
