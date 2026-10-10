from typing import Literal

from pydantic import Field

from erp_server.business import NonEmpty, StrictSchema


class OrganizationInput(StrictSchema):
    organization_name: NonEmpty = Field(max_length=128)
    parent_id: int | None = Field(default=None, gt=0)
    status: Literal["ACTIVE", "INACTIVE"] = "ACTIVE"


class OrganizationOut(OrganizationInput):
    organization_id: int
    organization_code: str
    organization_type: str


class OrganizationUpdateInput(StrictSchema):
    organization_name: NonEmpty = Field(default=None, max_length=128)
    parent_id: int | None = Field(default=None, gt=0)
    status: Literal["ACTIVE", "INACTIVE"] = Field(default=None)


class DepartmentOption(StrictSchema):
    id: int
    name: str


class PositionInput(StrictSchema):
    position_name: NonEmpty = Field(max_length=128)
    organization_id: int = Field(gt=0)
    status: Literal["ACTIVE", "INACTIVE"] = "ACTIVE"


class PositionUpdateInput(StrictSchema):
    position_name: NonEmpty = Field(default=None, max_length=128)
    organization_id: int = Field(default=None, gt=0)
    status: Literal["ACTIVE", "INACTIVE"] = Field(default=None)


class PositionOut(PositionInput):
    position_id: int
    position_code: str
    position_type: str
