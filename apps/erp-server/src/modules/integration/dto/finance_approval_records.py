"""Finance-only list/detail/retry contracts; no source-fact write DTO."""

from datetime import datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema

ApprovalType = Literal["PROJECT_PAYMENT", "EXPENSE_CLAIM", "CORPORATE_PAYMENT", "LOAN_REQUEST"]


class FinanceApprovalQuery(StrictSchema):
    approval_type: ApprovalType | None = None
    q: str = Field(default="", max_length=200)
    read_status: Literal["PENDING", "READ", "FAILED"] | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class FinanceApprovalRetryInput(StrictSchema):
    version: int = Field(gt=0, strict=True)
    idempotency_key: str = Field(min_length=1, max_length=128)


class FinanceApprovalReadJobOut(Schema):
    id: int
    record_id: int
    generation: int
    state: str
    trigger: str
    attempt_count: int
    error_code: str
    event_status: str
    created_at: datetime
    last_attempt_at: datetime | None
    next_attempt_at: datetime | None
    completed_at: datetime | None


class FinanceApprovalAttachmentOut(Schema):
    download_path: str | None = None
    name: str = ""
    source_reference: str = ""
    source_field_id: str = ""
    status: str = "UNAVAILABLE"
    reason: str = "来源附件尚未获取，保留引用供核对"


class FinanceApprovalRecordOut(Schema):
    serial_number: str | None = None
    reason: str | None = None
    requested_amount: str | None = None
    id: int
    version: int
    approval_type: ApprovalType
    source_approval_code: str
    source_instance_code: str
    source_bound: bool
    conclusion: str
    approved_amount: str | None
    currency: str
    project_code: str
    project_name: str
    project_match: str
    match_reason: str
    invoice_number: str
    invoice_confirmed: bool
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
    cost_status: None = None


class FinanceApprovalConnectionOut(Schema):
    state: Literal["NOT_CONFIGURED", "UNVERIFIED", "READ_SUCCEEDED", "READ_FAILED"]
    reason: str


class FinanceApprovalPage(Schema):
    count: int
    summary: dict[str, int]
    items: list[FinanceApprovalRecordOut]
    connection: FinanceApprovalConnectionOut


class FinanceApprovalDetailOut(FinanceApprovalRecordOut):
    application: dict
    attachments: list[FinanceApprovalAttachmentOut]
    jobs: list[FinanceApprovalReadJobOut]
