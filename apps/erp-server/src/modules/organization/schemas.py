from datetime import date
from typing import Literal

from pydantic import Field, StrictInt

from erp_server.business import NonEmpty, StrictSchema


class CompanyInput(StrictSchema):
    name: NonEmpty = Field(max_length=128)
    status: Literal["ACTIVE", "INACTIVE"] = "ACTIVE"


class CompanyCommandInput(CompanyInput):
    expected_version: StrictInt | None = Field(default=None, ge=0)


class CompanyResourceCommandInput(CompanyCommandInput):
    company_id: StrictInt = Field(gt=0)


class DepartmentCommandInput(CompanyResourceCommandInput):
    parent_id: StrictInt = Field(gt=0)


class CompanyUpdateInput(StrictSchema):
    name: NonEmpty = Field(default=None, max_length=128)
    status: Literal["ACTIVE", "INACTIVE"] = Field(default=None)
    expected_version: StrictInt = Field(ge=0)


class CompanyOut(CompanyInput):
    id: int = Field(validation_alias="organization_id")
    name: str = Field(validation_alias="organization_name")
    code: str = Field(validation_alias="organization_code")
    version: int


class OrganizationInput(DepartmentCommandInput):
    pass


class OrganizationOut(StrictSchema):
    organization_name: NonEmpty = Field(max_length=128)
    parent_id: int | None = Field(default=None, gt=0)
    status: Literal["ACTIVE", "INACTIVE"] = "ACTIVE"

    sort_order: int = 0
    remarks: str = ""
    manager_user_id: int | None = None
    manager_display_name: str | None = Field(
        default=None, validation_alias="manager_user.logingrant.display_name"
    )
    organization_id: int
    organization_code: str
    organization_type: str
    company_id: int | None
    company_name: str | None = Field(default=None, validation_alias="company.organization_name")
    version: int


class OrganizationUpdateInput(StrictSchema):
    company_id: StrictInt = Field(gt=0)
    expected_version: StrictInt = Field(ge=0)
    name: NonEmpty = Field(default=None, max_length=128)
    parent_id: StrictInt = Field(default=None, gt=0)
    status: Literal["ACTIVE", "INACTIVE"] = Field(default=None)


class DepartmentOption(StrictSchema):
    id: int
    name: str
    company_id: int
    kind: Literal["COMPANY", "DEPARTMENT"]
    version: int


class PositionInput(CompanyResourceCommandInput):
    pass


class PositionUpdateInput(StrictSchema):
    company_id: StrictInt = Field(gt=0)
    expected_version: StrictInt = Field(ge=0)
    name: NonEmpty = Field(default=None, max_length=128)
    status: Literal["ACTIVE", "INACTIVE"] = Field(default=None)


class PositionOut(StrictSchema):
    department_id: int | None = None
    department_name: str | None = Field(
        default=None, validation_alias="department.organization_name"
    )
    default_manager_id: int | None = None
    validity_mode: str = ""
    valid_from: date | None = None
    valid_until: date | None = None
    key_position_type: str = ""
    bonus_level: str = ""
    position_name: str
    status: Literal["ACTIVE", "INACTIVE"]
    # 扩展阶段保留历史列；新公司职位不要求归属旧部门。
    organization_id: int | None
    position_id: int
    position_code: str
    position_type: str
    company_id: int | None
    company_name: str | None = Field(default=None, validation_alias="company.organization_name")
    version: int
