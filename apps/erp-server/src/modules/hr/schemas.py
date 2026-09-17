from typing import Literal

from pydantic import Field

from erp_server.business import NonEmpty, StrictSchema


class PersonInput(StrictSchema):
    employee_no: NonEmpty = Field(max_length=64)
    name: NonEmpty = Field(max_length=128)
    status: Literal["ACTIVE", "INACTIVE"] = "ACTIVE"


class PersonOut(PersonInput):
    person_id: int
    person_type: str
    employee_no: str | None
    status: str


class PeoplePage(StrictSchema):
    items: list[PersonOut]
    count: int
