"""薪资体系一期独立权限校验。

严格与普通人事、项目经理（PM）、PA、PMO 权限隔离：
- GRANULAR 模式下必须显式授予对应 `payroll.*` 权限（scope == "all"），超级管理员例外；
- LEGACY 模式下仅限超级管理员或显式持有对应 Django 权限；
- 不得根据 `hr.view_people` / `hr.manage_people` / `annotation.view_project` 等放行。
"""

from __future__ import annotations

from django.core.exceptions import PermissionDenied

from modules.iam.services import (
    business_permission_dependencies,
    business_permission_scope,
    business_permissions_enabled,
    interactive_user,
)

PERM_VIEW_ENTITIES = "payroll.view_payroll_entities"
PERM_MANAGE_ENTITIES = "payroll.manage_payroll_entities"
PERM_VIEW_PROFILES = "payroll.view_salary_profiles"
PERM_MANAGE_PROFILES = "payroll.manage_salary_profiles"
PERM_CHANGE_BANK_CARD = "payroll.change_payroll_bank_card"
PERM_MANAGE_SPECIAL_COST = "payroll.manage_special_cost_plans"
PERM_EXPORT_SENSITIVE = "payroll.export_sensitive_payroll"
PERM_VIEW_ATTENDANCE_FUSION = "payroll.view_attendance_fusion"
PERM_MANAGE_ATTENDANCE_FUSION = "payroll.manage_attendance_fusion"

ALL_PAYROLL_FOUNDATION_PERMS = (
    PERM_VIEW_ENTITIES,
    PERM_MANAGE_ENTITIES,
    PERM_VIEW_PROFILES,
    PERM_MANAGE_PROFILES,
    PERM_CHANGE_BANK_CARD,
    PERM_MANAGE_SPECIAL_COST,
    PERM_EXPORT_SENSITIVE,
    PERM_VIEW_ATTENDANCE_FUSION,
    PERM_MANAGE_ATTENDANCE_FUSION,
)


def _active_actor(actor):
    user = interactive_user(actor)
    if user is None:
        raise PermissionDenied
    return user


def _has_single_payroll_permission(user, code: str) -> bool:
    if user.is_superuser:
        return True
    if business_permissions_enabled():
        return business_permission_scope(user, code) == "all"
    return user.has_perm(code)


def has_payroll_permission(actor, code: str) -> bool:
    user = interactive_user(actor)
    if user is None:
        return False
    if user.is_superuser:
        return True
    if not _has_single_payroll_permission(user, code):
        return False
    return all(
        _has_single_payroll_permission(user, dep) for dep in business_permission_dependencies(code)
    )


def require_payroll_permission(actor, code: str):
    user = _active_actor(actor)
    if not has_payroll_permission(user, code):
        raise PermissionDenied
    return user


def require_any_payroll_permission(actor, *codes: str):
    user = _active_actor(actor)
    if not any(has_payroll_permission(user, code) for code in codes):
        raise PermissionDenied
    return user


def payroll_foundation_capabilities(actor) -> dict[str, bool]:
    user = interactive_user(actor)
    if user is None:
        return {code: False for code in ALL_PAYROLL_FOUNDATION_PERMS}
    return {code: has_payroll_permission(user, code) for code in ALL_PAYROLL_FOUNDATION_PERMS}


def can_manage_attendance_fusion(actor) -> bool:
    return has_payroll_permission(actor, PERM_MANAGE_ATTENDANCE_FUSION)
