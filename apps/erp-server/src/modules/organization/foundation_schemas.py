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
    key_position_type: str | None = Field(default=None, max_length=128)
    bonus_level: str | None = Field(default=None, max_length=128)
    department_id: StrictInt = Field(gt=0)
    default_manager_id: StrictInt | None = Field(default=None, gt=0)
    validity_mode: Literal["DATE_RANGE", "ALWAYS_ENABLED", "ALWAYS_DISABLED"]
    valid_from: date | None = None
    valid_until: date | None = None
    idempotency_key: UUID | None = None

    @model_validator(mode="after")
    def dates(self):
        # 与地点采用同样规则，不把小时、时区当成日期范围。
        # 永久模式必须不带日期，时间段必须成对且有序。组合非法时在写库前返回 422，
        # 不能留给 position_validity_config_valid 约束兜底成 500。
        if self.validity_mode == "DATE_RANGE":
            if (
                self.valid_from is None
                or self.valid_until is None
                or self.valid_from > self.valid_until
            ):
                raise ValueError("时间段须填写有效起止日期，起日不能晚于止日")
        elif self.valid_from is not None or self.valid_until is not None:
            raise ValueError("永久模式不接受起止日期")
        return self


class StructureDeleteInput(StrictSchema):
    expected_version: StrictInt = Field(ge=0)


class PositionConfigurationOptions(StrictSchema):
    key_position_type: list[str]
    bonus_level: list[str]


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
