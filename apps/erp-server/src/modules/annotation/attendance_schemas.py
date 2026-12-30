from datetime import datetime

from ninja import Schema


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


class ProjectMemberAttendanceRow(Schema):
    id: int
    name: str
    role: str
    attendance_days: str | None
    effective_at: datetime


class ProjectMemberAttendancePage(Schema):
    count: int
    total_days: str | None
    missing_count: int
    items: list[ProjectMemberAttendanceRow]
