"""Explicit import commands and privacy-aware projections."""

from datetime import datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema
from modules.iam.types import FinanceFieldAccessMap


class BankImportDecision(StrictSchema):
    confirmed_system_balance: str | None = Field(default=None, max_length=32)
    row_id: int = Field(gt=0)
    action: Literal["POST", "MATCH", "SKIP"]
    entry_id: int | None = Field(default=None, gt=0)
    reason: str = Field(default="", max_length=1000)


class BankImportConfirm(StrictSchema):
    review_only: bool = Field(default_factory=lambda: False)
    version: int = Field(gt=0)
    idempotency_key: str = Field(min_length=1, max_length=128)
    decisions: list[BankImportDecision] = Field(min_length=1, max_length=30000)


class BankImportCancel(StrictSchema):
    version: int = Field(gt=0)
    idempotency_key: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=1000)


class BankImportRowOut(Schema):
    has_time: bool | None = None
    system_balance: str | None = None
    balance_difference: str | None = None
    id: int
    row_number: int
    transaction_at: datetime | None
    income: str | None
    expense: str | None
    bank_balance: str | None
    counterparty_name: str | None
    counterparty_account: str | None
    summary: str | None
    bank_reference: str | None
    status: str
    message: str
    candidate_entry_ids: list[int]
    entry_id: int | None
    decision_reason: str | None = None


class BankImportCapabilities(Schema):
    can_confirm: bool
    can_post: bool
    can_match: bool
    can_cancel: bool
    can_download: bool


class BankImportOut(Schema):
    id: int
    version: int
    status: str
    account_id: int
    opening_confirmed: bool
    can_open: bool = False
    bank_name: str | None
    original_name: str | None
    format: str
    source_count: int
    income: str | None
    expense: str | None
    warnings: list[str]
    completeness_pending: bool
    created_at: datetime
    confirmed_at: datetime | None
    cancelled_at: datetime | None
    rows: list[BankImportRowOut]
    field_access: FinanceFieldAccessMap
    capabilities: BankImportCapabilities


class BankImportPage(Schema):
    items: list[BankImportOut]
    count: int
