"""F02 交付部门范围与精确岗位成本路径映射配置（彻底消除模糊字符串匹配）。"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date

from django.core.exceptions import PermissionDenied
from django.db import connection
from ninja.errors import HttpError

from modules.iam.services import (
    authorization_read_scope,
    business_permission_scope,
    interactive_user,
    require_finance_workspace,
)
from modules.organization.models import Organization, Position

from ..models import (
    CostGradeDeliveryScopeItem,
    CostGradeDeliveryScopeVersion,
    CostGradePositionMapping,
)
from .cost_grade_baseline import (
    DEFAULT_DELIVERY_DEPARTMENT_NAMES,
    DEFAULT_POSITION_MAPPING_SPECS,
    INTERN_LABELS,
    MANAGEMENT_LABELS,
)
from .cost_grade_standards import parse_cost_month
from .december_cost_rates import DECEMBER
from .payroll_access import (
    PERM_MANAGE_COST_GRADE_STANDARDS,
    PERM_VIEW_COST_GRADE_MAPPINGS,
    PERM_VIEW_COST_GRADE_STANDARDS,
    has_payroll_permission,
)
from .position_cost_access import company_scope, cost_actor


def lock_cost_grade_mappings_schedule() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext('payroll.cost_grade_mappings'))")


def expand_organization_subtrees(
    roots: Iterable[tuple[int, bool]],
) -> set[int]:
    """一次查询展开全部交付根部门及其后代子树，避免 N+1 递归查询。"""
    root_list = list(roots)
    if not root_list:
        return set()
    expanded: set[int] = set()
    descend_roots: list[int] = []
    for org_id, include_descendants in root_list:
        expanded.add(org_id)
        if include_descendants:
            descend_roots.append(org_id)
    if not descend_roots:
        return expanded

    children_by_parent: dict[int | None, list[int]] = {}
    for org_id, parent_id in Organization.objects.filter(deleted_at__isnull=True).values_list(
        "organization_id", "parent_id"
    ):
        children_by_parent.setdefault(parent_id, []).append(org_id)

    stack = list(descend_roots)
    while stack:
        current = stack.pop()
        for child_id in children_by_parent.get(current, ()):
            if child_id not in expanded:
                expanded.add(child_id)
                stack.append(child_id)
    return expanded


def effective_delivery_scope(
    month: date,
) -> tuple[CostGradeDeliveryScopeVersion | None, list[CostGradeDeliveryScopeItem], set[int]]:
    """返回指定业务月生效的交付部门范围版本、根部门明细与展开后的完整部门 ID 集合。"""
    scope_ver = (
        CostGradeDeliveryScopeVersion.objects.filter(month__range=(DECEMBER, month))
        .order_by("-month")
        .first()
    )
    if scope_ver is None:
        return None, [], set()
    items = list(scope_ver.items.select_related("organization").order_by("organization_id"))
    expanded = expand_organization_subtrees(
        (item.organization_id, item.include_descendants) for item in items
    )
    return scope_ver, items, expanded


def effective_delivery_department_ids(month: date) -> set[int]:
    _, _, expanded = effective_delivery_scope(month)
    return expanded


def has_configured_delivery_scope(month: date | None = None) -> bool:
    qs = CostGradeDeliveryScopeVersion.objects.all()
    if month is not None:
        qs = qs.filter(month__range=(DECEMBER, max(DECEMBER, month.replace(day=1))))
    return qs.exists()


def effective_position_mappings_map(
    month: date, *, include_inactive: bool = False
) -> dict[int, CostGradePositionMapping]:
    """返回指定业务月每个岗位的最新映射；默认仅返回 is_active=True 的生效映射。"""
    rows = (
        CostGradePositionMapping.objects.filter(month__range=(DECEMBER, month))
        .select_related("position", "position__department", "position__organization")
        .order_by("position_id", "-month", "-pk")
        .distinct("position_id")
    )
    result: dict[int, CostGradePositionMapping] = {}
    for row in rows:
        if include_inactive or row.is_active:
            result[row.position_id] = row
    return result


def _normalize_department_name(name: str | None) -> str:
    return re.sub(r"[\s\u3000]+", "", name or "")


def _find_default_delivery_departments() -> list[Organization]:
    """按去除全部空白字符（含半角/全角空格）后的归一化名称匹配默认交付部门。"""
    targets = {
        normalized
        for name in DEFAULT_DELIVERY_DEPARTMENT_NAMES
        if (normalized := _normalize_department_name(name))
    }
    if not targets:
        return []
    candidates = Organization.objects.filter(
        organization_type="DEPARTMENT",
        deleted_at__isnull=True,
    ).order_by("organization_id")
    return [
        dept for dept in candidates if _normalize_department_name(dept.organization_name) in targets
    ]


def default_delivery_departments_list() -> list[dict]:
    """复用默认交付部门识别逻辑返回默认交付部门列表；未找到时返回空列表。"""
    return [
        {
            "organization_id": dept.organization_id,
            "organization_name": dept.organization_name,
            "include_descendants": True,
        }
        for dept in _find_default_delivery_departments()
    ]


def seed_default_cost_grade_mappings_for_month(month: date = DECEMBER) -> dict[str, int]:
    """幂等初始化指定月份的默认交付部门范围（AI数据交付中心）与精确岗位映射基线。"""
    delivery_roots = _find_default_delivery_departments()
    if not delivery_roots:
        return {"departments": 0, "mappings": 0}
    scope_ver, _ = CostGradeDeliveryScopeVersion.objects.get_or_create(
        month=month, defaults={"version": 1}
    )
    dept_count = 0
    for dept in delivery_roots:
        _, created = CostGradeDeliveryScopeItem.objects.get_or_create(
            scope_version=scope_ver,
            organization=dept,
            defaults={"include_descendants": True},
        )
        if created:
            dept_count += 1
    expanded = expand_organization_subtrees((dept.organization_id, True) for dept in delivery_roots)
    positions = list(Position.objects.filter(deleted_at__isnull=True).order_by("position_id"))
    mapping_count = 0
    for names, path_type, target_label, location_mode in DEFAULT_POSITION_MAPPING_SPECS:
        name_set = set(names)
        for pos in positions:
            pos_dept_id = pos.department_id or pos.organization_id
            if pos_dept_id not in expanded:
                continue
            if (pos.position_name or "").strip() not in name_set:
                continue
            if CostGradePositionMapping.objects.filter(
                month=month, position=pos, is_active=True
            ).exists():
                continue
            CostGradePositionMapping.objects.create(
                month=month,
                position=pos,
                path_type=path_type,
                target_label=target_label,
                location_mode=location_mode,
                is_active=True,
                version=1,
            )
            mapping_count += 1
    return {"departments": dept_count, "mappings": mapping_count}


def _can_read_mappings(actor) -> tuple[bool, bool]:
    user = interactive_user(actor)
    if user is None:
        raise PermissionDenied
    if user.is_superuser:
        return True, True
    can_edit = has_payroll_permission(user, PERM_MANAGE_COST_GRADE_STANDARDS)
    can_read = (
        can_edit
        or has_payroll_permission(user, PERM_VIEW_COST_GRADE_STANDARDS)
        or has_payroll_permission(user, PERM_VIEW_COST_GRADE_MAPPINGS)
    )
    if not can_read:
        try:
            checked = cost_actor(user)
            require_finance_workspace(checked)
            company_scope(checked)
            if business_permission_scope(checked, "payroll.view_position_costs") == "all":
                can_read = True
        except PermissionDenied:
            pass
    if not can_read:
        raise PermissionDenied
    return True, can_edit


@authorization_read_scope
def get_cost_grade_mappings(actor, month: str | None = None) -> dict:
    """F02：返回生效交付部门范围与精确岗位成本映射配置（PMO 可只读查看，can_edit=False）。"""
    _, can_edit = _can_read_mappings(actor)
    selected = parse_cost_month(month)
    scope_ver, scope_items, expanded_dept_ids = effective_delivery_scope(selected)
    mapping_map = effective_position_mappings_map(selected, include_inactive=False)

    mappings_out = []
    for pos_id in sorted(mapping_map):
        row = mapping_map[pos_id]
        pos = row.position
        dept = pos.department or pos.organization
        mappings_out.append(
            {
                "id": row.pk,
                "position_id": row.position_id,
                "position_code": pos.position_code,
                "position_name": pos.position_name,
                "department_id": dept.organization_id if dept else None,
                "department_name": dept.organization_name if dept else "",
                "path_type": row.path_type,
                "target_label": row.target_label,
                "location_mode": row.location_mode,
                "is_active": row.is_active,
                "effective_month": row.month.strftime("%Y-%m"),
                "version": row.version,
            }
        )

    return {
        "month": selected.strftime("%Y-%m"),
        "can_edit": can_edit,
        "scope_effective_month": scope_ver.month.strftime("%Y-%m") if scope_ver else None,
        "scope_version": scope_ver.version if scope_ver else 0,
        "delivery_departments": [
            {
                "organization_id": item.organization_id,
                "organization_name": item.organization.organization_name,
                "include_descendants": item.include_descendants,
            }
            for item in scope_items
        ],
        "default_delivery_departments": default_delivery_departments_list(),
        "expanded_department_ids": sorted(expanded_dept_ids),
        "mappings": mappings_out,
    }


def validate_mappings_draft_payload(
    month: date,
    *,
    delivery_departments: list[dict] | None = None,
    mappings: list[dict] | None = None,
) -> tuple[list[dict] | None, list[dict] | None, set[int]]:
    """严格校验 F02 交付部门范围与岗位映射草案：
    - 禁止同月同岗位重复启用（422）；
    - 禁止将非交付范围部门所属岗位（如 PMO 专员）配置为启用映射（422）；
    - 校验 path_type / target_label / location_mode 合法组合（422）。
    """
    norm_depts: list[dict] | None = None
    if delivery_departments is not None:
        if not delivery_departments:
            raise HttpError(422, "交付部门范围至少须保留一个有效部门")
        seen_org_ids: set[int] = set()
        req_ids: list[int] = []
        norm_depts = []
        for entry in delivery_departments:
            org_id = entry.get("organization_id")
            if not isinstance(org_id, int) or isinstance(org_id, bool) or org_id <= 0:
                raise HttpError(422, "交付部门 ID 无效")
            if org_id in seen_org_ids:
                raise HttpError(422, "交付部门范围包含重复部门")
            seen_org_ids.add(org_id)
            req_ids.append(org_id)
            norm_depts.append(
                {
                    "organization_id": org_id,
                    "include_descendants": bool(entry.get("include_descendants", True)),
                }
            )
        existing_orgs = set(
            Organization.objects.filter(
                organization_id__in=req_ids,
                organization_type="DEPARTMENT",
                deleted_at__isnull=True,
            ).values_list("organization_id", flat=True)
        )
        missing = sorted(set(req_ids) - existing_orgs)
        if missing:
            raise HttpError(422, f"存在无效或已删除的交付部门 ID：{missing[0]}")
        expanded_depts = expand_organization_subtrees(
            (item["organization_id"], item["include_descendants"]) for item in norm_depts
        )
    else:
        expanded_depts = effective_delivery_department_ids(month)

    norm_mappings: list[dict] | None = None
    if mappings is not None:
        seen_active_pos: set[int] = set()
        seen_any_pos: set[int] = set()
        pos_ids: list[int] = []
        for entry in mappings:
            pos_id = entry.get("position_id")
            if not isinstance(pos_id, int) or isinstance(pos_id, bool) or pos_id <= 0:
                raise HttpError(422, "映射岗位 ID 无效")
            pos_ids.append(pos_id)
        positions_by_id = {
            pos.position_id: pos
            for pos in Position.objects.filter(
                position_id__in=pos_ids, deleted_at__isnull=True
            ).select_related("department", "organization")
        }
        norm_mappings = []
        for entry in mappings:
            pos_id = int(entry["position_id"])
            pos = positions_by_id.get(pos_id)
            if pos is None:
                raise HttpError(422, f"映射岗位不存在或已删除（ID={pos_id}）")
            is_active = bool(entry.get("is_active", True))
            if is_active and pos_id in seen_active_pos:
                raise HttpError(422, "该岗位在所选月份已存在启用映射，请先编辑或停用原规则")
            if pos_id in seen_any_pos:
                raise HttpError(422, "该岗位在所选月份重复配置，请合并为单条规则")
            if is_active:
                seen_active_pos.add(pos_id)
            seen_any_pos.add(pos_id)

            path_type = (entry.get("path_type") or "").strip()
            target_label = (entry.get("target_label") or "").strip()
            location_mode = (entry.get("location_mode") or "ANY").strip().upper()
            if path_type not in {
                CostGradePositionMapping.PathType.FIXED_MANAGEMENT,
                CostGradePositionMapping.PathType.DELIVERY_INTERN,
                CostGradePositionMapping.PathType.PROFESSIONAL_BAND,
            }:
                raise HttpError(422, f"岗位 {pos.position_name} 成本路径类型无效")
            if location_mode not in {
                CostGradePositionMapping.LocationMode.ANY,
                CostGradePositionMapping.LocationMode.ONLINE,
                CostGradePositionMapping.LocationMode.OFFLINE,
            }:
                raise HttpError(422, f"岗位 {pos.position_name} 地点约束无效")

            if is_active:
                pos_dept_id = pos.department_id or pos.organization_id
                if not expanded_depts or pos_dept_id not in expanded_depts:
                    raise HttpError(
                        422,
                        "该岗位所属部门不在交付成本分级范围内，职能岗位不做成本分级",
                    )

            if path_type == CostGradePositionMapping.PathType.FIXED_MANAGEMENT:
                if target_label not in MANAGEMENT_LABELS:
                    raise HttpError(422, "项目管理固定档仅允许绑定 PM / PA / QA")
                if location_mode != CostGradePositionMapping.LocationMode.ANY:
                    raise HttpError(422, "项目管理固定档不支持设置线上/线下地点约束")
            elif path_type == CostGradePositionMapping.PathType.DELIVERY_INTERN:
                if target_label not in INTERN_LABELS:
                    raise HttpError(422, "交付实习生档仅允许绑定 4 类标准实习生标签")
            else:
                target_label = ""
                location_mode = CostGradePositionMapping.LocationMode.ANY

            norm_mappings.append(
                {
                    "position_id": pos_id,
                    "path_type": path_type,
                    "target_label": target_label,
                    "location_mode": location_mode,
                    "is_active": is_active,
                }
            )
    return norm_depts, norm_mappings, expanded_depts


def validate_cost_grade_mapping_draft(
    actor,
    *,
    month: str,
    delivery_departments: list[dict] | None = None,
    mappings: list[dict] | None = None,
) -> dict:
    """F02 写前草案校验入口（仅财务与人事运营与薪酬可用，PMO 返回 403）。"""
    user = interactive_user(actor)
    if user is None or not has_payroll_permission(user, PERM_MANAGE_COST_GRADE_STANDARDS):
        raise PermissionDenied
    selected = parse_cost_month(month)
    norm_depts, norm_mappings, expanded = validate_mappings_draft_payload(
        selected, delivery_departments=delivery_departments, mappings=mappings
    )
    return {
        "valid": True,
        "month": selected.strftime("%Y-%m"),
        "expanded_department_ids": sorted(expanded),
        "delivery_departments": norm_depts,
        "mappings": norm_mappings,
    }


def apply_mappings_draft_in_tx(
    *,
    month: date,
    delivery_departments: list[dict] | None,
    mappings: list[dict] | None,
    actor,
) -> dict:
    """在 F03 发布事务内原子落库 F02 交付部门范围与岗位映射。"""
    lock_cost_grade_mappings_schedule()
    scope_version_id = None
    if delivery_departments is not None:
        scope_ver = (
            CostGradeDeliveryScopeVersion.objects.select_for_update().filter(month=month).first()
        )
        if scope_ver is None:
            scope_ver = CostGradeDeliveryScopeVersion.objects.create(
                month=month, version=1, updated_by=actor
            )
        else:
            scope_ver.version += 1
            scope_ver.updated_by = actor
            scope_ver.save(update_fields=["version", "updated_by", "updated_at"])
            scope_ver.items.all().delete()
        CostGradeDeliveryScopeItem.objects.bulk_create(
            [
                CostGradeDeliveryScopeItem(
                    scope_version=scope_ver,
                    organization_id=item["organization_id"],
                    include_descendants=item["include_descendants"],
                )
                for item in delivery_departments
            ]
        )
        scope_version_id = scope_ver.pk

    mapping_ids: list[int] = []
    if mappings is not None:
        for item in mappings:
            pos_id = item["position_id"]
            existing = (
                CostGradePositionMapping.objects.select_for_update()
                .filter(month=month, position_id=pos_id)
                .order_by("-is_active", "-pk")
                .first()
            )
            if existing is not None:
                existing.path_type = item["path_type"]
                existing.target_label = item["target_label"]
                existing.location_mode = item["location_mode"]
                existing.is_active = item["is_active"]
                existing.version += 1
                existing.updated_by = actor
                existing.save()
                mapping_ids.append(existing.pk)
            else:
                created = CostGradePositionMapping.objects.create(
                    month=month,
                    position_id=pos_id,
                    path_type=item["path_type"],
                    target_label=item["target_label"],
                    location_mode=item["location_mode"],
                    is_active=item["is_active"],
                    version=1,
                    updated_by=actor,
                )
                mapping_ids.append(created.pk)
    return {"scope_version_id": scope_version_id, "mapping_ids": mapping_ids}
