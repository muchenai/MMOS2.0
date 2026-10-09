from datetime import date
from typing import Literal

from pydantic import Field

from erp_server.business import NonEmpty, StrictSchema


class PersonInput(StrictSchema):
    employee_no: NonEmpty = Field(max_length=64)
    name: NonEmpty = Field(max_length=128)
    status: Literal["ACTIVE", "INACTIVE"] = "ACTIVE"


class PersonUpdateInput(StrictSchema):
    employee_no: NonEmpty = Field(default=None, max_length=64)
    name: NonEmpty = Field(default=None, max_length=128)
    status: Literal["ACTIVE", "INACTIVE"] = Field(default=None)


class MinimalOption(StrictSchema):
    id: int
    name: str


class AssignmentOptions(StrictSchema):
    departments: list[MinimalOption]
    positions: list[MinimalOption]
    managers: list[MinimalOption]


class PersonOut(PersonInput):
    person_id: int
    person_type: str
    employee_no: str | None
    status: str
    employment_status: Literal["EMPLOYED", "LEAVING", "LEFT"] | None = None
    organization_id: int | None
    position_id: int | None
    position_name: str | None = None
    manager_id: int | None


class PeoplePage(StrictSchema):
    items: list[PersonOut]
    count: int


class AssignmentInput(StrictSchema):
    organization_id: int = Field(gt=0)
    position_id: int | None = Field(default=None, gt=0)
    manager_id: int | None = Field(default=None, gt=0)
    reason: str = Field(min_length=1, max_length=1000)


class AssignmentOut(StrictSchema):
    assignment_id: int
    organization_id: int
    position_id: int | None
    manager_id: int | None
    effective_from: date
    effective_to: date | None
    status: str
    changed_by_id: int | None
    change_reason: str


class AssignmentHistoryEntry(AssignmentOut):
    organization_name: str
    position_name: str | None
    manager_name: str | None


class AssignmentHistoryPage(StrictSchema):
    items: list[AssignmentHistoryEntry]
