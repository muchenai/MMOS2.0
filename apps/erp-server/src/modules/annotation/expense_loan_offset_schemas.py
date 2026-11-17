from datetime import datetime
from uuid import UUID

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema

from .cash_schemas import CashAmount


class ExpenseLoanOffsetLine(StrictSchema):
    loan_allocation_id: UUID
    amount: CashAmount = Field(gt=0)


class ExpenseLoanOffsetCreate(StrictSchema):
    idempotency_key: str = Field(min_length=1, max_length=128)
    lines: list[ExpenseLoanOffsetLine] = Field(min_length=1, max_length=100)


class ExpenseLoanOffsetReverse(StrictSchema):
    idempotency_key: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=1000)


class ExpenseLoanOffsetItem(Schema):
    id: int
    loan_allocation_id: UUID
    loan_approval_id: int
    amount: str
    created_at: datetime
    reversed_at: datetime | None
    reversal_reason: str


class ExpenseLoanOffsetDetail(Schema):
    expense_id: int
    approved_amount: str | None
    paid_amount: str
    offset_amount: str
    unsettled_amount: str | None
    currency: str
    can_create: bool
    can_reverse: bool
    blocked_reason: str
    items: list[ExpenseLoanOffsetItem]


class ExpenseLoanCandidate(Schema):
    loan_allocation_id: UUID
    loan_approval_id: int
    label: str
    disbursed_amount: str
    repaid_amount: str
    offset_amount: str
    outstanding_amount: str
    currency: str


class ExpenseLoanCandidatePage(Schema):
    total: int
    items: list[ExpenseLoanCandidate]
