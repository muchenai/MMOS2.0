"""Shared grade prices are effective from their business month until the next change."""

import re
from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam.services import (
    authorization_read_scope,
    business_permission_scope,
    business_permissions_enabled,
    finance_field_access,
    require_finance_workspace,
)

from ..models import CostGradeRateChange, MonthlyCostLabelRate
from .december_cost_rates import DECEMBER, LABELS, lock_grade_rate_schedule
from .position_cost_access import company_scope, cost_actor


def _effective_rows(month):
    return (
        MonthlyCostLabelRate.objects.filter(month__range=(DECEMBER, month), label__in=LABELS)
        .order_by("label", "-month")
        .distinct("label")
    )


def monthly_cost_rates(month):
    if month.day != 1:
        raise ValueError("expected a business month")
    return dict(_effective_rows(month).values_list("label", "daily_rate"))


def _access(actor, *, lock=False):
    actor = cost_actor(actor, lock=lock)
    context = require_finance_workspace(actor)
    company_scope(actor)
    granular = business_permissions_enabled()
    full = actor.is_superuser or (
        granular and business_permission_scope(actor, "payroll.view_position_costs") == "all"
    )
    if not full and not (
        granular
        and business_permission_scope(actor, "payroll.view_current_position_costs") == "all"
    ):
        raise PermissionDenied
    fields = finance_field_access(actor, "position_cost", context=context)
    if any(fields[key]["read"] != "full" for key in ("effective_month", "position_name")):
        raise PermissionDenied
    edit = (
        full
        and fields["effective_month"]["editable"]
        and fields["daily_cost"]["editable"]
        and (
            actor.is_superuser
            or business_permission_scope(actor, "payroll.maintain_cost_grade_rates") == "all"
        )
    )
    return actor, full, edit, fields


def _month(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", value):
        raise HttpError(422, "月份须为 YYYY-MM")
    try:
        month = date.fromisoformat(value + "-01")
    except ValueError:
        raise HttpError(422, "月份无效") from None
    if month < DECEMBER:
        raise HttpError(422, "分级成本标准从 2026 年 12 月起生效")
    return month


def _version(row):
    return f"{row.pk}:{row.version}" if row else "0"


@authorization_read_scope
def cost_grade_rates(actor, month=None):
    _, full, edit, fields = _access(actor)
    current = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai")).replace(day=1)
    selected = _month(month) if month is not None else max(current, DECEMBER)
    if not full and selected != current:
        raise PermissionDenied
    effective = {row.label: row for row in _effective_rows(selected)}
    items = []
    for label in LABELS:
        row = effective.get(label)
        items.append(
            {
                "label": label,
                "effective_month": row.month.strftime("%Y-%m") if row else None,
                "daily_rate": format(row.daily_rate, ".2f")
                if row and fields["daily_cost"]["read"] == "full"
                else None,
                "hourly_rate": format(row.daily_rate / 8, "f")
                if row and fields["hourly_cost"]["read"] == "full"
                else None,
                "version": _version(row),
            }
        )
    return {"month": selected.strftime("%Y-%m"), "can_edit": edit, "items": items}


@transaction.atomic
def set_cost_grade_rate(actor, label, *, month, daily_rate, expected_version):
    from modules.annotation.services import invalidate_grade_costs

    actor, _, edit, _ = _access(actor, lock=True)
    if not edit:
        raise PermissionDenied
    selected = _month(month)
    if label not in LABELS:
        raise HttpError(422, "请选择有效的成本级别")
    if not re.fullmatch(r"[0-9]{1,10}(\.[0-9]{1,2})?", daily_rate) or Decimal(daily_rate) <= 0:
        raise HttpError(422, "日成本须为大于零且最多两位小数的金额")
    amount = Decimal(daily_rate)
    timeline = MonthlyCostLabelRate.objects.filter(label=label, month__gte=DECEMBER)
    lock_grade_rate_schedule()
    current = timeline.filter(month__lte=selected).order_by("-month").first()
    if (
        current
        and current.month == selected
        and current.manually_maintained
        and current.daily_rate == amount
    ):
        return cost_grade_rates(actor, month)
    if _version(current) != expected_version:
        raise HttpError(409, "成本标准已更新，请刷新后重试")
    previous_month = current.month if current else None
    previous_rate = current.daily_rate if current else None
    if current and current.month == selected:
        current.daily_rate = amount
        current.manually_maintained = True
        current.version += 1
        current.save(update_fields=["daily_rate", "manually_maintained", "version", "updated_at"])
    else:
        current = timeline.create(
            label=label, month=selected, daily_rate=amount, manually_maintained=True
        )
    recalculation_id = None
    if amount != previous_rate:
        until = (
            timeline.filter(month__gt=selected)
            .order_by("month")
            .values_list("month", flat=True)
            .first()
        )
        impact = invalidate_grade_costs(label, selected, until)
        if isinstance(impact, dict):
            recalculation_id = impact.get("recalculation_id")
    change = CostGradeRateChange.objects.create(
        actor=actor,
        rate=current,
        daily_rate=amount,
        previous_month=previous_month,
        previous_rate=previous_rate,
        recalculation_id=recalculation_id,
    )
    record_business_operation(
        actor=actor,
        action="payroll.cost_grade_rate_changed",
        object_type="monthly_cost_label_rate",
        object_id=current.pk,
        after={
            "change_id": change.pk,
            "label": label,
            "effective_month": selected,
            "version": current.version,
            "recalculation_id": str(recalculation_id) if recalculation_id else None,
        },
    )
    return cost_grade_rates(actor, month)
