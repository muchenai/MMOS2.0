"""Contract for the candidate register and training details."""

from datetime import datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from .candidate_sample_schemas import LocalTrainingRow


class CandidatePageQuery(Schema):
    page: int = Field(default=1, ge=1, le=100_000)
    page_size: int = Field(default=20, ge=1, le=100)
    q: str = Field(default="", max_length=128)
    role: str = Field(default="", max_length=240)
    work_location: str = Field(default="", max_length=240)
    project: str = Field(default="", max_length=240)
    recruiter: str = Field(default="", max_length=240)
    first_day: Literal["pending", "training", "passed", "eliminated"] | None = None
    result: Literal["pending", "passed", "eliminated", "reserve"] | None = None


class CandidateRow(LocalTrainingRow):
    formal: bool
    employee_no: str | None
    work_location: str | None
    recruiter: str | None
    source_issues: list[str]
    last_source_read_at: datetime | None
    has_onboarding: bool
    can_issue_material_link: bool
    can_retry_training_link: bool


class CandidateDetail(CandidateRow):
    source: dict[str, str | None] | None
    mapping_version: int | None
    number_verified_at: datetime | None
    training_scope_version: str | None


class CandidatePage(Schema):
    total: int
    page: int
    page_size: int
    items: list[CandidateRow]
