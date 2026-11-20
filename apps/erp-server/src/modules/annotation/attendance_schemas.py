from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema


class AttendanceInput(StrictSchema):
    project_id: int = Field(gt=0)
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    idempotency_key: UUID
    source_url: str = Field(default="", max_length=2048)
    rows: list[dict[str, Any]] | None = Field(default=None, max_length=10000)
    role_choices: dict[str, str] = Field(default_factory=dict)


class AttendanceSubmissionOut(Schema):
    id: int
    project_id: int
    month: str
    actor_id: int
    actor_name: str
    submitted_at: datetime
    source_kind: str
    source_snapshot: dict
    read_status: str
    approval_status: str
    late: bool
    valid_count: int
    error_count: int
    missing_columns: list[str]
    error_code: str
    finished_at: datetime | None
    version: int
    kind: str
    reviewer_id: int | None
    reviewer_name: str
    reviewed_at: datetime | None
    review_reason: str
    todo_id: int | None


class AttendanceRowEditInput(StrictSchema):
    version: int = Field(gt=0)
    idempotency_key: UUID
    values: dict[str, Any]


class AttendanceReviewInput(StrictSchema):
    version: int = Field(gt=0)
    idempotency_key: UUID
    decision: Literal["APPROVE", "RETURN"]
    reason: str = Field(default="", max_length=1000)


class AttendanceRowOut(Schema):
    id: int
    ordinal: int
    person_key: str
    employee_no: str
    name: str
    role: str
    values: dict[str, str | None]
    raw_values: dict
    errors: list[str]
    updated: bool
    effective_at: datetime | None
    replaces_id: int | None
    source_record_key: str
    version: int
    can_edit: bool
    edit_reason: str


class AttendanceDetail(AttendanceSubmissionOut):
    can_view_submission: bool
    roster_snapshot: list[dict]
    row_count: int
    rows: list[AttendanceRowOut]


class AttendanceEffectiveRow(Schema):
    person_category: str | None = None
    person_category_reason: str | None = None
    id: int
    person_key: str
    employee_no: str
    name: str
    role: str
    values: dict[str, str | None]
    submission_id: int
    submitted_at: datetime
    effective_at: datetime
    source_kind: str
    source_snapshot: dict
    actor_id: int
    actor_name: str
    row_id: int
    version: int
    can_edit: bool
    edit_reason: str


class AttendanceEffectivePage(Schema):
    count: int
    items: list[AttendanceEffectiveRow]


class AttendanceHistoryPage(Schema):
    count: int
    items: list[AttendanceSubmissionOut]


class AttendanceRosterItem(Schema):
    effective_values: dict[str, dict] = Field(default_factory=dict)
    person_key: str
    employee_no: str
    name: str
    roles: list[str]
    eligible: bool
    reason: str
    person_id: int | None


class AttendanceRosterOut(Schema):
    month: str
    pm_name: str
    pa_name: str
    project_id: int
    project_code: str
    project_name: str
    items: list[AttendanceRosterItem]
    can_submit: bool
    can_read: bool


class AttendanceProjectItem(Schema):
    can_read: bool
    project_id: int
    project_code: str
    project_name: str
    can_submit: bool


class AttendanceProjectPage(Schema):
    count: int
    items: list[AttendanceProjectItem]


class AttendanceCapabilities(Schema):
    can_read: bool
    can_submit: bool
    can_review: bool
    selectable_months: list[str]


class AttendanceRowPage(Schema):
    count: int
    items: list[AttendanceRowOut]


class AttendanceWorkspaceItem(AttendanceSubmissionOut):
    project_code: str
    project_name: str
    pm_name: str
    row_count: int
    current_effective_count: int
    previously_effective_count: int
    effective_status: Literal["ALL_EFFECTIVE", "PARTIALLY_EFFECTIVE", "REPLACED", "NOT_EFFECTIVE"]
    can_view_submission: bool


class AttendanceWorkspacePage(Schema):
    count: int
    items: list[AttendanceWorkspaceItem]
