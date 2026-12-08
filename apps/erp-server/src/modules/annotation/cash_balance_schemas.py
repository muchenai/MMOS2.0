"""Finite company-balance contract. Money remains decimal text on output."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from ninja import Schema
from pydantic import BeforeValidator, ConfigDict, Field, StringConstraints

from modules.iam.types import FinanceFieldAccessMap

from .cash_schemas import MAX_BUSINESS_MONEY, cash_money

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class CashOpeningPreviewInput(Schema):
    model_config = ConfigDict(extra="forbid")
    opening_date: date
    opening_amount: Annotated[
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
    reason: str = Field(default="", max_length=1000)
    evidence_reference: Text
    version: int = Field(ge=0, strict=True)


class CashOpeningConfirmInput(Schema):
    model_config = ConfigDict(extra="forbid")
    preview_token: str = Field(min_length=1, max_length=10000)
    idempotency_key: str = Field(min_length=1, max_length=128)


class CashBalanceTrendPoint(Schema):
    date: date
    balance: str | None = None


class CashBalanceOut(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    version: int
    opening_version: int
    opening_date: date | None = None
    opening_amount: str | None = None
    currency: str | None = None
    current_balance: str | None = None
    period_opening: str | None = None
    period_income: str | None = None
    period_expense: str | None = None
    period_closing: str | None = None
    readiness: str | None = None
    pending_count: int | None = None
    date_from: date | None = None
    date_to: date | None = None
    trend: list[CashBalanceTrendPoint] = Field(default_factory=list)
    trend_truncated: bool = False
    can_reconcile_balance: bool = False
    can_review_history: bool = False
    can_view_reconciliations: bool = False
    can_confirm_opening: bool = False
    can_correct_opening: bool = False


class CashOpeningPreviewOut(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    preview_token: str
    version: int
    opening_date: date
    opening_amount: str
    reason: str
    evidence_reference: str
    source_count: int
    source_income: str
    source_expense: str
    pending_count: int


class CashOpeningHistoryItem(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    id: int
    version: int
    book_version: int
    actor_id: int | None = None
    actor_name: str | None = None
    created_at: datetime
    opening_date: date | None = None
    opening_amount: str | None = None
    reason: str | None = None
    evidence_reference: str | None = None


class CashOpeningHistoryPage(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    items: list[CashOpeningHistoryItem]
    total: int
