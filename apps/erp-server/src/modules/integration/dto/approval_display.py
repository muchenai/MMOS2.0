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
BackfillApprovalType = Literal[
    "RESIGNATION",
    "PROBATION_CONVERSION",
    "POSITION_TRANSFER",
    "BUSINESS_TRIP",
    "SALARY_ADJUSTMENT",
    "REMOTE_WORK",
    "PERSONAL_INFO_CHANGE",
    "LEAVE",
    "OVERTIME",
    "OUTING_REQUEST",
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


UnmatchedReasonCode = Literal[
    "subject_missing",
    "subject_ambiguous",
    "feishu_mapping_missing",
    "person_not_internal",
    "company_mismatch",
    "employee_no_mismatch",
]


class ApprovalDisplayEntry(StrictSchema):
    instance_code: str
    latest_event_id: int
    serial_number: str | None
    approval_type: ApprovalType
    person_id: int | None
    employee_no: str | None
    person_name: str | None
    subject_ref_name: str | None = None
    subject_ref_employee_no: str | None = None
    unmatched_reason_code: UnmatchedReasonCode | None = None
    unmatched_reason: str | None = None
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


class ApprovalHistoryProgress(StrictSchema):
    state: Literal["NOT_READ", "READING", "FAILED", "COMPLETED"]
    discovered_count: int = 0
    completed_count: int = 0
    failed_count: int = 0
    pending_count: int = 0
    start_date: date | None = None
    through_date: date | None = None


class ApprovalReadFailureItem(StrictSchema):
    instance_code: str
    serial_number: str | None = None
    error_code: str
    reason: str


class ApprovalDisplayPage(StrictSchema):
    history_read_state: Literal["NOT_READ", "READING", "FAILED", "COMPLETED"] | None = None
    history_progress: ApprovalHistoryProgress | None = None
    can_backfill: bool = True
    read_failures: int = 0
    read_failure_items: list[ApprovalReadFailureItem] = Field(default_factory=list)
    pending_reads: int = 0
    count: int
    items: list[ApprovalDisplayEntry]
    summary: dict[str, int]
    statistics: ApprovalDisplayStatistics
    form_kind_options: list[str] = Field(default_factory=list)


class ApprovalSyncIn(StrictSchema):
    approval_type: BackfillApprovalType | None = None


class ApprovalSyncResult(StrictSchema):
    discovered: int = 0
    created: int = 0
    enriched: int = 0
    failed: int = 0
    read_only: bool = True
    queued: bool = False
    queued_count: int = 0
    job_ids: list[int] = Field(default_factory=list)
    approval_type: BackfillApprovalType | None = None


def validate_backfill_range(start: date, through: date) -> None:
    if start > through:
        raise ValueError("开始日期不能晚于结束日期")
    # 北京时间的首日零点换算到 UTC 后早于 Python 可读取的最小日期。
    if start == date.min:
        raise ValueError("开始日期须晚于 0001-01-01")
    if through == date.max:
        raise ValueError("结束日期须早于 9999-12-31")
    if (through - start).days >= 366:
        raise ValueError("单次补读时间范围不能超过 366 天")


class AttendanceApprovalBackfillIn(StrictSchema):
    start_date: date
    through_date: date
    approval_types: list[BackfillApprovalType] | None = None

    @model_validator(mode="after")
    def validate_range(self):
        validate_backfill_range(self.start_date, self.through_date)
        if self.approval_types is not None and len(self.approval_types) == 0:
            raise ValueError("请至少选择一种审批类型")
        return self


class AttendanceApprovalBackfillOut(StrictSchema):
    job_ids: list[int]
    queued_count: int
    start_date: date
    through_date: date
    approval_types: list[BackfillApprovalType] = Field(default_factory=list)


class ApprovalDisplayEvent(StrictSchema):
    id: int
    event_version: int
    feishu_status: str
    erp_status: str
    transport: str
    occurred_at: datetime | None
    received_at: datetime
    last_checked_at: datetime | None = None
    check_count: int = 1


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


class ApprovalEvidenceAttachment(StrictSchema):
    index: int
    name: str


class ApprovalDisplayDetail(ApprovalDisplayEntry):
    timeline: list[ApprovalDisplayEvent]
    target: ApprovalSafeTarget
    unprocessed_reason: str | None
    execution_before: ApprovalExecutionSummary | None = None
    execution_after: ApprovalExecutionSummary | None = None
    evidence_attachments: list[ApprovalEvidenceAttachment] = Field(default_factory=list)
