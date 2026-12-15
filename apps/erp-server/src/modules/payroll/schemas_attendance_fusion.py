"""MMOS 2.16.0 薪资体系一期闭环三（双线考勤预检与融合）API DTO 定义。"""

from __future__ import annotations

from datetime import date

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema


class AttendanceFusionMonthQuery(Schema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")


class AttendancePrecheckIssuesQuery(Schema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    rule_code: str = Field(default="", max_length=32)
    severity: str = Field(default="", max_length=16)


class AttendanceBaselineDiffQuery(Schema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    only_changed: bool = False


class AttendanceFusionRowsQuery(Schema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    search: str = Field(default="", max_length=64)
    salary_line: str = Field(default="", max_length=24)
    cross_line_only: bool = False
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=200)


class SheetInspectionIn(StrictSchema):
    owner_pm_id: int | None = None
    owner_pm_name: str = Field(default="", max_length=128)
    spreadsheet_title: str = Field(default="", max_length=255)
    sheet_title: str = Field(default="", max_length=255)
    header_row: list[str | None] | None = None
    hidden_rows: list[int] = Field(default_factory=list)
    hidden_columns: list[int | str] = Field(default_factory=list)


class AttendancePrecheckRunIn(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    scan_live_sheets: bool = False
    as_of: date | None = None
    sheet_inspections: list[SheetInspectionIn] | None = None


class AttendanceIssuesPushIn(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    push_kind: str = Field(default="PRECHECK_ISSUES", max_length=32)
    target_role_name: str = Field(default="人事运营与薪酬部负责人", max_length=128)
    note: str = Field(default="", max_length=500)


class AttendancePrecheckIssueResolveIn(StrictSchema):
    resolution_note: str = Field(min_length=1, max_length=500)


class AttendancePrecheckIssueResolveOut(Schema):
    id: int
    month: str
    rule_code: str
    is_resolved: bool
    resolved_note: str
    resolved_at: str | None = None
    blocking_issue_count: int
    cycle_status: str


class AttendanceBaselineFreezeIn(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    mode: str = Field(default="MANUAL", max_length=16)
    note: str = Field(default="", max_length=500)


class FunctionalAttendanceRereadIn(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    person_ids: list[int] | None = None
    note: str = Field(default="", max_length=500)


class AttendanceFusionBuildIn(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")


class AttendanceCycleSealIn(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    expected_version: int | None = Field(default=None, ge=1)
    note: str = Field(default="", max_length=500)


class AttendanceExportIn(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    reason: str = Field(default="", max_length=500)


class AttendancePushSummaryRow(Schema):
    id: int
    push_kind: str
    target_role_name: str
    recipient_count: int
    issue_count: int
    status: str
    failure_reason: str
    created_at: str


class FunctionalImportSummaryRow(Schema):
    id: int
    source_kind: str
    filename: str
    row_count: int
    matched_count: int
    error_count: int
    version: int
    created_at: str


class AttendanceCycleOverviewOut(Schema):
    month: str
    cycle_id: int | None = None
    status: str
    version: int
    required_work_days: str | None = None
    calendar_ready: bool
    calendar_missing_days: list[str]
    last_precheck_at: str | None = None
    blocking_issue_count: int
    warning_issue_count: int
    baseline_frozen_at: str | None = None
    baseline_mode: str
    pending_late_review_count: int
    sealed_at: str | None = None
    fusion_generated_at: str | None = None
    fusion_row_count: int
    latest_push: AttendancePushSummaryRow | None = None
    latest_functional_import: FunctionalImportSummaryRow | None = None
    can_manage: bool


class AttendancePrecheckIssueRow(Schema):
    id: int
    rule_code: str
    rule_label: str
    severity: str
    issue_type: str
    owner_pm_id: int | None = None
    owner_pm_name: str
    person_id: int | None = None
    project_id: int | None = None
    row_location: str
    employee_no: str
    employee_name: str
    project_code: str
    project_name: str
    summary: str
    details: dict
    is_resolved: bool
    resolved_note: str
    created_at: str


class AttendancePrecheckGroupRow(Schema):
    rule_code: str
    rule_label: str
    blocking_count: int
    warning_count: int
    normal_count: int
    total_count: int
    items: list[AttendancePrecheckIssueRow]


class AttendancePrecheckIssuesOut(Schema):
    month: str
    cycle_status: str
    run_seq: int
    last_precheck_at: str | None = None
    blocking_count: int
    warning_count: int
    normal_count: int
    groups: list[AttendancePrecheckGroupRow]
    items: list[AttendancePrecheckIssueRow]


class AttendancePushRecipientRow(Schema):
    user_id: int
    username: str
    display_name: str
    match_source: str


class AttendancePushLogOut(Schema):
    id: int
    month: str
    push_kind: str
    target_role_name: str
    recipient_count: int
    issue_count: int
    status: str
    recipients: list[AttendancePushRecipientRow]
    failure_reason: str
    actor_name: str | None = None
    created_at: str


class BaselineDiffFieldRow(Schema):
    field: str
    label: str
    before: str | None = None
    after: str | None = None


class BaselineDiffRow(Schema):
    key: str
    diff_status: str
    owner_pm_name: str
    project_code: str
    project_name: str
    person_id: int
    employee_no: str
    person_name: str
    baseline: dict | None = None
    current: dict | None = None
    changed_fields: list[BaselineDiffFieldRow]


class PendingLateChangeRow(Schema):
    change_id: int
    owner_pm_id: int
    owner_pm_name: str
    kind: str
    status: str
    submitted_at: str
    valid_count: int
    error_count: int


class AttendanceBaselineDiffOut(Schema):
    month: str
    baseline_frozen: bool
    baseline_frozen_at: str | None = None
    added_count: int
    removed_count: int
    modified_count: int
    unchanged_count: int
    total_count: int
    pending_late_changes: list[PendingLateChangeRow]
    items: list[BaselineDiffRow]


class FunctionalImportRowOut(Schema):
    id: int
    month: str
    source_kind: str
    filename: str
    file_sha256: str
    row_count: int
    matched_count: int
    error_count: int
    errors: list[dict]
    version: int
    note: str
    actor_name: str | None = None
    created_at: str


class FunctionalImportsOut(Schema):
    items: list[FunctionalImportRowOut]


class AttendanceFusionRowOut(Schema):
    id: int
    person_id: int
    employee_no: str
    person_name: str
    employment_status: str
    department_name: str
    position_name: str
    salary_line: str
    line_segments: list[dict]
    required_work_days: str
    project_attendance_days: str
    discarded_project_attendance_days: str
    feishu_workday_days: str
    feishu_overtime_hours: str
    converted_overtime_days: str
    total_attendance_days: str
    effective_overtime_days: str
    leave_annual_days: str
    leave_comp_off_days: str
    leave_sick_days: str
    leave_personal_days: str
    leave_statutory_days: str
    leave_other_days: str
    project_performance_amount: str
    project_extra_amount: str
    cross_line_reward_retained: bool
    functional_source: str
    project_details: list[dict]
    feishu_details: dict
    anomaly_flags: list[str]
    diff_status: str
    updated_at: str


class AttendanceFusionPageOut(Schema):
    month: str
    cycle_status: str
    items: list[AttendanceFusionRowOut]
    total: int
    offset: int
    limit: int


class AttendanceCsvExportOut(Schema):
    filename: str
    content_csv: str
    row_count: int
    export_sha256: str
    audit_log_id: int
