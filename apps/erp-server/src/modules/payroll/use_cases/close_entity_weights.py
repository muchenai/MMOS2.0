"""发薪底表、报税底表与个税导入共用的主体切点；只需扣款前的 L/O，不读 AV。"""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from ninja.errors import HttpError

TAX_TYPES = {
    "WAGES_SALARIES": "工资薪金",
    "CONTINUOUS_LABOR": "连续劳务",
    "NON_CONTINUOUS_LABOR": "非连续劳务",
}
BASES = ("PAYROLL_PROFILE", "CONTRACT", "INSURANCE", "TAX")


def configured_close_period(month_key):
    raw = getattr(settings, "PAYROLL_CLOSE_CONFIG", {})
    periods = raw.get("periods") if isinstance(raw, dict) else None
    return periods.get(month_key) if isinstance(periods, dict) else None


def configured_tax_split(month_key):
    """仅当财务显式选择按生效日分段时进入该分支；缺少其他依据仍不得过账。"""
    period = configured_close_period(month_key)
    policy = period.get("tax") if isinstance(period, dict) else None
    return (
        policy
        if isinstance(policy, dict) and policy.get("switch") == "EFFECTIVE_DATE_SPLIT"
        else None
    )


def version_entity(policy, version):
    """非发薪档案口径必须逐版绑定真实主体 ID；未绑定不回退。"""
    if policy.get("basis") == "PAYROLL_PROFILE":
        return version.payroll_entity_id
    bindings = policy.get("version_entities")
    if policy.get("basis") in BASES and isinstance(bindings, dict):
        return bindings.get(str(version.pk))
    return None


def approved_payday(period, end):
    try:
        payday = date.fromisoformat(period["pay_date"])
    except (KeyError, TypeError, ValueError):
        raise HttpError(409, "未核对发薪日") from None
    if not 0 <= (payday - end).days <= 62:
        raise HttpError(409, "核准发薪日不在允许的结算窗口")
    return payday


def whole_tax_versions(versions, start, anchor):
    """从本期在职起点连续覆盖到切点；返回最后一版作为整月归属。"""
    selected = [
        v for v in versions if v.effective_from <= anchor and (v.effective_to or anchor) >= start
    ]
    cursor = start
    for v in selected:
        left, right = max(start, v.effective_from), min(anchor, v.effective_to or anchor)
        if v.status != "EFFECTIVE" or left != cursor or right < left:
            raise HttpError(409, "整月报税切点前的有效档案有空档、重叠或未决变更")
        cursor = right + timedelta(days=1) if right < anchor else None
    if not selected or cursor is not None:
        raise HttpError(409, "整月报税切点没有完整的有效档案")
    return selected


def entity_weights(
    side,
    policy,
    versions,
    person,
    month,
    end,
    payday,
    entities,
    working,
    columns,
    *,
    approved_rate_days=None,
    paid_dates=None,
    hire_start=None,
):
    if (
        not isinstance(policy, dict)
        or policy.get("switch")
        not in ("NEW_ENTITY", "MONTH_END", "PAY_DATE", "EFFECTIVE_DATE_SPLIT")
        or policy.get("basis") not in BASES
    ):
        raise HttpError(409, "发薪／报税归属策略未经核准")
    mode = policy["switch"]
    anchor = payday if mode == "PAY_DATE" else end
    selected = [
        v
        for v in versions
        if v.effective_from <= anchor and (not v.effective_to or v.effective_to >= month)
    ]
    effective_start = hire_start or max(month, person.hire_date or month)
    split = mode == "EFFECTIVE_DATE_SPLIT"
    if not split and side == "tax":
        selected = whole_tax_versions(selected, effective_start, anchor)[-1:]
    elif any(v.status != "EFFECTIVE" for v in selected):
        raise HttpError(409, "薪资档案同日变更未决")
    elif not split:
        selected = [v for v in selected if not v.effective_to or anchor <= v.effective_to]
    if not selected or (not split and len(selected) != 1):
        raise HttpError(409, "当前切点没有唯一有效的主体档案")
    if split:
        try:
            required = Decimal(columns["L"])
            if working is None or len(working) != required:
                raise HttpError(409, "主体分段和封口企业日历不一致")
            paid = Decimal(columns["O"])
            if approved_rate_days is not None and (
                not isinstance(approved_rate_days, dict)
                or any(type(k) is not int for k in approved_rate_days)
                or set(approved_rate_days) != {v.pk for v in selected}
                or any(
                    not isinstance(n, Decimal) or not n.is_finite() or n < 0
                    for n in approved_rate_days.values()
                )
                or sum(approved_rate_days.values(), Decimal(0)) != paid
                or not 0 <= paid <= required
            ):
                raise HttpError(409, "核准计薪分段与有效版本或封口计薪天数不符")
            if len(selected) > 1 and (
                policy.get("allocation") != "CONFIRMED_WORKDAY_WEIGHTS"
                or (approved_rate_days is None and paid != required)
            ):
                raise HttpError(409, "未确认按工作日拆发的规则或实际分段天数不足")
        except (KeyError, TypeError, InvalidOperation):
            raise HttpError(409, "主体分段缺少有效的封口出勤依据") from None
    weights = defaultdict(Decimal)
    start = cursor = effective_start
    for v in selected:
        entity = version_entity(policy, v)
        tax = TAX_TYPES.get(v.tax_type) if side == "tax" else None
        if type(entity) is not int or entity not in entities or (side == "tax" and not tax):
            raise HttpError(409, "缺少可验证的独立主体／报税类型")
        key = (entity, tax)
        if split:
            left, right = max(start, v.effective_from), min(end, v.effective_to or end)
            if left != cursor or right < left:
                raise HttpError(409, "主体分段和封口企业日历不一致")
            if approved_rate_days is not None:
                days = approved_rate_days[v.pk]
                max_paid = sum(left <= dt <= right for dt in working) + sum(
                    left <= dt <= right for dt in (paid_dates or ())
                )
                if days > max_paid:
                    raise HttpError(409, "核准计薪天数超出该版本有效区间的可计薪日数")
                weights[key] += days
            else:
                weights[key] += sum(left <= dt <= right for dt in working)
            cursor = right + timedelta(days=1) if right < end else None
        else:
            weights[key] = Decimal(1)
    if split and cursor is not None:
        raise HttpError(409, "主体区间未覆盖工资月")
    positive = {
        key: weights[key]
        for key in sorted(weights)
        if weights[key] > 0 or (split and approved_rate_days is not None)
    }
    if not positive or not any(positive.values()):
        raise HttpError(409, "无可用的分主体权重")
    return positive
