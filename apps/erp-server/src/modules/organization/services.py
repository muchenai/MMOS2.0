"""公司、部门、岗位等组织结构的公开服务。"""

from .use_cases.catalog import (
    list_departments,
    list_positions,
    save_department,
    save_position,
)


def list_assignment_summaries(
    actor, *, department_id: int | None = None, limit: int = 50, offset: int = 0
) -> dict:
    from modules.hr import services as hr_services

    return hr_services.organization_assignment_summary(
        actor, department_id=department_id, limit=limit, offset=offset
    )


__all__ = [
    "list_assignment_summaries",
    "list_departments",
    "list_positions",
    "save_department",
    "save_position",
]
