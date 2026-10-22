from typing import Annotated, Literal

from ninja import Schema
from pydantic import Field, field_validator

from erp_server.business import StrictSchema


class GroupConfigurationInput(StrictSchema):
    version: int = Field(ge=0)
    idempotency_key: str = Field(min_length=1, max_length=128)
    enabled: bool
    person_ids: list[Annotated[int, Field(gt=0, strict=True)]] = Field(max_length=50)
    department_ids: list[Annotated[int, Field(gt=0, strict=True)]] = Field(max_length=50)

    @field_validator("person_ids", "department_ids")
    @classmethod
    def unique_ids(cls, value):
        return sorted(set(value))


class GroupOption(Schema):
    id: int
    label: str


class GroupConfigurationOut(Schema):
    sync_config_id: int
    company_id: int
    company_name: str
    app_id: str
    tenant_name: str
    enabled: bool
    version: int
    person_ids: list[int]
    department_ids: list[int]
    people: list[GroupOption]
    departments: list[GroupOption]
    execution_enabled: bool


class GroupConfigurationOptions(Schema):
    people: list[GroupOption]
    departments: list[GroupOption]


class ProjectGroupResult(Schema):
    excluded_member_count: int = 0
    request_id: str | None
    state: Literal["PENDING", "RUNNING", "SUCCEEDED", "FAILED", "UNKNOWN"] | None
    group_name: str
    chat_id: str
    reason: str
    member_count: int
    verified_member_count: int
