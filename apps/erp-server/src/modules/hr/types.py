"""HR 公开命令：明确 ID、版本及请求键，不按姓名推断任职。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class AssignmentCommand:
    company_id: int
    department_id: int
    position_id: int | None
    manager_id: int | None
    expected_version: int
    idempotency_key: str
    reason: str


@dataclass(frozen=True)
class DirectoryPersonCommand:
    """Worker 传入明确本地 ID 和旧值证据；不接受外部 ID、账号或就业状态。"""

    company_id: int
    employee_no: str
    name: str
    department_id: int
    position_id: int | None
    idempotency_key: str
    person_id: int | None = None
    expected_version: int | None = None
    before_name: str | None = None
    before_department_id: int | None = None
    before_position_id: int | None = None


@dataclass(frozen=True)
class DirectoryPersonResult:
    person_id: int
    assignment_id: int
    result_version: int
    changed: bool
