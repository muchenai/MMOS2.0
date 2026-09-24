from ninja import Schema


class DepartmentCreate(Schema):
    organization_code: str
    organization_name: str
    parent_id: int
    status: str = "ACTIVE"


class DepartmentPatch(Schema):
    organization_code: str | None = None
    organization_name: str | None = None
    parent_id: int | None = None
    status: str | None = None


class DepartmentOut(Schema):
    id: int
    organization_code: str
    organization_name: str
    organization_type: str
    parent_id: int | None
    status: str


class PositionCreate(Schema):
    position_code: str
    position_name: str
    company_id: int
    status: str = "ACTIVE"


class PositionPatch(Schema):
    position_code: str | None = None
    position_name: str | None = None
    company_id: int | None = None
    status: str | None = None


class PositionOut(Schema):
    id: int
    position_code: str
    position_name: str
    company_id: int
    status: str


class AssignmentSummaryItem(Schema):
    person_id: int
    employee_no: str | None
    name: str
    department_id: int
    department_name: str
    position_name: str | None


class AssignmentSummaryPage(Schema):
    total: int
    items: list[AssignmentSummaryItem]
