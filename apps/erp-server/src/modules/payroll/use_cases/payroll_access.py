"""薪资体系一期独立权限校验。

严格与普通人事、项目经理（PM）、PA、PMO 权限隔离：
- GRANULAR 模式下必须显式授予对应 `payroll.*` 权限（scope == "all"），超级管理员例外；
- LEGACY 模式下仅限超级管理员或显式持有对应 Django 权限；
- 不得根据 `hr.view_people` / `hr.manage_people` / `annotation.view_project` 等放行。
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db.models import Q

from erp_server.payroll_permissions import COMPLETION_CODES
from modules.iam.models import PermissionScope, UserPersonLink
from modules.iam.services import (
    authorization_read_scope,
    business_all_scope_person_ids,
    business_permission_dependencies,
    business_permission_scope,
    business_permissions_enabled,
    interactive_user,
)

PERM_MONTHLY_SALARY_TRIAL = "payroll.view_monthly_salary_trial"
PERM_MANAGE_ADJUSTMENTS = "payroll.manage_monthly_salary_adjustments"
PERM_MANAGE_STATUTORY = "payroll.manage_statutory_imports"
PERM_CONFIRM_STATUTORY = "payroll.confirm_statutory_imports"
PERM_VIEW_ENTITIES = "payroll.view_payroll_entities"
PERM_MANAGE_ENTITIES = "payroll.manage_payroll_entities"
PERM_VIEW_PROFILES = "payroll.view_salary_profiles"
PERM_MANAGE_PROFILES = "payroll.manage_salary_profiles"
PERM_CHANGE_BANK_CARD = "payroll.change_payroll_bank_card"
PERM_MANAGE_SPECIAL_COST = "payroll.manage_special_cost_plans"
PERM_EXPORT_SENSITIVE = "payroll.export_sensitive_payroll"
PERM_VIEW_ATTENDANCE_FUSION = "payroll.view_attendance_fusion"
PERM_MANAGE_ATTENDANCE_FUSION = "payroll.manage_attendance_fusion"
PERM_VIEW_SUBSIDY_LEDGERS = "payroll.view_subsidy_ledgers"
PERM_MANAGE_SUBSIDY_LEDGERS = "payroll.manage_subsidy_ledgers"
PERM_VIEW_COMMISSION_LEDGERS = "payroll.view_commission_ledgers"
PERM_MANAGE_COMMISSION_LEDGERS = "payroll.manage_commission_ledgers"
PERM_VIEW_SOCIAL_SECURITY = "payroll.view_social_security"
PERM_MANAGE_SOCIAL_SECURITY = "payroll.manage_social_security"
PERM_VIEW_COST_GRADE_STANDARDS = "payroll.view_cost_grade_standards"
PERM_MANAGE_COST_GRADE_STANDARDS = "payroll.manage_cost_grade_standards"
PERM_VIEW_COST_GRADE_MAPPINGS = "payroll.view_cost_grade_mappings"
PERM_PUBLISH_COST_GRADE_REEVALUATION = "payroll.publish_cost_grade_reevaluation"

ALL_PAYROLL_FOUNDATION_PERMS = (
    *sorted(COMPLETION_CODES),
    PERM_MONTHLY_SALARY_TRIAL,
    PERM_MANAGE_ADJUSTMENTS,
    PERM_MANAGE_STATUTORY,
    PERM_CONFIRM_STATUTORY,
    PERM_VIEW_ENTITIES,
    PERM_MANAGE_ENTITIES,
    PERM_VIEW_PROFILES,
    PERM_MANAGE_PROFILES,
    PERM_CHANGE_BANK_CARD,
    PERM_MANAGE_SPECIAL_COST,
    PERM_EXPORT_SENSITIVE,
    PERM_VIEW_ATTENDANCE_FUSION,
    PERM_MANAGE_ATTENDANCE_FUSION,
    PERM_VIEW_SUBSIDY_LEDGERS,
    PERM_MANAGE_SUBSIDY_LEDGERS,
    PERM_VIEW_COMMISSION_LEDGERS,
    PERM_MANAGE_COMMISSION_LEDGERS,
    PERM_VIEW_SOCIAL_SECURITY,
    PERM_MANAGE_SOCIAL_SECURITY,
    PERM_VIEW_COST_GRADE_STANDARDS,
    PERM_MANAGE_COST_GRADE_STANDARDS,
    PERM_VIEW_COST_GRADE_MAPPINGS,
    PERM_PUBLISH_COST_GRADE_REEVALUATION,
)


def _active_actor(actor):
    user = interactive_user(actor)
    if user is None:
        raise PermissionDenied
    return user


def _user_has_payroll_permission(user, code: str) -> bool:
    if user.is_superuser:
        return True
    required = (code, *business_permission_dependencies(code))
    if business_permissions_enabled():
        return all(business_permission_scope(user, item) == "all" for item in required)
    return user.has_perms(required)


def has_payroll_permission(actor, code: str) -> bool:
    user = interactive_user(actor)
    return user is not None and _user_has_payroll_permission(user, code)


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


@authorization_read_scope
def payroll_foundation_capabilities(actor) -> dict[str, bool]:
    # 在本次查询内复用同一份用户权限。下次调用重新读取，确保撤权立即生效。
    user = interactive_user(actor)
    if user is None:
        return {code: False for code in ALL_PAYROLL_FOUNDATION_PERMS}
    return {code: _user_has_payroll_permission(user, code) for code in ALL_PAYROLL_FOUNDATION_PERMS}


def can_manage_attendance_fusion(actor) -> bool:
    return has_payroll_permission(actor, PERM_MANAGE_ATTENDANCE_FUSION)


def can_manage_subsidy_ledgers(actor) -> bool:
    return has_payroll_permission(actor, PERM_MANAGE_SUBSIDY_LEDGERS)


def can_manage_commission_ledgers(actor) -> bool:
    return has_payroll_permission(actor, PERM_MANAGE_COMMISSION_LEDGERS)


def can_manage_social_security(actor) -> bool:
    return has_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)


@authorization_read_scope
def payroll_permission_recipient_user_ids(*codes: str) -> list[int]:
    """解析具备任一指定薪资权限的活跃交互用户 ID（SQL 预筛 + 授权读域复核，避免 N+1）。"""
    clean_codes = tuple(dict.fromkeys(c for c in codes if c))
    if not clean_codes:
        return []

    User = get_user_model()
    base_qs = User.objects.filter(is_active=True, is_integration_principal=False)
    superuser_ids: set[int] = set(base_qs.filter(is_superuser=True).values_list("pk", flat=True))

    if business_permissions_enabled():
        granted_person_ids: set[int] = set()
        for code in clean_codes:
            app_label, codename = code.split(".", 1)
            has_granular_grant = PermissionScope.objects.filter(
                permission__content_type__app_label=app_label,
                permission__codename=codename,
                effect="allow",
                scope="all",
                is_active=True,
                is_legacy_source=False,
            ).exists()
            if not has_granular_grant:
                continue
            required = (code, *business_permission_dependencies(code))
            granted_person_ids.update(business_all_scope_person_ids(required))
        granted_user_ids: set[int] = set()
        if granted_person_ids:
            granted_user_ids.update(
                UserPersonLink.objects.filter(
                    person_id__in=granted_person_ids,
                    user__is_active=True,
                    user__is_integration_principal=False,
                ).values_list("user_id", flat=True)
            )
        candidate_ids = superuser_ids | granted_user_ids
        if not candidate_ids:
            return []
        candidates = list(
            base_qs.filter(pk__in=candidate_ids).only(
                "id", "is_superuser", "is_active", "is_integration_principal"
            )
        )
        # business_all_scope_person_ids 已在同一批次内完整核验 GRANULAR 授权图与前置依赖，
        # 此处仅校验交互账号有效性，避免按人数重复加载全库组织与授权图。
        return sorted(u.pk for u in candidates if interactive_user(u) is not None)

    perm_q = Q()
    for code in clean_codes:
        app_label, codename = code.split(".", 1)
        perm_q |= Q(
            user_permissions__content_type__app_label=app_label,
            user_permissions__codename=codename,
        ) | Q(
            groups__permissions__content_type__app_label=app_label,
            groups__permissions__codename=codename,
        )
    candidate_ids = superuser_ids | set(
        base_qs.filter(perm_q).values_list("pk", flat=True).distinct()
    )
    if not candidate_ids:
        return []

    candidates = list(
        base_qs.filter(pk__in=candidate_ids).only(
            "id", "is_superuser", "is_active", "is_integration_principal"
        )
    )
    return sorted(
        u.pk for u in candidates if any(has_payroll_permission(u, code) for code in clean_codes)
    )
