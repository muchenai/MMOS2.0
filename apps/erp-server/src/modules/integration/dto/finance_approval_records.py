"""Finance-only list/detail/retry contracts; no source-fact write DTO."""

from datetime import date, datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema
from modules.iam.finance_schemas import FinanceFieldAccessMap

ApprovalType = Literal["PROJECT_PAYMENT", "EXPENSE_CLAIM", "CORPORATE_PAYMENT", "LOAN_REQUEST"]


class FinanceApprovalQuery(StrictSchema):
    approval_type: ApprovalType | None = None
    q: str = Field(default="", max_length=200)
    read_status: Literal["PENDING", "READ", "FAILED"] | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class FinanceApprovalSummaryQuery(StrictSchema):
    approval_type: ApprovalType | None = None


class FinanceApprovalPaymentSummary(Schema):
    """Null means a field the figure is built from is not fully readable."""

    unpaid_amount: str | None
    unpaid_count: int | None
    paid_amount: str | None
    as_of: date


class FinanceApprovalRetryInput(StrictSchema):
    version: int = Field(gt=0, strict=True)
    idempotency_key: str = Field(min_length=1, max_length=128)


class FinanceApprovalReadJobOut(Schema):
    field_access: FinanceFieldAccessMap
    id: int
    record_id: int
    generation: int
    state: str
    trigger: str
    attempt_count: int
    error_code: str
    event_status: str | None
    created_at: datetime
    last_attempt_at: datetime | None
    next_attempt_at: datetime | None
    completed_at: datetime | None


class FinanceApprovalAttachmentOut(Schema):
    field_access: FinanceFieldAccessMap
    download_path: str | None = None
    name: str = ""
    source_reference: str = ""
    source_field_id: str = ""
    status: str = "UNAVAILABLE"
    reason: str = "来源附件尚未获取，保留引用供核对"


class FinanceApprovalRecordOut(Schema):
    field_access: FinanceFieldAccessMap
    serial_number: str | None = None
    reason: str | None = None
    requested_amount: str | None = None
    id: int
    version: int
    approval_type: ApprovalType | None
    source_approval_code: str | None
    source_instance_code: str | None
    source_bound: bool | None
    conclusion: str | None
    approved_amount: str | None
    currency: str | None
    project_code: str | None
    project_name: str | None
    project_match: str | None
    match_reason: str | None
    invoice_number: str | None
    invoice_confirmed: bool | None
    read_status: str
    read_at: datetime | None
    last_attempt_at: datetime | None
    last_success_at: datetime | None
    failure_reason: str
    can_retry: bool
    created_at: datetime
    updated_at: datetime
    paid_amount: str | None = None
    unpaid_amount: str | None = None
    payment_difference: str | None = None
    payment_status: str | None = None
    offset_amount: str | None = None
    net_paid_amount: str | None = None
    repaid_amount: str | None = None
    outstanding_amount: str | None = None
    settlement_conflict: bool | None = None
    cost_status: str | None = None


class FinanceApprovalConnectionOut(Schema):
    state: Literal["NOT_CONFIGURED", "UNVERIFIED", "READ_SUCCEEDED", "READ_FAILED"]
    reason: str


class FinanceApprovalPage(Schema):
    field_access: FinanceFieldAccessMap
    count: int
    summary: dict[str, int]
    items: list[FinanceApprovalRecordOut]
    connection: FinanceApprovalConnectionOut


class FinanceApprovalPaymentDetail(Schema):
    field_access: FinanceFieldAccessMap
    source_line_no: int | None
    project_name: str | None
    project_code: str | None
    reason: str | None
    amount: str | None


class FinanceApprovalApplication(Schema):
    field_access: FinanceFieldAccessMap
    serial_number: str | None
    reason: str | None
    requested_amount: str | None
    source_status: str | None
    reverted: bool | None
    payment_date: str | None
    payment_details: list[FinanceApprovalPaymentDetail]
    source_fields_status: Literal["unavailable"]


class FinanceApprovalDetailOut(FinanceApprovalRecordOut):
    application: FinanceApprovalApplication
    attachments: list[FinanceApprovalAttachmentOut]
    jobs: list[FinanceApprovalReadJobOut]
