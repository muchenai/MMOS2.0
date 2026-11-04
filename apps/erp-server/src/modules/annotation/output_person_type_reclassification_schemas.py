from datetime import date, datetime
from uuid import UUID

from ninja import Schema


class OutputPersonTypeProjectOut(Schema):
    id: int
    name: str
    code: str


class OutputPersonTypeProjectListOut(Schema):
    items: list[OutputPersonTypeProjectOut]
    total: int


class OutputPersonTypePreviewIn(Schema):
    project_id: int
    date_from: date | None = None
    date_to: date | None = None


class OutputPersonTypePreviewItemOut(Schema):
    fact_id: int
    person_name: str
    work_date: date
    source_type: str
    source_external_type: str
    before_kind: str
    after_kind: str
    type_name: str
    reason: str
    can_apply: bool


class OutputPersonTypePreviewOut(Schema):
    id: UUID
    project_id: int
    project_name: str
    registry_version: int
    total_count: int
    changed_count: int
    conflict_count: int
    unchanged_count: int
    affected_report_count: int
    items: list[OutputPersonTypePreviewItemOut]
    items_truncated: bool
    status: str
    expires_at: datetime


class OutputPersonTypeConfirmIn(Schema):
    idempotency_key: UUID


class OutputPersonTypeApplyOut(Schema):
    id: UUID
    status: str
    updated_count: int
    conflict_count: int
    affected_report_count: int
