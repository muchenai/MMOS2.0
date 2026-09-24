"""公司、部门、岗位等组织结构的公开服务。"""

from .use_cases.catalog import (
    list_departments,
    list_positions,
    save_department,
    save_position,
)

__all__ = ["list_departments", "list_positions", "save_department", "save_position"]
