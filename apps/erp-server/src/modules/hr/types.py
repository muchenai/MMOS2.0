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
