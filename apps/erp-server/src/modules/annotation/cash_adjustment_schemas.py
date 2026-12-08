from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from ninja import Schema
from pydantic import BeforeValidator, Field

from erp_server.business import StrictSchema
from modules.iam.types import FinanceFieldAccessMap

from .cash_balance_schemas import Text
from .cash_schemas import MAX_BUSINESS_MONEY, CashAmount, CashEntryCreate, Version, cash_money


class CashCorrectionInput(StrictSchema):
    version: Version
    reason: Text
    evidence_reference: Text
    idempotency_key: str = Field(min_length=1, max_length=128)
    replacement: CashEntryCreate | None = None


class CashReturnAllocationInput(StrictSchema):
    original_allocation_id: UUID
    amount: CashAmount


class CashRefundInput(StrictSchema):
    bank_account_id: int | None = Field(default=None, gt=0)
    return_allocations: list[CashReturnAllocationInput] = Field(
        default_factory=list, max_length=200
    )
    version: Version
    kind: Literal["REFUND", "LOAN_REPAYMENT"]
    business_date: date
    amount: CashAmount
    summary: Text
    reason: Text
    evidence_reference: Text
    idempotency_key: str = Field(min_length=1, max_length=128)


class CashReviewPreviewInput(StrictSchema):
    version: Version
    decision: Literal["POSTED", "EXCLUDED"]
    reason: Text
    evidence_reference: Text


class CashReviewPreviewOut(CashReviewPreviewInput):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    preview_token: str
    impact: str
    detected_source_effects: list[str]


class CashReconciliationInput(StrictSchema):
    as_of_date: date
    actual_balance: Annotated[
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
    reason: Text
    evidence_reference: Text
    idempotency_key: str = Field(min_length=1, max_length=128)


class CashReconciliationOut(Schema):
    id: int
    as_of_date: date | None = None
    actual_balance: str | None = None
    system_balance: str | None = None
    difference: str | None = None
    reason: str | None = None
    evidence_reference: str | None = None
    actor_name: str | None = None
    created_at: datetime
    book_version: int
    current_book_version: int
    is_stale: bool
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)


class CashReconciliationPage(Schema):
    items: list[CashReconciliationOut]
    total: int
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
