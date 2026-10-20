from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema


class GroupConfigurationInput(StrictSchema):
    version: int = Field(ge=0)
    idempotency_key: str = Field(min_length=1, max_length=128)
    enabled: bool
    ceo_person_id: int | None = Field(default=None, gt=0)
    pmo_department_id: int | None = Field(default=None, gt=0)


class GroupConfigurationOut(Schema):
    sync_config_id: int
    company_id: int
    company_name: str
    app_id: str
    tenant_name: str
    enabled: bool
    version: int
    ceo_person_id: int | None
    ceo_label: str
    pmo_department_id: int | None
    pmo_department_label: str
    execution_enabled: bool


class GroupOption(Schema):
    id: int
    label: str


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
