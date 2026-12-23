from datetime import date
from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema


class ScheduleProject(Schema):
    id: int
    name: str
    project_code: str | None = None
    pm_id: int | None
    pm_name: str
    actions: list[str]
    eligible_target: bool
    # 未结束项目：非终态且没有已通过的最终验收。左侧项目列表只列这些项目。
    current: bool


class ScheduleWorkspace(Schema):
    projects: list[ScheduleProject]
    can_handle_assigned: bool
    fulltime: int
    interns: int
    confirm: int
    reviews: int
    todo_confirm: int | None = None
    backfill: int | None = None
    returns: int | None = None
    coordination: int | None = None


class ScheduleEvidenceDetail(Schema):
    evidence_id: int
    source_version: str
    source_revision_id: int | None
    previous_evidence_id: int | None
    previous_hours: str | None
    work_date: date
    attendance_hours: str | None
    resolved: bool
    current_reason: str
    pending: bool
    source_employee_no: str | None = None
    source_record_key: str | None = None


class ScheduleCasePart(Schema):
    case_id: int
    project_id: int
    project_name: str
    project_code: str
    manager_id: int | None
    manager_name: str
    work_dates: list[date]
    details: list[ScheduleEvidenceDetail]


class ScheduleOption(Schema):
    id: int
    name: str


class ScheduleOutputCheck(Schema):
    work_date: date
    status: Literal[
        "NEEDS_VERIFICATION", "TARGET_ATTENDANCE", "PROJECT_DIFFERENCE", "ACTUAL_ATTENDANCE"
    ]
    projects: list[ScheduleOption]


class ScheduleAuditStep(Schema):
    action: str
    actor_name: str
    recorded_at: str
    before: dict[str, str]
    after: dict[str, str]


class ScheduleRestSummary(Schema):
    starts_on: date
    restored_on: date | None
    planned_resume_on: date | None
    rest_days: int | None
    original_pm_name: str | None
    receiver_project_name: str | None
    receiver_pm_name: str | None
    rest_mode: str | None = None
    planned_ends_on: date | None = None
    resolution_kind: str | None = None
    source_pm_name: str | None = None


class ScheduleRow(Schema):
    key: str
    person_id: int | None
    name: str
    employee_no: str
    project_id: int
    project_name: str
    project_code: str | None = None
    manager_id: int | None
    manager_name: str
    kind: str
    status: str
    actions: list[str]
    classification: str = ""
    classification_reason: str = ""
    education: str | None = None
    major: str | None = None
    ability_tags: list[str] = Field(default_factory=list)
    workExperienceMatch: str | None = None
    relation: str = ""
    starts_on: date | None = None
    ends_on: date | None = None
    version: int = 0
    arrangement_id: int | None = None
    case_id: int | None = None
    action_project_id: int | None = None
    action_pm_id: int | None = None
    historical: bool = False
    # 短期使用已过计划截止日、尚未归还；到期不自动结束，须借入方归还。
    overdue: bool = False
    planned_ends_on: date | None = None
    actual_returned_on: date | None = None
    return_mode: str | None = None
    overdue_days: int | None = None
    blocked_error_code: str | None = None
    rest_mode: str | None = None
    resolution_kind: str | None = None
    source_pm_name: str | None = None
    original_pm_name: str | None = None
    origin_project_name: str | None = None
    confirmed_plan_kind: str | None = None
    confirmed_plan_status: str | None = None
    confirmed_plan_project_name: str | None = None
    confirmed_plan_starts_on: date | None = None
    confirmed_plan_ends_on: date | None = None
    decided_at: str | None = None
    unresolved_count: int | None = None
    unresolved_hours: str | None = None
    pending_request_ids: list[int] | None = None
    reason_detail: str | None = None
    notice_id: int | None = None
    notice_error_code: str | None = None
    notice_title: str | None = None
    recipient_name: str | None = None
    details: list[ScheduleEvidenceDetail] = Field(default_factory=list)
    case_parts: list[ScheduleCasePart] = Field(default_factory=list)
    actor_name: str = ""
    authorizer_name: str = ""
    delivery_attempts: int | None = None
    reason: str = ""
    recorded_at: str = ""
    output_check: ScheduleOutputCheck | None = None
    rest_summary: ScheduleRestSummary | None = None
    timeline: list[ScheduleAuditStep] = Field(default_factory=list)
    origin_choices: list[ScheduleOption] = Field(default_factory=list)


class ScheduleSourceSyncStatus(Schema):
    last_success_at: str | None = None
    latest_failed_at: str | None = None
    latest_error_code: str | None = None
    failed_project_names: list[str] | None = None


class ScheduleProjectOption(Schema):
    id: int
    name: str
    project_code: str | None = None
    current: bool = True


class ScheduleRows(Schema):
    total: int
    scope_total: int | None = None
    items: list[ScheduleRow]
    managers: list[ScheduleOption] = Field(default_factory=list)
    project_options: list[ScheduleProjectOption] = Field(default_factory=list)
    education_options: list[str] = Field(default_factory=list)
    ability_tag_options: list[str] = Field(default_factory=list)
    major_options: list[str] = Field(default_factory=list)
    source_sync: ScheduleSourceSyncStatus | None = None


class ScheduleCommandRow(StrictSchema):
    person_id: PositiveId
    project_id: PositiveId
    represented_pm_id: PositiveId
    original_project_id: PositiveId | None = None
    new_project_id: PositiveId | None = None
    release_id: PositiveId | None = None
    arrangement_id: PositiveId | None = None
    version: int | None = Field(None, ge=0)
    starts_on: date | None = None
    ends_on: date | None = None
    rest_mode: Literal["DIRECT", "PLANNED"] | None = None
    verified_through: date | None = None
    approved: bool | None = None
    reason: str = Field("", max_length=1000)
    evidence_ids: list[PositiveId] | None = None


class ScheduleCommand(StrictSchema):
    request_key: str = Field(min_length=1, max_length=128)
    rows: list[ScheduleCommandRow] = Field(min_length=1)


class ScheduleConflictDetail(Schema):
    kind: str
    status: str
    project_name: str
    starts_on: date | None = None
    ends_on: date | None = None


class ScheduleOutcome(Schema):
    person_id: int
    status: str
    version: int
    error_code: str
    conflict: ScheduleConflictDetail | None = None


class ScheduleNoticeRetryOut(Schema):
    notice_id: int
    status: str
    attempts: int
    error_code: str = ""


class ScheduleCounts(Schema):
    confirm: int
    backfill: int
    coordination: int
    # 已到期待归还的短期使用（借调）。
    returns: int = 0
