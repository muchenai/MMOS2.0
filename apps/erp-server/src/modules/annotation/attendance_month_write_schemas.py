from datetime import datetime
from typing import Literal
from uuid import UUID

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema


class AttendanceMonthEnsureInput(StrictSchema):
    owner_pm_id: int = Field(gt=0)
    month: str = Field(pattern=r"^\d{4}-\d{2}$")


class AttendanceMonthCreateInput(AttendanceMonthEnsureInput):
    source_url: str = Field(min_length=1, max_length=2048)
    idempotency_key: UUID


class AttendanceMonthVersionInput(StrictSchema):
    version: int = Field(gt=0)


class AttendanceMonthRemovalInput(StrictSchema):
    id: int = Field(gt=0)
    version: int = Field(gt=0)


class AttendanceMonthConfirmInput(AttendanceMonthVersionInput):
    preview_token: str = Field(min_length=1, max_length=64)
    remove_effective_rows: list[AttendanceMonthRemovalInput] = Field(
        default_factory=list, max_length=10000
    )
    exclude_errors: bool = False
    idempotency_key: UUID


class AttendanceMonthFillInput(StrictSchema):
    target_kind: Literal["PROJECT", "DEPARTMENT"]
    target_id: int = Field(gt=0)
    rows: list[dict] = Field(min_length=1, max_length=10000)
    idempotency_key: UUID


class AttendanceMonthEditInput(AttendanceMonthVersionInput):
    values: dict
    idempotency_key: UUID


class AttendanceMonthReviewInput(AttendanceMonthVersionInput):
    decision: Literal["APPROVE", "RETURN"]
    reason: str = Field(default="", max_length=1000)
    idempotency_key: UUID


class AttendanceMonthRetryInput(AttendanceMonthVersionInput):
    idempotency_key: UUID


class AttendanceMonthValuesOut(Schema):
    employee_type: str | None = None
    wage_days: str | None = None
    attendance_days: str | None = None
    performance_amount: str | None = None
    extra_amount: str | None = None
    remarks: str | None = None


class AttendanceMonthCandidateOut(Schema):
    id: int
    ordinal: int
    target_kind: str
    target_id: int | None
    target_name: str
    person_id: int | None
    employee_no: str
    name: str
    action: str
    errors: list[str]
    values: AttendanceMonthValuesOut | None
    raw_values: dict | None = None
    expected_effective_id: int | None
    expected_effective_version: int | None


class AttendanceMonthMissingOut(Schema):
    id: int
    version: int
    target_kind: str
    target_id: int
    target_name: str
    person_id: int
    employee_no: str
    name: str
    values: AttendanceMonthValuesOut | None


class AttendanceMonthChangeOut(Schema):
    id: int
    month_id: int
    owner_pm_id: int
    owner_pm_name: str
    month: str
    actor_id: int
    actor_name: str
    kind: str
    is_replaced: bool = False
    status: str
    submitted_at: datetime
    late: bool
    version: int
    source_url: str
    preview_token: str
    valid_count: int
    error_count: int
    error_code: str
    header_error_columns: list[str]
    rows: list[AttendanceMonthCandidateOut]
    missing_records: list[AttendanceMonthMissingOut]
    can_confirm: bool
    can_review: bool
    can_retry: bool
    can_cancel: bool = False
    review_reason: str
    reviewed_at: datetime | None


class AttendanceMonthCancelOut(Schema):
    id: int
    status: str
    version: int


class AttendanceMonthHistoryOut(Schema):
    id: int
    actor_id: int
    actor_name: str
    submitted_at: datetime
    kind: str
    is_replaced: bool = False
    status: str
    valid_count: int
    error_count: int
    late: bool
    version: int
