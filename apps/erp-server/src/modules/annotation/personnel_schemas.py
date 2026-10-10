from ninja import Schema


class ProjectPersonnelOut(Schema):
    key: str
    employee_no: str
    name: str
    position: str
    roles: list[str]
