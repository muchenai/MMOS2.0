from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from ninja import Schema
from pydantic import AwareDatetime, ConfigDict, Field, StringConstraints

from .approval_display import ApprovalHistoryProgress


class OutingDraft(Schema):
    model_config = ConfigDict(extra="forbid")

    outing_type: Literal["BUSINESS_OUTING"]
    unit: Literal["HOUR"]
    start_at: AwareDatetime
    end_at: AwareDatetime
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class OutingSubmit(OutingDraft):
    request_id: UUID


class OutingForm(Schema):
    start_at: datetime
    end_at: datetime
    duration_hours: str
    reason: str
    image_count: int


class OutingPreview(OutingForm):
    applicant: str


class OfficialOutingDraft(OutingDraft):
    approver_numbers: dict[
        Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,128}$")],
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)],
    ] = Field(default_factory=dict, max_length=20)


class OfficialOutingSubmit(OfficialOutingDraft):
    request_id: UUID
    preview_token: Annotated[str, StringConstraints(min_length=1, max_length=2048)]


class OutingApprovalNode(Schema):
    key: str
    name: str
    selected_name: str | None


class OfficialOutingPreview(OutingPreview):
    nodes: list[OutingApprovalNode]
    preview_token: str | None


class OutingReceipt(Schema):
    id: int
    status: Literal["LOCAL_RECORDED", "LOCAL_FAILED"]
    retryable: bool


class OutingRecord(Schema):
    id: int
    source: Literal["FEISHU", "LOCAL_TEST"]
    status: Literal["READ", "FAILED", "NOT_READ", "LOCAL_RECORDED", "LOCAL_FAILED"]
    feishu_status: str | None
    serial_number: str | None
    applicant: str | None
    subject_ref_name: str | None = None
    subject_ref_employee_no: str | None = None
    unmatched_reason_code: str | None = None
    unmatched_reason: str | None = None
    updated_at: datetime
    start_at: datetime | None
    end_at: datetime | None
    duration_hours: str | None
    can_retry: bool = False
    can_rematch: bool = False


class OutingDetail(OutingRecord):
    form: OutingForm | None


class OutingPage(Schema):
    items: list[OutingRecord]
    count: int
    feishu_configured: bool
    feishu_readiness: Literal[
        "READY",
        "PROFILE_NOT_HR",
        "APP_NOT_CONFIGURED",
        "TENANT_NOT_CONFIGURED",
        "SYNC_CONFIG_NOT_READY",
    ]
    official_submission_enabled: bool
    observation_enabled: bool
    feishu_pending_reads: bool = False
    history_read_state: Literal["NOT_READ", "READING", "FAILED", "COMPLETED"] | None = None
    history_progress: ApprovalHistoryProgress | None = None
    can_backfill: bool = True
    read_failures: int = 0
    pending_reads: int = 0
    local_status: Literal["READY", "DISABLED", "IDENTITY_REQUIRED", "NOT_CONFIGURED"]


class OutingSyncResult(Schema):
    discovered: int = 0
    created: int = 0
    enriched: int = 0
    failed: int = 0
    read_only: Literal[True] = True
    queued: bool = False
    queued_count: int = 0
    job_ids: list[int] = Field(default_factory=list)


class OutingQuery(Schema):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)
    q: str = Field(default="", max_length=128)
    feishu_status: (
        Literal["PENDING", "APPROVED", "REJECTED", "CANCELED", "DELETED", "REVERTED"] | None
    ) = None
    status: Literal["READ", "FAILED", "NOT_READ", "LOCAL_RECORDED", "LOCAL_FAILED"] | None = None
    occurred_from: date | None = None
    occurred_to: date | None = None


class OutingTestRequest(Schema):
    id: int
    state: Literal["QUEUED", "UNKNOWN", "ACCEPTED", "BLOCKED", "FAILED"]
    instance_code: str | None
    serial_number: str | None
    feishu_status: str | None
    approver_seen: bool
    updated_at: datetime
    can_refresh: bool
    last_error_code: str


class OutingTestRequests(Schema):
    enabled: bool
    items: list[OutingTestRequest]
