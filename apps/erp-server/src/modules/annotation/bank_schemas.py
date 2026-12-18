"""Finite CNY bank DTOs."""

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from ninja import Schema
from pydantic import BeforeValidator, Field, field_validator

from erp_server.business import StrictSchema
from modules.iam.types import FinanceFieldAccessMap

from .cash_schemas import MAX_BUSINESS_MONEY, cash_money

_ACCOUNT_NUMBER_RE = re.compile(r"^[0-9A-Za-z-]{4,64}$")

BankMoney = Annotated[
    Decimal,
    BeforeValidator(cash_money),
    Field(
        ge=-MAX_BUSINESS_MONEY,
        le=MAX_BUSINESS_MONEY,
        max_digits=14,
        decimal_places=2,
        allow_inf_nan=False,
    ),
]


def _validate_account_number(value: str) -> str:
    stripped = value.strip()
    if not _ACCOUNT_NUMBER_RE.fullmatch(stripped):
        raise ValueError("银行账号仅支持 4–64 位字母、数字或连字符")
    return stripped


class BankInput(StrictSchema):
    name: str = Field(min_length=1, max_length=200)
    is_active: bool = True


class BankPatch(StrictSchema):
    version: int = Field(gt=0)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    is_active: bool | None = None


class BankOut(Schema):
    id: int
    name: str | None = None
    is_active: bool | None = None
    version: int
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)


class BankPage(Schema):
    items: list[BankOut]
    count: int
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)


class BankAccountInput(StrictSchema):
    company_id: int | None = Field(default=None, gt=0)
    bank_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=200)
    holder_name: str = Field(min_length=1, max_length=200)
    branch_name: str = Field(default="", max_length=300)
    account_number: str = Field(min_length=4, max_length=64)
    currency: Literal["CNY"] = "CNY"

    @field_validator("account_number")
    @classmethod
    def valid_account_number(cls, value: str) -> str:
        return _validate_account_number(value)


class BankAccountPatch(StrictSchema):
    company_id: int | None = Field(default=None, gt=0)
    version: int = Field(gt=0)
    bank_id: int | None = Field(default=None, gt=0)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    holder_name: str | None = Field(default=None, min_length=1, max_length=200)
    branch_name: str | None = Field(default=None, max_length=300)
    account_number: str | None = Field(default=None, min_length=4, max_length=64)
    currency: Literal["CNY"] | None = None
    status: Literal["ACTIVE", "DISABLED", "CLOSED"] | None = None

    @field_validator("account_number")
    @classmethod
    def valid_account_number(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_account_number(value)


class BankAccountOut(Schema):
    company_id: int | None = None
    company_name: str | None = None
    id: int
    bank_id: int | None = None
    bank_name: str | None = None
    name: str | None = None
    holder_name: str | None = None
    branch_name: str | None = None
    account_number: str | None = None
    currency: str | None = None
    status: str | None = None
    version: int
    opening_date: date | None = None
    opening_amount: str | None = None
    opening_version: int
    actual_balance: str | None = None
    as_of_date: date | None = None
    difference: str | None = None
    is_stale: bool | None = None
    latest_reconciled_at: datetime | None = None
    current_balance: str | None = None
    period_opening: str | None = None
    period_income: str | None = None
    period_expense: str | None = None
    period_closing: str | None = None
    readiness: str | None = None
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    can_manage: bool = False
    can_open: bool = False
    can_reconcile: bool = False


class BankCompanyOption(Schema):
    id: int
    name: str


class BankAccountPage(Schema):
    company_options: list[BankCompanyOption] = Field(default_factory=list)
    items: list[BankAccountOut]
    count: int
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)


class BankOpeningInput(StrictSchema):
    opening_date: date
    opening_amount: BankMoney
    reason: str = Field(min_length=1, max_length=1000)
    evidence_reference: str = Field(min_length=1, max_length=1000)
    version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=1, max_length=128)


class BankSummaryOut(Schema):
    id: int
    bank_id: int | None = None
    bank_name: str | None = None
    account_count: int | None = None
    opening_amount: str | None = None
    current_balance: str | None = None
    period_opening: str | None = None
    period_income: str | None = None
    period_expense: str | None = None
    period_closing: str | None = None
    readiness: str | None = None
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)


class BankBalancesOut(Schema):
    items: list[BankAccountOut]
    banks: list[BankSummaryOut]
    total_balance: str | None = None
    period_income: str | None = None
    period_expense: str | None = None
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)


class BankOpeningOut(Schema):
    id: int
    version: int
    opening_date: date | None = None
    opening_amount: str | None = None
    reason: str | None = None
    evidence_reference: str | None = None
    created_at: datetime
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)


class BankOpeningPage(Schema):
    items: list[BankOpeningOut]
    count: int


class BankReconciliationInput(StrictSchema):
    as_of_date: date
    actual_balance: BankMoney
    reason: str = Field(min_length=1, max_length=1000)
    evidence_reference: str = Field(min_length=1, max_length=1000)
    version: int = Field(gt=0)
    idempotency_key: str = Field(min_length=1, max_length=128)


class BankReconciliationOut(Schema):
    id: int
    account_id: int
    as_of_date: date | None = None
    actual_balance: str | None = None
    system_balance: str | None = None
    difference: str | None = None
    reason: str | None = None
    evidence_reference: str | None = None
    is_stale: bool
    created_at: datetime
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)


class BankReconciliationPage(Schema):
    items: list[BankReconciliationOut]
    count: int


class BankAttributionInput(StrictSchema):
    account_id: int = Field(gt=0)
    version: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=1000)
    idempotency_key: str = Field(min_length=1, max_length=128)


class BankTransferInput(StrictSchema):
    outgoing_entry_id: int = Field(gt=0)
    incoming_entry_id: int = Field(gt=0)
    outgoing_version: int = Field(gt=0)
    incoming_version: int = Field(gt=0)
    idempotency_key: str = Field(min_length=1, max_length=128)


class BankCancelInput(StrictSchema):
    version: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=1000)
    idempotency_key: str = Field(min_length=1, max_length=128)


class BankTransferOut(Schema):
    id: int
    version: int
    status: str
    outgoing_entry_id: int
    incoming_entry_id: int


class BankTransferCandidate(Schema):
    outgoing_entry_id: int
    incoming_entry_id: int
    outgoing_version: int
    incoming_version: int
    outgoing_account_label: str | None = None
    incoming_account_label: str | None = None
    amount: str | None = None
    outgoing_date: date | None = None
    incoming_date: date | None = None


class BankTransferIntentInput(StrictSchema):
    entry_id: int = Field(gt=0)
    target_account_id: int = Field(gt=0)
    entry_version: int = Field(gt=0)
    idempotency_key: str = Field(min_length=1, max_length=128)


class BankTransferEntry(Schema):
    entry_id: int
    entry_version: int
    account_id: int
    account_label: str | None = None
    amount: str | None = None
    direction: Literal["INCOME", "EXPENSE"]
    business_date: date | None = None


class BankTransferIntentOut(BankTransferEntry):
    id: int
    version: int
    status: str
    target_account_id: int
    target_account_label: str | None = None
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)


class BankTransferPage(Schema):
    items: list[BankTransferCandidate]
    count: int
    transfers: list[BankTransferOut] = Field(default_factory=list)
    intents: list[BankTransferIntentOut] = Field(default_factory=list)
    entries: list[BankTransferEntry] = Field(default_factory=list)
    entries_count: int = 0
    intents_count: int = 0
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
