from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema


class OutputConfigurationInput(StrictSchema):
    field_mapping: dict[str, str] = Field(default_factory=dict, max_length=22)
    mapping_confirmed: bool = False
    version: int = Field(ge=0)
    kind: Literal["FEISHU", "FILE"] = "FEISHU"
    table_url: str = Field(default="", max_length=2000)
    file_id: int | None = Field(default=None, gt=0)
    sheet_name: str = Field(default="", max_length=255)
    sync_effective_from: date | None = None


class OutputSourceOptionsInput(StrictSchema):
    url: str = Field(min_length=1, max_length=2000)


class OutputSourceOption(Schema):
    label: str
    canonical_url: str
    resource_kind: Literal["SHEETS", "BASE"]
    document_id: str
    table_id: str
    view_id: str


class OutputSourceOptions(Schema):
    options: list[OutputSourceOption]


class OutputSyncInput(StrictSchema):
    version: int = Field(ge=1)
    date_from: date
    date_to: date
    idempotency_key: UUID
    reason: str = Field(default="", max_length=1000)


class OutputSyncReview(StrictSchema):
    version: int = Field(ge=1)
    decision: Literal["APPROVE", "RETURN"]
    reason: str = Field(default="", max_length=1000)


class OutputConfigurationOut(Schema):
    quantity_basis: Literal["OUTPUT", "EFFECTIVE"] = "OUTPUT"
    metric_version: int = 0
    field_mapping: dict[str, str]
    project_id: int
    version: int
    table_url: str
    kind: Literal["FEISHU", "FILE"]
    status: Literal["UNCONFIGURED", "CONFIGURED", "DISABLED", "NEEDS_VALIDATION"]
    collection_status: str
    schema_status: str = "NOT_READ"
    schema_error_code: str = ""
    can_edit: bool
    sync_ready: bool
    logical_source_id: str
    resource_kind: str
    document_id: str
    table_id: str
    view_id: str
    present_columns: list[str]
    missing_columns: list[str]
    required_columns: list[str] = Field(default_factory=list)
    missing_required_columns: list[str] = Field(default_factory=list)
    file_id: int | None
    file_name: str
    sheet_name: str
    validated_at: datetime | None
    sync_effective_from: date | None = None


class OutputSourceOut(OutputConfigurationOut):
    project_code: str
    project_name: str
    pm_name: str
    pa_name: str


class OutputSourcePage(Schema):
    count: int
    items: list[OutputSourceOut]


class OutputProjectOption(Schema):
    project_id: int
    project_code: str
    project_name: str
    can_edit: bool


class OutputProjectOptions(Schema):
    count: int
    items: list[OutputProjectOption]


class OutputFactOut(Schema):
    person_category: str | None = None
    person_category_reason: str | None = None
    quantity_unit: str | None = None
    effective_quantity: str | None = None
    id: int
    project_id: int
    person_key: str
    employee_no: str
    person_name: str
    person_type: str
    can_view_person: bool
    person_view_reason: str
    work_date: date
    work_type: str
    subproject_identifier: str
    record_kind: Literal["DETAIL", "SUMMARY"]
    parent_record_key: str
    confirmation_status: str
    normalized_fields: dict[str, Any]
    effective_quantity: str | None = None
    source_effective_quantity: str | None = None
    effective_quantity_basis: str = ""
    missing_columns: list[str]
    source_record_key: str
    logical_source_id: str
    updated_at: datetime


class OutputFactPage(Schema):
    count: int
    items: list[OutputFactOut]


class OutputDiagnosticCount(Schema):
    category: str
    count: int


class OutputSkipCount(Schema):
    code: str
    count: int


class OutputDiagnostics(Schema):
    evidence_status: Literal["CAPTURED", "LEGACY", "NOT_READ"]
    source_row_count: int | None = None
    candidate_row_count: int | None = None
    accepted_row_count: int | None = None
    failed_row_count: int | None = None
    skipped_row_count: int | None = None
    issue_count: int | None = None
    categories: list[OutputDiagnosticCount] = Field(default_factory=list)
    skip_reasons: list[OutputSkipCount] = Field(default_factory=list)


