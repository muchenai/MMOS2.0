from datetime import datetime
from typing import Literal

from pydantic import Field

from erp_server.business import StrictSchema


class DepartmentPreview(StrictSchema):
    external_id: str
    name: str
    parent_external_id: str
    classification: str
    organization_id: int | None
    decision: str


class UserPreview(StrictSchema):
    open_id: str
    employee_no: str
    name: str
    status: str
    department_ids: list[str]
    job_title: str
    classification: str
    person_id: int | None
    decision: str
    chosen_department_id: str | None
    chosen_position_id: int | None
    chosen_position_name: str | None


class DirectoryBatchOut(StrictSchema):
    id: int
    status: str
    mode: str
    tenant_key: str
    requested_by_id: int | None
    confirmed_by_id: int | None
    confirmed_at: datetime | None
    error_code: str
    created_at: datetime
    scope: dict
    summary: dict[str, int]
    account_sync: dict | None = None
    departments: list[DepartmentPreview]
    items: list[UserPreview]


class ItemResolution(StrictSchema):
    action: Literal["IMPORT", "SKIP"]
    department_id: str | None = None
    position_id: int | None = Field(default=None, gt=0)
    position_name: str | None = Field(default=None, max_length=128)


class DepartmentResolution(StrictSchema):
    action: Literal["CREATE", "USE"]
    organization_id: int | None = Field(default=None, gt=0)
