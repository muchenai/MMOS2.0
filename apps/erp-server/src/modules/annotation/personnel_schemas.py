from datetime import date

from ninja import Schema
from pydantic import Field


class ProjectPersonnelOut(Schema):
    key: str
    employee_no: str
    name: str
    position: str
    member_type: str = "INTERNAL"
    external_subject_id: int | None = None
    identity_status: str | None = None
    current_member: bool = False
    roles: list[str]
    sources: list[str] = Field(default_factory=list)
    work_types: list[str] = Field(default_factory=list)
    first_work_date: date | None = None
    last_work_date: date | None = None
