"""Read/configuration DTOs for PM-owned monthly attendance."""

from datetime import datetime
from typing import Any, Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema


class AttendanceMonthCapabilities(Schema):
    enabled: bool
    ready: bool
    readiness_message: str
    can_read: bool
    can_submit: bool
    can_manage_scope: bool
    can_view_summary: bool
    can_reconcile_duplicates: bool
    default_owner_pm_id: int | None
    selectable_months: list[str]


class AttendanceMonthOption(Schema):
    id: int
    name: str
    code: str = ""
    employee_no: str = ""


class AttendanceMonthOptionPage(Schema):
    items: list[AttendanceMonthOption]
    total: int


class AttendanceMonthTarget(Schema):
    target_type: Literal["PROJECT", "DEPARTMENT"]
    target_id: int
    code: str
    name: str


class AttendanceMonthTargetPage(Schema):
    items: list[AttendanceMonthTarget]
    total: int


class AttendanceMonthRosterPerson(Schema):
    person_id: int | None
    person_key: str
    employee_no: str
    name: str
    roles: list[str]
    eligible: bool
    reason: str


class AttendanceMonthRoster(Schema):
    items: list[AttendanceMonthRosterPerson]
    owner_pm_id: int
    month: str
    target_type: str
    target_id: int


class AttendanceMonthTotals(Schema):
    project_days: str | None
    department_days: str | None
    total_days: str | None
    missing_count: int


class AttendanceMonthOut(Schema):
    id: int
    owner_pm_id: int
    owner_pm_name: str
    month: str
    version: int
    effective_count: int | None
    latest_status: str
    latest_change_id: int | None = None
    totals: AttendanceMonthTotals | None


class AttendanceMonthPage(Schema):
    items: list[AttendanceMonthOut]
    total: int


class AttendanceMonthEffectiveOut(Schema):
    id: int
    version: int
    person_id: int
    employee_no: str
    name: str
    target_type: str
    target_id: int
    target_name: str
    values: dict[str, Any]
    row_id: int
    submitted_at: datetime
    effective_at: datetime
    can_edit: bool


class AttendanceMonthEffectivePage(Schema):
    items: list[AttendanceMonthEffectiveOut]
    total: int


class AttendanceMonthOwnerSummary(AttendanceMonthTotals):
    owner_pm_id: int
    owner_pm_name: str


class AttendanceMonthSummaryPerson(AttendanceMonthTotals):
    person_id: int
    employee_no: str
    name: str
    duplicate_count: int
    owners: list[AttendanceMonthOwnerSummary]


class AttendanceMonthSummaryPage(Schema):
    items: list[AttendanceMonthSummaryPerson]
    total: int
    scope: Literal["OWNER", "GLOBAL"]


class AttendanceScopeInput(StrictSchema):
    owner_pm_id: int = Field(gt=0)
    project_id: int | None = Field(default=None, gt=0)
    department_id: int | None = Field(default=None, gt=0)
    from_month: str
    to_month: str | None = None
    pa_delegate_ids: list[int] = Field(default_factory=list, max_length=100)
    active: bool = True
    version: int | None = Field(default=None, gt=0)


class AttendanceScopeOut(AttendanceScopeInput):
    id: int
    version: int
    owner_pm_name: str
    target_name: str
    pa_delegate_names: list[str]


class AttendanceScopePage(Schema):
    items: list[AttendanceScopeOut]
    total: int


class AttendanceDuplicateInput(StrictSchema):
    month: str
    person_id: int = Field(gt=0)
    project_id: int = Field(gt=0)
    fingerprint: str = Field(min_length=64, max_length=64)
    outcome: Literal["NORMAL_SEGMENT", "NEEDS_CORRECTION"]
    note: str = Field(default="", max_length=1000)


class AttendanceDuplicateOut(Schema):
    month: str
    person_id: int
    name: str
    employee_no: str
    project_id: int
    project_name: str
    fingerprint: str
    effective_ids: list[int]
    versions: list[int]
    outcome: str
    note: str


class AttendanceDuplicatePage(Schema):
    items: list[AttendanceDuplicateOut]
    total: int
