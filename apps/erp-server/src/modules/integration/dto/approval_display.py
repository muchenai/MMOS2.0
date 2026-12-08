from datetime import date, datetime
from typing import Literal

from pydantic import Field, model_validator

from erp_server.business import StrictSchema

ApprovalType = Literal[
    "RESIGNATION",
    "PROBATION_CONVERSION",
    "POSITION_TRANSFER",
    "BUSINESS_TRIP",
    "SALARY_ADJUSTMENT",
    "REMOTE_WORK",
    "PERSONAL_INFO_CHANGE",
    "LEAVE",
    "OVERTIME",
]
ERPStatus = Literal[
    "OBSERVED",
    "RECEIVED",
    "PROCESSING",
    "PROCESSED",
    "FAILED",
    "IGNORED_STALE",
    "CONFLICT",
    "WAITING",
    "APPLIED",
    "REVIEW_REQUIRED",
    "CANCELED",
    "COMPENSATION_REQUIRED",
    "UNCHANGED",
    "BEFORE_CUTOFF",
    "PENDING_APPROVAL",
]


class ApprovalDisplayQuery(StrictSchema):
    q: str = Field(default="", max_length=128)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)
    person_id: int | None = Field(default=None, gt=0)
    approval_type: ApprovalType | None = None
    form_kind: str | None = Field(default=None, max_length=128)
    feishu_status: (
        Literal["PENDING", "APPROVED", "REJECTED", "CANCELED", "DELETED", "REVERTED"] | None
    ) = None
    erp_status: ERPStatus | None = None
    received_from: date | None = None
    received_to: date | None = None
    occurred_from: date | None = None
    occurred_to: date | None = None

    @model_validator(mode="after")
    def validate_received_range(self):
        if self.received_from and self.received_to and self.received_from > self.received_to:
            raise ValueError("接收日期开始日不能晚于结束日")
        if self.occurred_from and self.occurred_to and self.occurred_from > self.occurred_to:
            raise ValueError("实际发生日期开始日不能晚于结束日")
        return self


class ApprovalDisplayEntry(StrictSchema):
    instance_code: str
    latest_event_id: int
    serial_number: str | None
    approval_type: ApprovalType
    person_id: int | None
    employee_no: str | None
    person_name: str | None
    feishu_status: str
    erp_status: ERPStatus
    metadata_status: Literal["NOT_READ", "READ", "FAILED"]
    metadata_error_code: str
    # 请假/加班等组控件审批归一后的表单明细；没有明细的审批为 null。
    form_detail: dict[str, str] | None = None
    received_at: datetime
    occurred_at: datetime | None
    effective_at: datetime | None
    personnel_change_ids: list[int]
    read_only: bool = True
    execution_job_id: int | None = None
    execution_error: str | None = None
    can_retry_execution: bool = False
    execution_started_at: datetime | None = None
    applied_at: datetime | None = None


class ApprovalDisplayStatistics(StrictSchema):
    pending: int
    approved: int
    waiting: int
    needs_attention: int
    observed: int


class ApprovalDisplayPage(StrictSchema):
    history_read_state: Literal["NOT_READ", "READING", "FAILED", "COMPLETED"] | None = None
    read_failures: int = 0
    pending_reads: int = 0
    count: int
    items: list[ApprovalDisplayEntry]
    summary: dict[str, int]
    statistics: ApprovalDisplayStatistics
    form_kind_options: list[str] = Field(default_factory=list)


class ApprovalSyncResult(StrictSchema):
    discovered: int
    created: int
    enriched: int
    failed: int
    read_only: bool = True


class AttendanceApprovalBackfillIn(StrictSchema):
    start_date: date
    through_date: date

    @model_validator(mode="after")
    def validate_range(self):
        if self.start_date > self.through_date:
            raise ValueError("开始日期不能晚于结束日期")
        if (self.through_date - self.start_date).days > 366:
            raise ValueError("单次补读时间范围不能超过 366 天")
        return self


class AttendanceApprovalBackfillOut(StrictSchema):
    job_ids: list[int]
    queued_count: int
    start_date: date
    through_date: date


class ApprovalDisplayEvent(StrictSchema):
    id: int
    event_version: int
    feishu_status: str
    erp_status: str
    transport: str
    occurred_at: datetime | None
    received_at: datetime


class ApprovalSafeTarget(StrictSchema):
    department_id: int | None = None
    department_name: str | None = None
    position_id: int | None = None
    position_name: str | None = None


class ApprovalExecutionSummary(StrictSchema):
    department_name: str | None = None
    position_name: str | None = None
    employment_status: str | None = None
    probation_status: Literal["UNKNOWN", "PROBATION", "REGULAR"] | None = None


class ApprovalDisplayDetail(ApprovalDisplayEntry):
    timeline: list[ApprovalDisplayEvent]
    target: ApprovalSafeTarget
    unprocessed_reason: str | None
    execution_before: ApprovalExecutionSummary | None = None
    execution_after: ApprovalExecutionSummary | None = None
