"""历史任职补录契约，未知值保留空值并进入核对。"""

from datetime import date, datetime
from typing import Literal

from pydantic import Field, StrictInt

from erp_server.business import StrictSchema


class HistoricalAssignmentReference(StrictSchema):
    id: StrictInt | None = Field(default=None, gt=0)
    name: str = Field(default="", max_length=128)


class HistoricalAssignmentSnapshot(StrictSchema):
    department: HistoricalAssignmentReference = Field(default_factory=HistoricalAssignmentReference)
    position: HistoricalAssignmentReference = Field(default_factory=HistoricalAssignmentReference)
    work_location: HistoricalAssignmentReference = Field(
        default_factory=HistoricalAssignmentReference
    )
    manager: HistoricalAssignmentReference = Field(default_factory=HistoricalAssignmentReference)


class HistoricalAssignmentInput(StrictSchema):
    source_reference: str = Field(min_length=1, max_length=500, pattern=r"\S")
    evidence_reference: str = Field(default="", max_length=2000)
    effective_from: date | None = None
    effective_to: date | None = None
    before: HistoricalAssignmentSnapshot | None = Field(
        default_factory=HistoricalAssignmentSnapshot
    )
    after: HistoricalAssignmentSnapshot = Field(default_factory=HistoricalAssignmentSnapshot)
    reason: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    expected_assignment_version: StrictInt = Field(ge=0)
    expected_record_version: StrictInt | None = Field(default=None, ge=1)


class HistoricalAssignmentReceipt(StrictSchema):
    id: int
    person_id: int
    assignment_id: int | None
    record_version: int
    source_reference: str
    evidence_reference: str
    effective_from: date | None
    effective_to: date | None
    before: HistoricalAssignmentSnapshot | None
    after: HistoricalAssignmentSnapshot
    reason: str
    status: Literal["REVIEW_REQUIRED", "APPLIED"]
    review_issues: list[str]
    updated_at: datetime


class HistoricalAssignmentPage(StrictSchema):
    assignment_version: int
    items: list[HistoricalAssignmentReceipt]


class HistoricalAssignmentOptionQuery(StrictSchema):
    kind: Literal["department", "position", "work_location", "manager"]
    search: str = Field(default="", max_length=100)


class HistoricalAssignmentOption(StrictSchema):
    id: int
    name: str
