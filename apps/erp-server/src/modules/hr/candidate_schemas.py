"""Contract for the candidate register and training details."""

from datetime import date, datetime
from typing import Any, Literal

from ninja import Schema
from pydantic import Field

from .candidate_sample_schemas import LocalTrainingRow
from .project_training_schemas import ProjectTrainingOut


class CandidatePageQuery(Schema):
    page: int = Field(default=1, ge=1, le=100_000)
    page_size: int = Field(default=20, ge=1, le=100)
    q: str = Field(default="", max_length=128)
    role: str = Field(default="", max_length=240)
    work_location: str = Field(default="", max_length=240)
    project: str = Field(default="", max_length=240)
    recruiter: str = Field(default="", max_length=240)
    first_day: (
        Literal["pending", "training", "pre_abandoned", "abandoned", "passed", "eliminated"] | None
    ) = None
    result: Literal["pending", "passed", "eliminated", "reserve"] | None = None
    arrival_from: date | None = None
    arrival_to: date | None = None


class CandidateRow(LocalTrainingRow):
    training_flow: str = "legacy"
    configured_training_days: int | None = None
    project_training: ProjectTrainingOut | None = None
    formal: bool
    employee_no: str | None
    work_location: str | None
    recruiter: str | None
    source_issues: list[str]
    last_source_read_at: datetime | None
    has_onboarding: bool
    can_issue_material_link: bool
    can_retry_training_link: bool
    training_result: str | None = None
    source_training_result: str | None = None


class CandidateDetailField(Schema):
    key: str
    label: str
    value: Any = None
    source_value: Any = None
    redacted: bool = False
    source_field: bool = False


class CandidateDetailGroup(Schema):
    key: str
    label: str
    fields: list[CandidateDetailField]


class CandidateSourceRead(Schema):
    state: Literal["cached", "live", "failed"]
    read_at: datetime | None = None
    error_code: str | None = None


class CandidateDetail(CandidateRow):
    workExperienceSummary: str | None = Field(default=None, json_schema_extra={"readOnly": True})
    source: dict[str, Any] | None
    mapping_version: int | None
    number_verified_at: datetime | None
    training_scope_version: str | None
    detail_groups: list[CandidateDetailGroup]
    source_read: CandidateSourceRead


class CandidatePage(Schema):
    total: int
    page: int
    page_size: int
    items: list[CandidateRow]
