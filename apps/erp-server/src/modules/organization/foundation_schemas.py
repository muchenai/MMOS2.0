"""组织管理初版的表单约束；这里仅描述允许提交什么。"""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt, model_validator

from erp_server.business import StrictSchema

from .schemas import CompanyResourceCommandInput, OrganizationInput


class DepartmentProfileInput(OrganizationInput):
    # 一次表单提交包括基础资料和配置，任何一步失败都不保存。
    sort_order: StrictInt = Field(default=0, ge=0, le=1000000)
    remarks: str = Field(default="", max_length=1000)
    manager_user_id: StrictInt | None = Field(default=None, gt=0)
    idempotency_key: UUID | None = None


class PositionProfileInput(CompanyResourceCommandInput):
    department_id: StrictInt = Field(gt=0)
    default_manager_id: StrictInt | None = Field(default=None, gt=0)
    validity_mode: Literal["DATE_RANGE", "ALWAYS_ENABLED", "ALWAYS_DISABLED"]
    valid_from: date | None = None
    valid_until: date | None = None
    idempotency_key: UUID | None = None

    @model_validator(mode="after")
    def dates(self):
        # 与地点采用同样规则，不把小时、时区当成日期范围。
        from .use_cases.resource_validity import ValidityMode, resource_is_selectable

        resource_is_selectable(
            business_enabled=self.status == "ACTIVE",
            mode=ValidityMode(self.validity_mode),
            business_day=date.today(),
            valid_from=self.valid_from,
            valid_until=self.valid_until,
        )
        return self


class StructureDeleteInput(StrictSchema):
    expected_version: StrictInt = Field(ge=0)


class StructureDeleted(StrictSchema):
    deleted: bool


class ManagerOption(StrictSchema):
    person_id: int
    employee_no: str
    name: str
    user_id: int | None


class DepartmentInitializationInput(StrictSchema):
    company_id: StrictInt = Field(gt=0)
    apply: StrictBool = False
    fingerprint: str | None = Field(default=None, min_length=64, max_length=64)


class DepartmentInitializationItem(StrictSchema):
    name: str
    parent_name: str | None
    action: Literal["CREATE", "KEEP", "REVIEW_REQUIRED"]


class DepartmentInitializationOut(StrictSchema):
    fingerprint: str
    applied: bool
    items: list[DepartmentInitializationItem]
