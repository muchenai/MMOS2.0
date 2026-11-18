from datetime import date, datetime

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema
from modules.integration.dto.finance_approval_records import (
    FinanceApprovalAttachmentOut,
    FinanceApprovalConnectionOut,
    FinanceApprovalDetailOut,
)


class SettlementParseIssue(Schema):
    row_number: int | None
    column: str | None
    code: str


class SettlementProcessing(Schema):
    id: int
    occurrence_key: str
    attachment_name: str | None
    attachment_ordinal: int | None
    sheet_name: str
    archive_status: str
    archive_error_code: str
    parse_status: str
    parse_error_code: str
    match_status: str
    match_error_code: str
    detail_total: str | None
    issues: list[SettlementParseIssue]


class SettlementPayment(Schema):
    id: str
    entry_id: int
    date: date | None
    account: str | None
    summary: str | None
    amount: str
    active: bool
    effective: bool


class SettlementPaymentHistory(Schema):
    id: str
    entry_id: int
    date: str | None
    account: str | None
    summary: str | None
    amount: str | None
    actor: str | None
    created_at: datetime
    action: str


class SettlementHistory(Schema):
    id: int
    line_id: int
    actor: str | None
    created_at: datetime
    subject_id: int
    subject_code: str
    confirmation_available: bool


class SettlementAttachmentOut(FinanceApprovalAttachmentOut):
    occurrence_key: str
    ordinal: int
    attachment_index: int


class SettlementRecordOut(FinanceApprovalDetailOut):
    attachments: list[SettlementAttachmentOut]
    can_link_payment: bool
    attachment_read_status: str | None


class PartTimeSettlementDetailOut(SettlementRecordOut):
    cost_error_code: str | None
    processing: list[SettlementProcessing]
    payments: list[SettlementPayment]
    history: list[SettlementHistory]
    payment_history: list[SettlementPaymentHistory]


class PartTimeSettlementPage(Schema):
    items: list[SettlementRecordOut]
    connection: FinanceApprovalConnectionOut | None = None
    total: int
    offset: int
    limit: int


class PartTimeSettlementLineOut(Schema):
    can_link: bool
    id: int
    version: int
    record_id: int
    project_name: str | None
    project_code: str | None
    serial_number: str | None
    attachment_occurrence: str
    attachment_name: str | None
    attachment_ordinal: int | None
    name: str
    remark_available: bool
    identity_mask: str
    amount: str | None
    subject_id: int | None
    subject_code: str | None
    association_status: str
    sheet_name: str
    row_number: int


class PartTimeSettlementLinePage(Schema):
    items: list[PartTimeSettlementLineOut]
    total: int
    offset: int
    limit: int


class SettlementIdentityOut(Schema):
    id: int
    identity_number: str


class SettlementConfirmationOut(Schema):
    id: int
    confirmation_result: str


class SettlementCandidate(Schema):
    id: int
    subject_code: str
    name: str


class SettlementLinkInput(StrictSchema):
    subject_id: int | None = Field(..., strict=True, gt=0)
    confirmed: bool
    confirmation_result: str = Field(min_length=1, max_length=1000)
    version: int = Field(gt=0, strict=True)
    idempotency_key: str = Field(min_length=1, max_length=128)


class SettlementLinkOut(Schema):
    id: int
    subject_id: int


class SettlementVersionInput(StrictSchema):
    version: int = Field(gt=0, strict=True)


class SettlementVersionOut(Schema):
    id: int
    version: int


class SettlementRefreshInput(StrictSchema):
    idempotency_key: str = Field(min_length=1, max_length=128)


class SettlementRefreshOut(Schema):
    id: int
    state: str
    scan_complete: bool
    scope: dict
    error_code: str
    discovered_count: int


class SettlementRemarkOut(Schema):
    id: int
    remark: str
