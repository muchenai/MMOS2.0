"""Frozen r27 row/weekly arithmetic and exact working-day allocation.

Observed blank quantities/charges are zero. Formula fallbacks retain quality issues;
callers must not treat a numeric fallback as a complete metric.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

from modules.annotation.pricing import PricingMethod

from ..output_person_types import EXTERNAL_TYPES
from ..output_trial_scope import is_trial_work
from ..output_type_rejections import TYPE_REJECTION_STALE
from .formulas import FormulaResult, formula_price, profit, profit_margin, total_cost, weekly_value
from .numeric_policy import BASELINE, MissingSourceColumn, blank_zero

ROLE_GROUPS = {
    "deyang_bachelor_days": {"德阳实习生（本科）"},
    "deyang_college_days": {"德阳实习生（专科）"},
    "senior_pm_days": {"中级项目经理"},
    "pm_days": {"项目经理"},
    "assistant_days": {"项目助理", "代理PM"},
    "senior_assistant_days": {"高级项目助理"},
    "qa_lead_days": {"质检组长（QA）"},
    "full_time_days": {
        "AI训练师",
        "AI训练与评测专员",
        "小语种AI训练与评测专员（线上）",
        "小语种AI训练与评测专员（线下）",
    },
    "offline_intern_days": {
        "AI训练师(线下实习生)",
        "AI训练与评测专员(线下实习生)",
        "小语种AI训练与评测专员(线下实习生)",
    },
    "online_intern_days": {
        "AI训练师(线上实习生)",
        "AI训练与评测专员(线上实习生)",
        "小语种AI训练与评测专员(线上实习生)",
    },
}


@dataclass(frozen=True)
class OutputInput:
    source_id: int
    day: date
    source_kind: str
    name: str = ""
    work_type: str = ""
    role: str | None = None
    person_type: str | None = None
    attendance_hours: Decimal | MissingSourceColumn | None = None
    settlement_hours: Decimal | MissingSourceColumn | None = None
    output_quantity: Decimal | MissingSourceColumn | None = None
    effective_quantity: Decimal | MissingSourceColumn | None = None
    qc_passed_quantity: Decimal | MissingSourceColumn | None = None
    hourly_cost: Decimal | None = None
    external_rate: Decimal | None = None
    external_pricing_method: str | None = None
    external_rate_date: date | None = None
    external_rate_issues: tuple[str, ...] = ()
    trial_cost: Decimal | MissingSourceColumn | None = None
    issues: tuple[str, ...] = ()
    person_key: str = ""
    recognized_external_type: bool = False
    external_person_type_name: str | None = None
    cost_label: str | None = None
    monthly_cost_issue: str | None = None


@dataclass(frozen=True)
class WeekCalculation:
    metrics: dict[str, FormulaResult]
    source_costs: dict[int, FormulaResult]
    issues: tuple[str, ...]
    formula_version: str = BASELINE


def number(value, name):
    if isinstance(value, MissingSourceColumn):
        return FormulaResult(None, (f"missing_column:{value.name}",))
    value = blank_zero(value, name)
    if isinstance(value, Fraction):
        return FormulaResult(value)
    if isinstance(value, Decimal) and value.is_finite():
        return FormulaResult(Fraction(value))
    return FormulaResult(None, (f"missing:{name}" if value is None else f"invalid:{name}",))


def summed(results):
    results = tuple(results)
    issues = tuple(dict.fromkeys(issue for result in results for issue in result.issues))
    value = (
        None
        if any(result.value is None for result in results)
        else sum((result.value for result in results), Fraction(0))
    )
    return FormulaResult(value, issues)


def external_rate_key(person_type, pricing_method):
    if person_type == "方案一" and pricing_method == PricingMethod.PIECEWORK:
        return "台湾晶赞"
    return person_type


def select_external_rate(rates, category, stage, day):
    candidates = [
        rate
        for rate in rates
        if rate.person_type == category and rate.work_stage == stage and rate.effective_from <= day
    ]
    # Preserve the existing, explicit piecework alias only when no direct rule exists.
    if not candidates and category == "方案一":
        candidates = [
            rate
            for rate in rates
            if rate.person_type == "台湾晶赞"
            and rate.pricing_method == PricingMethod.PIECEWORK
            and rate.work_stage == stage
            and rate.effective_from <= day
        ]
    if not candidates:
        return None, ("missing:external_rate",)
    latest = max(rate.effective_from for rate in candidates)
    current = [rate for rate in candidates if rate.effective_from == latest]
    if len(current) != 1:
        return None, ("ambiguous:external_rate",)
    return current[0], ()


def uses_project_payment(row):
    return row.source_kind == "external" and (
        is_trial_work(row.work_type) or row.work_type == "兼职" or row.person_type == "兼职"
    )


def external_output_cost(row, pricing_method=None):
    """Return the estimated row cost. Approval-only work has no operating rate."""
    if uses_project_payment(row):
        return FormulaResult(Fraction(0))
    if not row.recognized_external_type and row.person_type not in EXTERNAL_TYPES:
        return FormulaResult(None, ("unknown:external_person_type",))
    method = row.external_pricing_method
    if row.external_rate is None:
        return FormulaResult(None, row.external_rate_issues or ("missing:external_rate",))
    rate = number(row.external_rate, "external_rate")
    quantity = number(
        row.output_quantity if method == PricingMethod.PIECEWORK else row.attendance_hours,
        "output_quantity" if method == PricingMethod.PIECEWORK else "attendance_hours",
    )
    issues = row.external_rate_issues + rate.issues + quantity.issues
    if method not in tuple(PricingMethod):
        issues += ("invalid:external_pricing_method",)
    if issues:
        return FormulaResult(None, issues)
    return FormulaResult(rate.value * quantity.value)


TRAINING_DAY_RATE = Fraction(80)


def training_days(row):
    hours = number(row.attendance_hours, "attendance_hours")
    return FormulaResult(hours.value / 8 if hours.value is not None else None, hours.issues)


def internal_output_cost(row):
    if row.work_type == "培训":
        days = training_days(row)
        return FormulaResult(
            days.value * TRAINING_DAY_RATE if days.value is not None else None, days.issues
        )
    if row.monthly_cost_issue:
        return FormulaResult(None, (row.monthly_cost_issue,))
    hourly, hours = (
        number(row.hourly_cost, "hourly_cost"),
        number(row.attendance_hours, "attendance_hours"),
    )
    if hours.value == 0 and not hours.issues:
        return FormulaResult(Fraction(0))
    issues = hourly.issues + hours.issues
    return FormulaResult(None if issues else hourly.value * hours.value, issues)


COST_ONLY_WORK_TYPES = frozenset({"质检", "检查", "管理", "内部质检", "试标"})


def is_cost_only_work(work_type):
    return (work_type or "").strip() in COST_ONLY_WORK_TYPES


def only_cost_work(rows):
    return bool(rows) and all(is_cost_only_work(row.work_type) for row in rows)


def automatic_quantity(rows, pricing_method, *, trial_only=False):
    if trial_only:
        return summed(number(row.attendance_hours, "attendance_hours") for row in rows)
    rows = [row for row in rows if not is_cost_only_work(row.work_type)]
    if pricing_method not in tuple(PricingMethod):
        return FormulaResult(None, ("invalid:pricing_method",))
    values = []
    for row in rows:
        if row.source_kind not in {"internal", "external"}:
            values.append(FormulaResult(None, ("unknown:source_kind",)))
        elif pricing_method != PricingMethod.PIECEWORK:
            values.append(number(row.settlement_hours, "settlement_hours"))
        else:
            values.append(number(row.effective_quantity, "effective_quantity"))
    return summed(values)


def _headcount(rows, work_types):
    if any(
        row.source_kind not in {"internal", "external"}
        or not row.work_type
        or (row.work_type in work_types and not row.name)
        for row in rows
    ):
        return FormulaResult(None, ("incomplete:headcount",))
    return FormulaResult(
        Fraction(
            sum(
                len(
                    {
                        row.person_key or row.name
                        for row in rows
                        if row.source_kind == kind and row.work_type in work_types
                    }
                )
                for kind in ("internal", "external")
            )
        )
    )


def calculate_week(
    rows,
    *,
    pricing_method,
    unit_price,
    checked_quantity,
    subsidy,
    extra_cost,
    monthly_days=None,
    trial_only=False,
    cost_only=False,
):
    all_rows = tuple(rows)
    rows = tuple(row for row in all_rows if TYPE_REJECTION_STALE not in row.issues)
    trial_only = trial_only or bool(rows) and all(is_trial_work(row.work_type) for row in rows)
    zero_revenue = trial_only or cost_only or only_cost_work(rows)
    internal = [row for row in rows if row.source_kind == "internal"]
    external = [row for row in rows if row.source_kind == "external"]
    unknown = [row for row in rows if row.source_kind not in {"internal", "external"}]
    costs = {
        row.source_id: internal_output_cost(row)
        if row.source_kind == "internal"
        else external_output_cost(row)
        if row.source_kind == "external"
        else FormulaResult(None, ("unknown:source_kind",))
        for row in rows
    }
    metrics = {}
    for key, roles in ROLE_GROUPS.items():
        result = summed(
            number(row.attendance_hours, "attendance_hours")
            for row in internal
            if row.role in roles
        )
        issues = result.issues
        if any(row.role is None for row in internal) or unknown:
            issues += ("missing:current_role",)
        # Frozen source contains an empty OR operand: retain explicit uncertainty.
        if key == "online_intern_days":
            issues += ("unconfirmed:online_intern_empty_or_operand",)
        metrics[key] = FormulaResult(
            None
            if any(row.role is None for row in internal) or unknown
            else None
            if result.value is None
            else result.value / 8,
            issues,
        )
    metrics["external_hours"] = summed(
        number(row.attendance_hours, "attendance_hours") for row in external
    )
    # External trial work is settled through finance and has no theoretical row cost.
    metrics["external_trial_cost"] = FormulaResult(Fraction(0))
    metrics["external_cost"] = summed(costs[row.source_id] for row in external)
    metrics["internal_cost"] = summed(costs[row.source_id] for row in internal)
    trial_rows = [row for row in rows if is_trial_work(row.work_type)]
    metrics["trial_hours"] = summed(
        number(row.attendance_hours, "attendance_hours") for row in trial_rows
    )
    metrics["trial_cost_total"] = summed(costs[row.source_id] for row in trial_rows)
    metrics["production_cost"] = summed(
        costs[row.source_id] for row in rows if not is_trial_work(row.work_type)
    )
    if unknown:
        for key in ("internal_cost", "external_cost", "external_hours", "external_trial_cost"):
            metrics[key] = FormulaResult(None, ("unknown:source_kind",))
    metrics["automatic_quantity"] = automatic_quantity(
        rows, pricing_method, trial_only=trial_only or cost_only
    )
    price = (
        FormulaResult(Fraction(0)) if zero_revenue else formula_price(unit_price, pricing_method)
    )
    value = weekly_value(
        pricing_method=pricing_method,
        formula_unit_price=price.value,
        checked_quantity=checked_quantity,
        automatic_quantity=metrics["automatic_quantity"].value,
        monthly_days=monthly_days,
    )
    if zero_revenue:
        value = FormulaResult(Fraction(0))
    metrics["formula_price"] = price
    metrics["value"] = FormulaResult(
        value.value,
        value.issues
        + price.issues
        + (
            ()
            if zero_revenue or checked_quantity is not None
            else metrics["automatic_quantity"].issues
        ),
    )
    cost = total_cost(
        None if unknown else metrics["internal_cost"].value,
        metrics["external_cost"].value,
        subsidy,
        extra_cost,
    )
    metrics["cost"] = FormulaResult(
        cost.value, cost.issues + metrics["internal_cost"].issues + metrics["external_cost"].issues
    )
    metrics["profit"] = profit(value.value, cost.value)
    metrics["margin"] = profit_margin(metrics["profit"].value, value.value)
    metrics["operator_count"] = _headcount(rows, {"标注"})
    metrics["quality_count"] = _headcount(rows, {"质检", "有产值质检", "项目助理"})
    # Keep rejected rows in drill-down evidence, but never in arithmetic operands.
    costs.update(
        {
            row.source_id: FormulaResult(None, row.issues)
            for row in all_rows
            if TYPE_REJECTION_STALE in row.issues
        }
    )
    all_issues = tuple(
        dict.fromkeys(
            [issue for row in all_rows for issue in row.issues]
            + [issue for result in metrics.values() for issue in result.issues]
        )
    )
    return WeekCalculation(metrics, costs, all_issues)


@dataclass(frozen=True)
class DailyAllocation:
    day: date
    value: Fraction
    subsidy: Fraction
    extra_cost: Fraction


@dataclass(frozen=True)
class WeekAllocation:
    days: tuple[DailyAllocation, ...] = ()
    issues: tuple[str, ...] = ()


def allocate_week(*, week_start, value, subsidy, extra_cost, calendar):
    days = [week_start + timedelta(days=i) for i in range(7)]
    amounts = [
        number(item, name)
        for item, name in ((value, "value"), (subsidy, "subsidy"), (extra_cost, "extra_cost"))
    ]
    if all(item.value == 0 and not item.issues for item in amounts):
        return WeekAllocation(
            tuple(DailyAllocation(day, Fraction(0), Fraction(0), Fraction(0)) for day in days)
        )
    if any(type(calendar.get(day)) is not bool for day in days):
        return WeekAllocation(issues=("missing:company_calendar",))
    working = [day for day in days if calendar[day]]
    if not working:
        return WeekAllocation(issues=("zero:company_working_days",))

    issues = tuple(issue for amount in amounts for issue in amount.issues)
    if issues:
        return WeekAllocation(issues=issues)
    shares = [amount.value / len(working) for amount in amounts]
    return WeekAllocation(tuple(DailyAllocation(day, *shares) for day in working))
