"""F01 成本等级标准版本化查看与维护（与单价 MonthlyCostLabelRate 彻底拆分，防沿用截断）。"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam.services import (
    authorization_read_scope,
    business_permission_scope,
    finance_field_access,
    interactive_user,
    require_finance_workspace,
)

from ..models import CostGradeStandard, MonthlyCostLabelRate
from .cost_grade_baseline import BASELINE_PERSONAS_2026_12, BASELINE_STANDARDS_2026_12, GRADE_LABELS
from .december_cost_rates import DECEMBER, LABELS
from .payroll_access import (
    PERM_MANAGE_COST_GRADE_STANDARDS,
    PERM_PUBLISH_COST_GRADE_REEVALUATION,
    PERM_VIEW_COST_GRADE_STANDARDS,
    has_payroll_permission,
)
from .position_cost_access import company_scope, cost_actor

SHANGHAI = ZoneInfo("Asia/Shanghai")
_MONEY_RE = re.compile(r"^[0-9]{1,10}(\.[0-9]{1,2})?$")
_BASELINE_BY_LABEL = {row[0]: row for row in BASELINE_STANDARDS_2026_12}


def parse_cost_month(value: str | None) -> date:
    if value is None:
        current = timezone.localdate(timezone=SHANGHAI).replace(day=1)
        return max(current, DECEMBER)
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", value):
        raise HttpError(422, "月份须为 YYYY-MM")
    try:
        month = date.fromisoformat(value + "-01")
    except ValueError:
        raise HttpError(422, "月份无效") from None
    if month < DECEMBER:
        raise HttpError(422, "分级成本标准从 2026 年 12 月起生效")
    return month


def lock_cost_grade_standards_schedule() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext('payroll.cost_grade_standards'))")


def _std_version(row: CostGradeStandard | None) -> str:
    return f"{row.pk}:{row.version}" if row else "0"


def _rate_version(row: MonthlyCostLabelRate | None) -> str:
    return f"{row.pk}:{row.version}" if row else "0"


def effective_cost_grade_standards_map(month: date) -> dict[str, CostGradeStandard]:
    rows = (
        CostGradeStandard.objects.filter(month__range=(DECEMBER, month), label__in=LABELS)
        .order_by("label", "-month")
        .distinct("label")
    )
    return {row.label: row for row in rows}


def effective_grade_bands(
    month: date, *, draft_standards: dict[str, dict] | None = None
) -> list[tuple[str, int, int]]:
    """返回 L0-L8 生效薪资上下限，优先叠加草案，缺失时回落 2026-12 基线。"""
    std_map = effective_cost_grade_standards_map(month)
    bands: list[tuple[str, int, int]] = []
    for label in GRADE_LABELS:
        base = _BASELINE_BY_LABEL[label]
        default_low, default_high = int(base[2] or 0), int(base[3] or 0)
        std = std_map.get(label)
        low = std.salary_lower if std and std.salary_lower is not None else default_low
        high = std.salary_upper if std and std.salary_upper is not None else default_high
        if draft_standards and label in draft_standards:
            draft = draft_standards[label]
            if "salary_lower" in draft and draft["salary_lower"] is not None:
                low = int(draft["salary_lower"])
            if "salary_upper" in draft and draft["salary_upper"] is not None:
                high = int(draft["salary_upper"])
        bands.append((label, low, high))
    return bands


def _validate_median_value(value: str | Decimal | None) -> Decimal | None:
    if value is None or value == "":
        return None
    text = str(value).strip()
    if not _MONEY_RE.fullmatch(text) or Decimal(text) <= 0:
        raise HttpError(422, "中位值须为大于 0 且最多两位小数的金额")
    return Decimal(text)


def validate_standards_draft(
    month: date,
    items: list[dict],
) -> tuple[dict[str, dict], bool]:
    """校验 F01 批量标准草案（含 L0-L8 相邻连续区间校验），
    返回 (规范化映射, 是否变更了薪资区间)。
    """
    if not items:
        return {}, False
    current_map = effective_cost_grade_standards_map(month)
    normalized: dict[str, dict] = {}
    bands_changed = False
    seen: set[str] = set()
    for raw in items:
        label = (raw.get("label") or "").strip()
        if label not in LABELS:
            raise HttpError(422, f"无效的成本级别：{label or '空'}")
        if label in seen:
            raise HttpError(422, f"成本级别 {label} 在同一提交中重复出现")
        seen.add(label)

        current = current_map.get(label)
        base = _BASELINE_BY_LABEL[label]
        is_grade = label in GRADE_LABELS

        display_name = (
            raw["display_name"].strip()
            if "display_name" in raw and raw["display_name"] is not None
            else (current.display_name if current else base[1])
        )
        if not display_name or len(display_name) > 32:
            raise HttpError(422, f"{label} 名称必填且最长 32 字")

        positioning = (
            raw["positioning"].strip()
            if "positioning" in raw and raw["positioning"] is not None
            else (current.positioning if current else base[7])
        )
        if len(positioning) > 128:
            raise HttpError(422, f"{label} 级档定位最长 128 字")

        persona = (
            raw["persona"]
            if "persona" in raw and raw["persona"] is not None
            else (current.persona if current else BASELINE_PERSONAS_2026_12.get(label, ""))
        )
        if not isinstance(persona, str) or len(persona) > 4000:
            raise HttpError(422, f"{label} 人员画像最长 4000 字")

        median_unit = (
            (raw.get("median_unit") or "").strip().upper()
            if "median_unit" in raw and raw["median_unit"] is not None
            else (current.median_unit if current else base[5])
        )
        if median_unit not in {
            CostGradeStandard.MedianUnit.MONTHLY,
            CostGradeStandard.MedianUnit.DAILY,
        }:
            raise HttpError(422, f"{label} 中位值单位无效")

        median_value = (
            _validate_median_value(raw["median_value"])
            if raw.get("median_value") is not None
            else (current.median_value if current else base[4])
        )

        cur_low = current.salary_lower if current else base[2]
        cur_high = current.salary_upper if current else base[3]
        new_low = raw["salary_lower"] if raw.get("salary_lower") is not None else cur_low
        new_high = raw["salary_upper"] if raw.get("salary_upper") is not None else cur_high

        if not is_grade:
            if new_low is not None or new_high is not None:
                raise HttpError(422, f"非 L 档级别 {label} 不允许设置薪资上下限")
        else:
            if new_low is None or new_high is None:
                raise HttpError(422, f"{label} 薪资下限与薪资上限均必填")
            if not isinstance(new_low, int) or isinstance(new_low, bool) or new_low <= 0:
                raise HttpError(422, f"{label} 薪资下限须为正整数")
            if not isinstance(new_high, int) or isinstance(new_high, bool) or new_high <= 0:
                raise HttpError(422, f"{label} 薪资上限须为正整数")
            if new_low >= new_high:
                raise HttpError(422, f"{label} 薪资下限必须小于薪资上限")
            if new_low != cur_low or new_high != cur_high:
                bands_changed = True

        normalized[label] = {
            "label": label,
            "display_name": display_name,
            "salary_lower": new_low,
            "salary_upper": new_high,
            "median_value": format(median_value, ".2f") if median_value is not None else None,
            "median_unit": median_unit,
            "positioning": positioning,
            "persona": persona,
        }

    # 校验合并后的完整 L0-L8 连续区间（严禁断档或重叠）
    merged_bands = effective_grade_bands(month, draft_standards=normalized)
    for idx, (label, low, high) in enumerate(merged_bands):
        if low <= 0 or high <= 0 or low >= high:
            raise HttpError(422, f"{label} 薪资下限必须小于薪资上限且为正整数")
        if idx > 0:
            prev_label, _, prev_high = merged_bands[idx - 1]
            if low != prev_high + 1:
                raise HttpError(
                    422,
                    f"{label} 薪资下限必须等于 {prev_label} 薪资上限 + 1，请修正后重试",
                )
    return normalized, bands_changed


def _standards_capabilities(actor) -> dict[str, bool]:
    user = interactive_user(actor)
    if user is None:
        raise PermissionDenied
    if user.is_superuser:
        return {
            "can_view": True,
            "can_edit_rates": True,
            "can_edit_standards": True,
            "can_publish_reevaluation": True,
            "can_retry_recalculation": True,
            "full_history": True,
            "read_daily_rate": True,
            "read_hourly_rate": True,
        }

    has_std_view = has_payroll_permission(user, PERM_VIEW_COST_GRADE_STANDARDS)
    has_std_manage = has_payroll_permission(user, PERM_MANAGE_COST_GRADE_STANDARDS)
    has_publish = has_payroll_permission(user, PERM_PUBLISH_COST_GRADE_REEVALUATION)

    # 财务侧路径（沿用既有 finance_workspace + position_cost 权限，不影响人事运营与薪酬独立访问）
    fin_view = False
    fin_full = False
    fin_edit_rates = False
    fin_retry = False
    fin_read_daily = False
    fin_read_hourly = False
    try:
        checked = cost_actor(user)
        context = require_finance_workspace(checked)
        company_scope(checked)
        full = business_permission_scope(checked, "payroll.view_position_costs") == "all"
        summary = business_permission_scope(checked, "payroll.view_current_position_costs") == "all"
        if full or summary:
            fields = finance_field_access(checked, "position_cost", context=context)
            if all(fields[k]["read"] == "full" for k in ("effective_month", "position_name")):
                fin_view = True
                fin_full = full
                fin_read_daily = fields["daily_cost"]["read"] == "full"
                fin_read_hourly = fields["hourly_cost"]["read"] == "full"
                fin_edit_rates = bool(
                    full
                    and fields["effective_month"]["editable"]
                    and fields["daily_cost"]["editable"]
                    and business_permission_scope(checked, "payroll.maintain_cost_grade_rates")
                    == "all"
                )
                fin_retry = bool(
                    full
                    and business_permission_scope(
                        checked, "payroll.retry_position_cost_recalculation"
                    )
                    == "all"
                )
    except PermissionDenied:
        pass

    can_view = has_std_view or fin_view
    if not can_view:
        raise PermissionDenied

    return {
        "can_view": True,
        "can_edit_rates": fin_edit_rates,
        "can_edit_standards": has_std_manage,
        "can_publish_reevaluation": has_publish,
        "can_retry_recalculation": fin_retry,
        "full_history": has_std_view or fin_full,
        # 具备标准查看权限（人事运营与薪酬 / 财务）可看 16 项标准日成本与小时成本
        "read_daily_rate": has_std_view or fin_read_daily,
        "read_hourly_rate": has_std_view or fin_read_hourly,
    }


@authorization_read_scope
def list_cost_grade_standards(actor, month: str | None = None) -> dict:
    """F01：按生效月返回完整 16 项成本等级标准
    （含区间、中位值、日/小时成本、定位与完整人员画像）。
    """
    caps = _standards_capabilities(actor)
    current = timezone.localdate(timezone=SHANGHAI).replace(day=1)
    selected = parse_cost_month(month)
    if not caps["full_history"] and selected != max(current, DECEMBER):
        raise PermissionDenied

    std_map = effective_cost_grade_standards_map(selected)
    rate_map = {
        row.label: row
        for row in MonthlyCostLabelRate.objects.filter(
            month__range=(DECEMBER, selected), label__in=LABELS
        )
        .order_by("label", "-month")
        .distinct("label")
    }
    items = []
    for label in LABELS:
        base = _BASELINE_BY_LABEL[label]
        std = std_map.get(label)
        rate = rate_map.get(label)
        daily_rate = format(rate.daily_rate, ".2f") if rate and caps["read_daily_rate"] else None
        hourly_rate = (
            format(rate.daily_rate / 8, "f") if rate and caps["read_hourly_rate"] else None
        )
        median_val = std.median_value if std else base[4]
        items.append(
            {
                "label": label,
                "display_name": std.display_name if std else base[1],
                "is_grade_band": label in GRADE_LABELS,
                "salary_lower": std.salary_lower if std else base[2],
                "salary_upper": std.salary_upper if std else base[3],
                "median_value": format(median_val, ".2f") if median_val is not None else None,
                "median_unit": std.median_unit if std else base[5],
                "daily_rate": daily_rate,
                "hourly_rate": hourly_rate,
                "positioning": std.positioning if std else base[7],
                "persona": std.persona if std else BASELINE_PERSONAS_2026_12.get(label, ""),
                "standard_effective_month": (
                    std.month.strftime("%Y-%m") if std else DECEMBER.strftime("%Y-%m")
                ),
                "rate_effective_month": rate.month.strftime("%Y-%m") if rate else None,
                "standard_version": _std_version(std),
                "rate_version": _rate_version(rate),
            }
        )
    return {
        "month": selected.strftime("%Y-%m"),
        "can_edit_rates": caps["can_edit_rates"],
        "can_edit_standards": caps["can_edit_standards"],
        "can_publish_reevaluation": caps["can_publish_reevaluation"],
        "can_retry_recalculation": caps["can_retry_recalculation"],
        "items": items,
    }


@transaction.atomic
def update_cost_grade_standard_metadata(
    actor,
    label: str,
    *,
    month: str,
    display_name: str,
    median_value: str | None = None,
    median_unit: str | None = None,
    positioning: str = "",
    persona: str = "",
    expected_version: str,
) -> dict:
    """F01：仅修改名称/中位值/定位/人员画像（不改区间与日成本），直接保存生效并写审计。"""
    user = interactive_user(actor)
    if user is None or not has_payroll_permission(user, PERM_MANAGE_COST_GRADE_STANDARDS):
        raise PermissionDenied
    selected = parse_cost_month(month)
    if label not in LABELS:
        raise HttpError(422, "请选择有效的成本级别")

    lock_cost_grade_standards_schedule()
    current = (
        CostGradeStandard.objects.select_for_update()
        .filter(label=label, month__range=(DECEMBER, selected))
        .order_by("-month")
        .first()
    )
    if _std_version(current) != expected_version:
        raise HttpError(409, "成本标准已被他人更新，请刷新后重试")

    base = _BASELINE_BY_LABEL[label]
    normalized_map, _ = validate_standards_draft(
        selected,
        [
            {
                "label": label,
                "display_name": display_name,
                "median_value": median_value,
                "median_unit": median_unit or (current.median_unit if current else base[5]),
                "positioning": positioning,
                "persona": persona,
            }
        ],
    )
    data = normalized_map[label]
    before = (
        {
            "month": current.month.strftime("%Y-%m"),
            "label": label,
            "display_name": current.display_name,
            "salary_lower": current.salary_lower,
            "salary_upper": current.salary_upper,
            "median_value": (
                format(current.median_value, ".2f") if current.median_value is not None else None
            ),
            "median_unit": current.median_unit,
            "positioning": current.positioning,
            "persona_length": len(current.persona or ""),
            "version": current.version,
        }
        if current
        else {"month": None, "label": label, "version": 0}
    )

    median_dec = Decimal(data["median_value"]) if data["median_value"] is not None else None
    if current and current.month == selected:
        current.display_name = data["display_name"]
        current.median_value = median_dec
        current.median_unit = data["median_unit"]
        current.positioning = data["positioning"]
        current.persona = data["persona"]
        current.version += 1
        current.updated_by = user
        current.save(
            update_fields=[
                "display_name",
                "median_value",
                "median_unit",
                "positioning",
                "persona",
                "version",
                "updated_by",
                "updated_at",
            ]
        )
        saved = current
    else:
        saved = CostGradeStandard.objects.create(
            month=selected,
            label=label,
            display_name=data["display_name"],
            salary_lower=data["salary_lower"],
            salary_upper=data["salary_upper"],
            median_value=median_dec,
            median_unit=data["median_unit"],
            positioning=data["positioning"],
            persona=data["persona"],
            version=1,
            updated_by=user,
        )

    after = {
        "month": saved.month.strftime("%Y-%m"),
        "label": label,
        "display_name": saved.display_name,
        "salary_lower": saved.salary_lower,
        "salary_upper": saved.salary_upper,
        "median_value": (
            format(saved.median_value, ".2f") if saved.median_value is not None else None
        ),
        "median_unit": saved.median_unit,
        "positioning": saved.positioning,
        "persona_length": len(saved.persona or ""),
        "version": saved.version,
    }
    record_business_operation(
        actor=user,
        action="payroll.cost_grade_standard_updated",
        object_type="cost_grade_standard",
        object_id=saved.pk,
        before=before,
        after=after,
    )
    return list_cost_grade_standards(user, selected.strftime("%Y-%m"))


def apply_standards_draft_in_tx(
    *, month: date, normalized_standards: dict[str, dict], actor
) -> list[int]:
    """在 F03 发布事务内原子落库 F01 标准变更（不触碰 MonthlyCostLabelRate）。"""
    if not normalized_standards:
        return []
    lock_cost_grade_standards_schedule()
    touched_ids: list[int] = []
    for label, data in normalized_standards.items():
        existing = (
            CostGradeStandard.objects.select_for_update().filter(month=month, label=label).first()
        )
        median_dec = Decimal(data["median_value"]) if data["median_value"] is not None else None
        if existing is not None:
            existing.display_name = data["display_name"]
            existing.salary_lower = data["salary_lower"]
            existing.salary_upper = data["salary_upper"]
            existing.median_value = median_dec
            existing.median_unit = data["median_unit"]
            existing.positioning = data["positioning"]
            existing.persona = data["persona"]
            existing.version += 1
            existing.updated_by = actor
            existing.save()
            touched_ids.append(existing.pk)
        else:
            created = CostGradeStandard.objects.create(
                month=month,
                label=label,
                display_name=data["display_name"],
                salary_lower=data["salary_lower"],
                salary_upper=data["salary_upper"],
                median_value=median_dec,
                median_unit=data["median_unit"],
                positioning=data["positioning"],
                persona=data["persona"],
                version=1,
                updated_by=actor,
            )
            touched_ids.append(created.pk)
    return touched_ids
