from datetime import datetime
from uuid import UUID

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema


class AttendanceBatchInput(StrictSchema):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    source_url: str = Field(min_length=1, max_length=2048)
    idempotency_key: UUID


class AttendanceBatchChoiceInput(StrictSchema):
    version: int = Field(gt=0)
    role_choices: dict[str, str] = Field(default_factory=dict, max_length=10000)


class AttendanceBatchPreviewInput(AttendanceBatchChoiceInput):
    refresh_source: bool = False


class AttendanceBatchConfirmInput(AttendanceBatchChoiceInput):
    idempotency_key: UUID
    exclude_errors: bool = False
    confirmed_name_project_ids: list[int] = Field(default_factory=list, max_length=10000)


class AttendanceBatchSourceOut(Schema):
    url: str
    document_id: str
    sheet_id: str
    revision: str
    content_digest: str
    read_at: datetime | None


class AttendanceBatchProjectOut(Schema):
    project_id: int | None
    project_code: str
    project_name: str
    source_project_names: list[str]
    row_count: int
    person_count: int
    valid_count: int
    error_count: int
    name_mismatch: bool
    can_read: bool
    can_submit: bool


class AttendanceBatchSubmissionOut(Schema):
    id: int
    project_id: int
    read_status: str
    approval_status: str
    late: bool
    can_view_submission: bool


class AttendanceBatchOut(Schema):
    id: int
    month: str
    created_at: datetime
    confirmed_at: datetime | None
    version: int
    read_status: str
    status: str
    error_code: str
    valid_count: int
    error_count: int
    row_count: int
    person_count: int
    missing_columns: list[str]
    source: AttendanceBatchSourceOut
    projects: list[AttendanceBatchProjectOut]
    submissions: list[AttendanceBatchSubmissionOut]
    can_confirm: bool


class AttendanceBatchPage(Schema):
    count: int
    items: list[AttendanceBatchOut]


class AttendanceBatchRowOut(Schema):
    source_row: int
    project_id: int | None
    project_code: str
    source_project_name: str
    employee_no: str
    source_name: str
    name: str
    role: str
    available_roles: list[str]
    errors: list[str]
    values: dict[str, str | None] | None
    raw_values: dict | None
    can_read: bool


class AttendanceBatchRowPage(Schema):
    count: int
    items: list[AttendanceBatchRowOut]
