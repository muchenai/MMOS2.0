"""标注项目全流程的用例、事务、权限校验和跨模块公开服务。"""

from .use_cases.access import capabilities
from .use_cases.catalog import (
    customers,
    options,
    requirement_detail,
    requirements,
    save_customer,
    save_requirement,
)
from .use_cases.creation import create_project
from .use_cases.preflight import project_v1_preflight
from .use_cases.projects import (
    project_detail,
    project_history,
    projects,
    reassign_project,
    update_project,
    void_project,
)

__all__ = [
    "capabilities",
    "customers",
    "options",
    "requirement_detail",
    "requirements",
    "save_customer",
    "save_requirement",
    "create_project",
    "project_detail",
    "project_history",
    "projects",
    "reassign_project",
    "update_project",
    "void_project",
    "project_v1_preflight",
]