class OutputDiagnosticIssue(Schema):
    code: str
    category: str
    field: str
    source_value: str
    expected: str
    advice: str


class OutputJobOut(Schema):
    error_message: str = ""
    id: int
    project_id: int
    actor_id: int | None
    actor_name: str
    project_code: str
    project_name: str
    trigger: Literal["MANUAL", "BACKFILL", "SCHEDULED"]
    status: Literal[
        "QUEUED",
        "PENDING_APPROVAL",
        "RUNNING",
        "SUCCEEDED",
        "PARTIAL",
        "FAILED",
        "REJECTED",
        "CANCELED",
    ]
    date_from: date
    date_to: date
    source_version: int
    logical_source_id: str
    processed_count: int
    error_count: int
    updated_count: int
    deleted_count: int
    error_code: str
    deletion_status: str
    attempt: int
    version: int
    requested_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    authority_mode: Literal["RECENT", "BYPASS", "APPROVAL", "SYSTEM"]
    dispatch_status: str
    dispatch_attempt: int
    notification_status: str
    waiting_reason: Literal["", "queued", "retry_wait", "dispatch_retry", "stalled"] = ""
    next_retry_at: datetime | None = None
    max_attempts: int = 4
    retry_exhausted: bool = False


class OutputJobPage(Schema):
    count: int
    items: list[OutputJobOut]


class OutputErrorOut(Schema):
    location_kind: Literal["SHEET_ROW", "BASE_RECORD", "UNKNOWN"] = "UNKNOWN"
    source_row: int | None = None
    source_record_id: str = ""
    issues: list[OutputDiagnosticIssue] = Field(default_factory=list)
    id: int
    row_index: int
    source_record_key: str
    code: str
    raw_fields: dict[str, Any]
    missing_columns: list[str]


class OutputSchemaAttempt(Schema):
    read_mode: Literal["STANDARD", "CALCULATED"] = "STANDARD"
    source_revision: str = ""
    attempt: int
    started_at: datetime
    status: Literal["READING", "VALIDATED", "FAILED"]
    field_mapping: dict[str, str]
    actual_columns: list[str] | None
    mapped_columns: list[str] | None
    missing_columns: list[str] | None
    error_code: str


class OutputJobDetail(Schema):
    diagnostics: OutputDiagnostics
    job: OutputJobOut
    error_count: int
    errors: list[OutputErrorOut]
    schema_attempts: list[OutputSchemaAttempt] = Field(default_factory=list)


class OutputFactProjectOut(Schema):
    project_id: int
    project_code: str
    project_name: str
    can_view_output: bool
    can_sync: bool
    source_status: str
    source_version: int
    logical_source_id: str
    can_bypass_backfill: bool


class OutputProjectDetail(OutputFactProjectOut):
    today: date
    recent_date_from: date
    active_job: OutputJobOut | None


class OutputNoticeOut(Schema):
    id: int
    can_view_task: bool
    summary: dict[str, Any]
    created_at: datetime
    read_at: datetime | None


class OutputNoticePage(Schema):
    count: int
    unread_count: int
    items: list[OutputNoticeOut]


class OutputNoticeRead(Schema):
    ok: bool


class OutputFactProjectPage(Schema):
    count: int
    items: list[OutputFactProjectOut]


class OutputSummaryOut(Schema):
    project_id: int
    totals: dict[str, str]
    basis: Literal[
        "SOURCE_SUMMARY_AND_UNCOVERED_DETAILS", "DETAIL_ONLY", "AMBIGUOUS_SOURCE_SUMMARIES"
    ]
    detail_count: int
    summary_count: int
    error_code: str


