"""按工资归属期交叉读取主任职、薪资标准和企业日历。月薪及备资共用。"""

from datetime import date, timedelta
from decimal import Decimal
from typing import NamedTuple

from modules.hr import services as hr

from . import rate_evidence as rates
from .monthly_salary_formulas import salary_base_columns
from .salary_precision import sum_parts

ZERO = Decimal(0)


class PaySpan(NamedTuple):
    first: date
    last: date
    kind: str | None


def pay_kind(raw):
    if hr.scheduling_employment_category(raw) == "INTERN":
        return "INTERN"
    value = hr.normalize_onboarding_employment_type(raw)
    if value in {"PART_TIME_LABOR", "REEMPLOYED"}:
        return "PART_TIME"
    return "FULL_TIME" if value == "FULL_TIME" else None


def period_hire_start(person, assignments, start):
    reg = assignments[0].get("registered_from") if assignments else None
    hire = reg if isinstance(reg, date) else person.hire_date
    return max(start, hire or start)


def employment_spans(assignments, start, end, person, exit_date):
    if (
        person.employment_status == "LEFT"
        and exit_date is None
        and any(a["effective_to"] is None for a in assignments)
    ):
        raise ValueError("已离职人员的主任职仍未关闭，最后工作日待核。")
    first, last = period_hire_start(person, assignments, start), min(end, exit_date or end)
    if first > last:
        return []
    spans = []
    cursor = first
    for a in assignments:
        left, right = max(first, a["effective_from"]), min(last, a["effective_to"] or last)
        if right < left:
            continue
        kind = pay_kind(a["employment_type"])
        if not kind or cursor != left or (a["status"] == "CLOSED" and a["effective_to"] is None):
            raise ValueError("工资期主任职存在空档、重叠或用工类型待核。")
        if spans and spans[-1].kind == kind:
            spans[-1] = PaySpan(spans[-1].first, right, kind)
        else:
            spans.append(PaySpan(left, right, kind))
        cursor = right + timedelta(days=1)
    if not spans or spans[-1].last != last:
        raise ValueError("缺少覆盖工资归属期的主任职及用工类型依据。")
    return spans


def retention_at_month(profile, month, kind, employed_at_end):
    first, last = (
        profile.retention_subsidy_effective_month,
        profile.retention_subsidy_cancelled_month,
    )
    if last and month >= last:
        return False
    if not first or month < first or kind != "INTERN" or not employed_at_end:
        return None
    # 以后月份取消资格仍保留早先的有效月份。
    return True if profile.retention_subsidy_active or last else None


DEFAULT_RETENTION_STANDARD = Decimal("500.00")


def retention_standard_amount(month: date) -> Decimal:
    """工资月的稳岗月标准额，与稳岗引擎同一口径：政策配置 + 变更留痕按生效月回放。

    只读：不补建默认配置；尚未配置时按默认 500 元。试算、备资和供数共用此口径，
    调整政策金额后不再被写死的 500 阻断。
    """
    from ..models import PayrollSubsidyPolicyConfig
    from .retention_engine import (
        _resolve_retention_policy_for_month,
        _retention_policy_change_logs,
    )

    policy = PayrollSubsidyPolicyConfig.objects.filter(
        policy_key=PayrollSubsidyPolicyConfig.PolicyKey.RETENTION_SUBSIDY
    ).first()
    if policy is None:
        return DEFAULT_RETENTION_STANDARD
    _, amount = _resolve_retention_policy_for_month(
        month.replace(day=1), policy, _retention_policy_change_logs(policy)
    )
    return amount


def statutory_for_spans(spans, paid_dates):
    full = [s for s in spans if s.kind == "FULL_TIME"]
    if not full:
        return 0
    if paid_dates is None:
        return None
    return sum(any(s.first <= day <= s.last for s in full) for day in paid_dates)


