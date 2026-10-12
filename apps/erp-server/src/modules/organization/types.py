"""组织公开服务命令；不接收任意模型字段。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class CompanyCommand:
    name: str
    status: str = "ACTIVE"
    expected_version: int | None = None


@dataclass(frozen=True)
class DepartmentCommand:
    name: str
    company_id: int
    parent_id: int
    status: str = "ACTIVE"
    expected_version: int | None = None


@dataclass(frozen=True)
class PositionCommand:
    name: str
    company_id: int
    status: str = "ACTIVE"
    expected_version: int | None = None