class OutputMappingPreview(Schema):
    read_mode: Literal["STANDARD", "CALCULATED"] = "STANDARD"
    actual_columns: list[str]
    canonical_columns: list[str]
    required_columns: list[str] = Field(default_factory=list)
    mapped_columns: list[str]
    missing_columns: list[str]
    missing_required_columns: list[str] = Field(default_factory=list)
    field_mapping: dict[str, str]
    suggested_mapping: dict[str, str]


class OutputWorkspaceItem(Schema):
    project_id: int
    project_code: str
    project_name: str
    customer_name: str
    pm_name: str
    can_view_source: bool
    can_edit_source: bool
    can_view_output: bool
    can_sync_permission: bool
    can_sync: bool
    can_bypass_backfill: bool
    source_status: str
    source_version: int
    logical_source_id: str
    sync_ready: bool
    sync_status: str
    latest_job: OutputJobOut | None
    last_successful_collection_at: datetime | None
    person_entry_count: int | None
    incomplete_metrics: list[str] | None
    pending_quantity: str | None
    summary: OutputSummaryOut | None


class OutputRuntimeIssue(Schema):
    code: str
    count: int


class OutputRuntimeSourceFailure(Schema):
    job_id: int
    project_id: int
    project_code: str
    project_name: str
    error_code: str
    error_message: str


class OutputRuntimeHealth(Schema):
    source_failures: list[OutputRuntimeSourceFailure] = Field(default_factory=list)
    source_failure_count: int = 0
    checked_at: datetime
    issues: list[OutputRuntimeIssue]


class OutputWorkspacePage(Schema):
    count: int
    items: list[OutputWorkspaceItem]
    today: date
    date_from: date
    date_to: date
    recent_date_from: date
    runtime_health: OutputRuntimeHealth | None = None


class ProjectMetricValue(Schema):
    value: str | None
    reason: str
    partial: bool = False


class OutputMetricBasisInput(StrictSchema):
    version: int = Field(ge=1)
    quantity_basis: Literal["OUTPUT", "EFFECTIVE"]


class MetricDataIssue(Schema):
    key: str
    work_date: date
    employee_no: str
    person_name: str
    column: str
    reason: str
    # Row-level sync error behind a rejected-row issue; empty for retained-fact issues.
    error_code: str = ""
    source_value: str
    job_id: int | None


class MetricDataIssuePage(Schema):
    count: int
    items: list[MetricDataIssue]


class MetricDataIssueSummary(Schema):
    column: str
    reason: str
    count: int


class ProjectPersonTypeIssue(Schema):
    id: int
    work_date: date
    employee_no: str
    person_name: str
    source_person_type: str
    master_person_type: str
    work_type: str
    reason: str


class ProjectPersonTypeIssuePage(Schema):
    count: int
    items: list[ProjectPersonTypeIssue]


class ProjectOutputMetrics(Schema):
    quantity_basis: Literal["OUTPUT", "EFFECTIVE"] = "OUTPUT"
    data_issue_count: int = 0
    data_issue_summary: list[MetricDataIssueSummary] = Field(default_factory=list)
    metrics: dict[str, ProjectMetricValue]
    warnings: list[str]
    basis: str
    detail_count: int
    people_count: int | None = None
    summary_count: int
    unknown_type_rows: int = 0
    unknown_type_people: int = 0
    source_status: str
    logical_source_id: str
    confirmation_statuses: list[str]
    last_sync_status: str
    last_sync_at: datetime | None
    last_success_at: datetime | None
    error_count: int
    coverage_from: date | None
    coverage_to: date | None
    can_sync: bool
    active_job: bool


class ProjectAttendanceMetrics(Schema):
    row_count: int
    unknown_type_rows: int | None = None
    people_count: int
    total_days: ProjectMetricValue
    latest_effective_at: datetime | None


class ProjectMetricsOut(Schema):
    project_id: int
    month: str
    date_from: date | None
    date_to: date | None
    output: ProjectOutputMetrics | None
    attendance: ProjectAttendanceMetrics | None