def salary_segments(versions, spans, workdays, paid_dates=None):
    if not versions or any(v.status != "EFFECTIVE" for v in versions):
        raise ValueError("缺少有效薪资档案，或存在未处理的版本冲突。")
    segments, used = [], []
    for span in spans:
        cursor = span.first
        for ver in versions:
            left = max(span.first, ver.effective_from)
            right = min(span.last, ver.effective_to or span.last)
            if right < left:
                continue
            if cursor != left:
                raise ValueError("薪资标准版本存在空档或重叠，不能自动分段。")
            capacity = sum(left <= d <= right for d in workdays) if workdays is not None else None
            paid_cap = (
                capacity + sum(left <= d <= right for d in paid_dates)
                if capacity is not None and span.kind == "FULL_TIME" and paid_dates is not None
                else capacity
            )
            segment = {
                "starts_on": left,
                "ends_on": right,
                "kind": span.kind,
                "working_capacity": capacity,
                "paid_capacity": paid_cap,
                "days_before_next": capacity,
            }
            for key in ("p", "a", "m"):
                amount = getattr(ver, f"{key}_amount")
                if ver.is_probation and span.kind == "FULL_TIME" and key in {"p", "a"}:
                    amount *= ver.probation_ratio
                segment[f"{key}_amount"] = amount
                segment[f"{key}_unit"] = getattr(ver, f"{key}_unit")
            segments.append(segment)
            used.append(ver)
            cursor = right + timedelta(days=1)
        if not segments or segments[-1]["ends_on"] != span.last:
            raise ValueError("薪资标准未覆盖计算区间。")
    if len(segments) > 1 and workdays is None:
        raise ValueError("分段工资缺少与封口应出勤一致的企业工作日历。")
    if not segments:
        raise ValueError("本期没有可计普通工资的在职区间。")
    segments[-1]["days_before_next"] = None
    return segments, used


def period_base_columns(
    segments,
    used,
    required,
    attendance,
    statutory,
    annual,
    *,
    approval,
    row,
    working,
    issues,
    supplement_leaves=None,
):
    kinds = {s["kind"] for s in segments}
    mixed = len(kinds) > 1
    kind = "MIXED" if mixed else segments[0]["kind"]
    if statutory is None and attendance < required:
        raise ValueError("在职区间的法定计薪日尚未确认。")
    paid = min(attendance + (statutory or 0), required)
    days, policy, default_zero = rates.apply_rate_terms(
        approval,
        segments,
        used,
        paid,
        annual,
        kind,
        row=row,
        working=working,
        supplement_leaves=supplement_leaves,
    )
    if (
        len(segments) > 1
        and days is None
        and (
            "PART_TIME" in kinds
            or (mixed and attendance < required)
            or paid != required
            or sum(s["working_capacity"] for s in segments) != required
        )
    ):
        raise ValueError("多段工资缺少逐段核准出勤，不能把差额都归到末段。")
    if not mixed:
        cols = salary_base_columns(
            kind=kind,
            required_days=required,
            attendance_days=attendance,
            statutory_days=statutory or 0,
            annual_days=annual or 0,
            segments=segments,
            annual_policy=policy,
            part_time_default_zero=default_zero,
            issues=issues,
        )
    else:
        # AA–AC 统一按已核天数和各分项的日/月单位累加。各用工类型另有独立的 AD/AE 口径。
        for s in segments:
            if (s["kind"] == "INTERN" and s["p_unit"] != "DAILY") or (
                s["kind"] == "FULL_TIME" and s["p_unit"] != "MONTHLY"
            ):
                raise ValueError("工资期用工类型与该段底薪单位不符。")
        cols = salary_base_columns(
            kind="PART_TIME",
            required_days=required,
            attendance_days=paid,
            statutory_days=0,
            annual_days=0,
            segments=segments,
        )
        overtime = max(attendance - required, ZERO)
        cols["P"] = overtime
        if overtime:
            if "overtime_days" not in segments[0]:
                cols["AD"] = None
                issues.append("月内用工类型变化，超应勤须有实际发生段依据。")
            else:
                parts = [
                    salary_base_columns(
                        kind=s["kind"],
                        required_days=required,
                        attendance_days=required + s["overtime_days"],
                        statutory_days=0,
                        annual_days=0,
                        segments=[{**s, "days_before_next": None}],
                        part_time_default_zero=default_zero and s["kind"] == "PART_TIME",
                        issues=issues,
                    )["AD"]
                    for s in segments
                    if s["overtime_days"]
                ]
                cols["AD"] = sum_parts(parts) if None not in parts else None
        if annual:
            if policy != "LEAVE_SEGMENTS":
                cols["AE"] = None
                issues.append("月内用工类型变化，带薪年假须核对实际发生段及适用标准。")
            else:
                # LEAVE_SEGMENTS 按所有实际发生段的月标准共用 L，复用同一公式保留计算精度。
                cols["AE"] = salary_base_columns(
                    kind="PART_TIME",
                    required_days=required,
                    attendance_days=paid,
                    statutory_days=0,
                    annual_days=annual,
                    segments=segments,
                    annual_policy=policy,
                    issues=issues,
                )["AE"]
    if annual is None:
        cols["AE"] = None
    return cols, days
