"""2.17.0 §4 月薪试算纯公式。调用方提供已核实的事实；缺数不是零。"""

from collections.abc import Iterable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import (
    ROUND_HALF_UP,
    Context,
    Decimal,
    DecimalException,
    InvalidOperation,
    localcontext,
)
from fractions import Fraction

from .salary_precision import cents_half_up, exact_amount, ratio_amount

type Number = Decimal | int | str

_ZERO = Decimal(0)
_CENT = Decimal("0.01")
_OVERTIME_DIVISOR = Decimal("21.75")
_CONTEXT = Context(prec=38)
_BASE_ITEMS = (("AA", "p"), ("AB", "a"), ("AC", "m"))
_EARNINGS = tuple(f"A{suffix}" for suffix in "ABCDEFGHIJKLMNOPQRST")  # AA:AT，无 AU。
_DEDUCTIONS = ("AV", "AW", "AX", "AY", "AZ")


@contextmanager
def _calculation():
    # 不继承调用处的低精度或舍入模式，也不改变其 Decimal 上下文。
    try:
        with localcontext(_CONTEXT):
            yield
    except DecimalException as exc:
        raise ValueError("数值超出薪资公式可计算的范围") from exc


def _number(value: object, field: str, *, nonnegative: bool = False) -> Decimal:
    if not isinstance(value, (Decimal, int, str)) or isinstance(value, bool):
        raise ValueError(f"{field} 缺失或不是精确数值，请提供 Decimal、整数或十进制文本")
    try:
        amount = value if isinstance(value, Decimal) else Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"{field} 不是有效的十进制数值") from exc
    if not amount.is_finite():
        raise ValueError(f"{field} 必须是有限数值")
    if nonnegative and amount < 0:
        raise ValueError(f"{field} 不得为负")
    return amount


def _required_days(value: Number) -> Decimal:
    days = _number(value, "L 应出勤天数")
    if days <= 0:
        raise ValueError("L 应出勤天数必须大于零")
    return days


@dataclass(frozen=True)
class _Rate:
    amount: Decimal
    unit: str
    monthly_equivalent: Decimal | None


def _split_segments(
    segments: Sequence[Mapping[str, object]], paid_days: Decimal
) -> list[tuple[Decimal, dict[str, _Rate]]]:
    if not isinstance(segments, Sequence) or isinstance(segments, (str, bytes)) or not segments:
        raise ValueError("缺少有序的生效薪资档案或协议分段")
    result = []
    remaining = paid_days
    for i, segment in enumerate(segments, 1):
        label = f"第 {i} 段"
        if not isinstance(segment, Mapping) or "days_before_next" not in segment:
            raise ValueError(f"{label} 缺少分段信息 days_before_next")
        before_next = segment["days_before_next"]
        if i == len(segments):
            if before_next is not None:
                raise ValueError(f"{label} 为末段，days_before_next 必须为 None，使用剩余计薪天数")
            days = remaining
        else:
            days = _number(before_next, f"{label} days_before_next", nonnegative=True)
            if days > remaining:
                raise ValueError(f"{label} 已核分段天数合计超过 O 计薪天数，请复核分段考勤")
            remaining -= days

        rates = {}
        equivalents = segment.get("monthly_equivalents", {})
        if not isinstance(equivalents, Mapping) or not equivalents.keys() <= {"p", "a", "m"}:
            raise ValueError(f"{label} 核准月标准分项无效")
        for column, prefix in _BASE_ITEMS:
            unit = segment.get(f"{prefix}_unit")
            if unit not in ("DAILY", "MONTHLY"):
                raise ValueError(f"{label} {prefix}_unit 缺失或不是 DAILY / MONTHLY")
            key = f"{prefix}_amount"
            amount = _number(segment.get(key), f"{label} {key}", nonnegative=True)
            monthly = None
            if prefix in equivalents:
                monthly = _number(equivalents[prefix], f"{label} 核准月标准", nonnegative=True)
                if unit != "DAILY" or not amount or not monthly:
                    raise ValueError(f"{label} 不能覆盖档案已有的月标准或零分项")
            rates[column] = _Rate(amount, unit, monthly)
        result.append((days, rates))
    return result


def _monthly_basis(rates: Mapping[str, _Rate], field: str) -> Decimal:
    total = _ZERO
    for rate in rates.values():
        if rate.unit == "MONTHLY" or rate.amount == 0:
            total += rate.amount
        elif rate.monthly_equivalent is not None:
            total += rate.monthly_equivalent
        else:
            raise ValueError(f"{field} 需要月标准；有非零日薪项且缺少核定月标准，不得直接相加折算")
    return total


def _extra_pay(issues, calculate):
    # 试算保留有依据的独立列；严格公式调用仍在首个缺项抛错。
    try:
        return calculate()
    except ValueError as err:
        if issues is None:
            raise
        issues.append(str(err))
        return None


def salary_base_columns(
    *,
    kind: str,
    required_days: Number,
    attendance_days: Number,
    statutory_days: Number,
    annual_days: Number,
    segments: Sequence[Mapping[str, object]],
    annual_policy: str | None = None,
    part_time_default_zero: bool = False,
    issues: list[str] | None = None,
) -> dict[str, Decimal | None]:
    """按实际生效标准返回 O、P、AA:AE；不再次打试用折扣、不提前取分。

    分段按生效先后给出，各含 p/a/m_amount、p/a/m_unit 及 days_before_next。
    非末段给本段已核计薪天数（非累计），末段为 None，承接 O 的余数。
    PART_TIME 仅算已核协议的日/月单价；超应勤或特批年假须另核协议，不能套全职公式。
    """
    if kind not in ("FULL_TIME", "INTERN", "PART_TIME"):
        raise ValueError("kind 必须是 FULL_TIME、INTERN 或 PART_TIME")
    with _calculation():
        required = _required_days(required_days)
        attendance = _number(attendance_days, "M 出勤天数", nonnegative=True)
        statutory = _number(statutory_days, "N 法定计薪日", nonnegative=True)
        annual = _number(annual_days, "Q 带薪年假天数", nonnegative=True)
        paid = min(attendance + statutory if kind == "FULL_TIME" else attendance, required)
        overtime = max(attendance - required, _ZERO)
        parts = _split_segments(segments, paid)
        first, last = parts[0][1], parts[-1][1]
        if kind == "FULL_TIME" and last["AA"].unit != "MONTHLY":
            raise ValueError("FULL_TIME 须有生效的月薪底薪；请核实末段 p_unit 与人员类型")
        if kind == "INTERN" and any(rates["AA"].unit != "DAILY" for _, rates in parts):
            raise ValueError("INTERN 的底薪应为日薪；请核实各段 p_unit 与人员类型")
        if annual_policy not in (None, "PRE_CHANGE", "LEAVE_SEGMENTS"):
            raise ValueError("AE 年假计薪规则未经核准")
        if type(part_time_default_zero) is not bool or (
            part_time_default_zero and kind != "PART_TIME"
        ):
            raise ValueError("兼职协议的默认零口径无效")

        columns = {"O": paid, "P": overtime}
        for column, _ in _BASE_ITEMS:
            # 同列月薪先累加“月标准 × 段天数”的分子，共用 L 只除一次；日薪独立累加。
            monthly_numerator = daily_pay = _ZERO
            for days, rates in parts:
                rate = rates[column]
                if rate.unit == "MONTHLY":
                    monthly_numerator += rate.amount * days
                else:
                    daily_pay += rate.amount * days
            columns[column] = ratio_amount(monthly_numerator, required, daily_pay)

        def overtime_pay():
            if not overtime:
                return _ZERO
            if kind == "FULL_TIME":
                return ratio_amount(
                    _monthly_basis(last, "AD 加班工资") * overtime, _OVERTIME_DIVISOR
                )
            if kind == "INTERN":
                return first["AA"].amount * overtime  # X × P，不把日/月补贴加入日薪底薪。
            if not part_time_default_zero:
                raise ValueError("AD 兼职协议未核准超应勤口径，不能套用全职加班工资")
            return _ZERO

        def annual_pay():
            if not annual:
                return _ZERO
            if kind == "PART_TIME" and not annual_policy:
                if part_time_default_zero:
                    return _ZERO
                raise ValueError("AE 兼职协议未核准带薪年假口径")
            if kind == "INTERN" and not annual_policy:
                raise ValueError("AE 实习生有带薪年假，须核对特批依据和月标准")
            if annual_policy == "LEAVE_SEGMENTS":
                days = [
                    _number(s.get("annual_days"), "各段已核年假", nonnegative=True)
                    for s in segments
                ]
                if sum(days, _ZERO) != annual:
                    raise ValueError("AE 各段已核年假之和与封口 Q 不符")
                return ratio_amount(
                    sum(
                        (
                            _monthly_basis(rates, "AE 带薪工资") * q
                            for (_, rates), q in zip(parts, days, strict=True)
                            if q
                        ),
                        _ZERO,
                    ),
                    required,
                )
            return ratio_amount(_monthly_basis(first, "AE 带薪工资") * annual, required)

        return {
            **columns,
            "AD": _extra_pay(issues, overtime_pay),
            "AE": _extra_pay(issues, annual_pay),
        }


def _exact_cents(amount: Decimal, field: str) -> Decimal:
    cents = amount.quantize(_CENT, rounding=ROUND_HALF_UP)
    if cents != amount:
        raise ValueError(f"{field} 不是整分，不能舍入后冒充勾稽相等")
    return cents


def _taxable_and_arrears(columns: Mapping[str, object]) -> tuple[Decimal, Decimal]:
    if not isinstance(columns, Mapping):
        raise ValueError("薪资行必须为以列号作键的映射")
    total = Fraction(0)
    arrears = _ZERO
    for column in _EARNINGS:
        value = columns.get(column)
        if column == "AM" and (value is None or isinstance(value, str) and not value.strip()):
            continue  # 仅在 SUM 中视为空；不改写手工列。
        amount = _number(value, column, nonnegative=column in ("AQ", "AR", "AS"))
        if column == "AS":
            arrears = _exact_cents(amount, "AS 补发应报税")
        if column == "AT" and amount > 0:
            raise ValueError("AT 扣款应为负数或零，不得按正数累加")
        total += exact_amount(amount)
    return cents_half_up(total), arrears


def taxable_salary(columns: Mapping[str, object]) -> Decimal:
    """先单独算 AU = ROUND(SUM(AA:AT), 2)，无需 AV:AZ，用于后续个税核对。"""
    with _calculation():
        return _taxable_and_arrears(columns)[0]


def salary_totals(columns: Mapping[str, object]) -> dict[str, Decimal]:
    """2026-12 起的逐人 AU、BA、BB；不承接 11 月历史口径，不以零代替未导入的代扣。"""
    with _calculation():
        taxable, arrears = _taxable_and_arrears(columns)
        deductions = sum((_number(columns.get(col), col) for col in _DEDUCTIONS), _ZERO)
        withheld = _exact_cents(deductions, "BA 代缴小计")
        net = taxable - arrears - withheld
        if net < 0:
            raise ValueError("BB 实发工资为负，请复核代扣归属；不能直接截为零")
        return {"AU": taxable, "BA": withheld, "BB": net}


def prorated_allowance(
    *,
    eligible: bool,
    required_days: Number,
    paid_days: Number,
    monthly_amount: Number = 500,
) -> Decimal:
    """AL 通勤与 AN 稳岗分别传各自的已核资格与月标准额，按 标准额 × O / L 折算。

    稳岗月标准额取当月生效的稳岗政策（见 ``salary_employment.retention_standard_amount``）；
    未传时保持原 500 元口径。
    """
    if not isinstance(eligible, bool):
        raise ValueError("补贴资格未知，应提供明确的 True 或 False")
    with _calculation():
        required = _required_days(required_days)
        paid = _number(paid_days, "O 计薪天数", nonnegative=True)
        standard = _number(monthly_amount, "补贴月标准额", nonnegative=True)
        if standard == standard.to_integral_value():
            # 政策表存 500.00；整数金额按整数参与运算，输出精度与原 500 口径一致。
            standard = Decimal(int(standard))
        if paid > required:
            raise ValueError("O 计薪天数不能超过 L 应出勤天数")
        return ratio_amount(standard * paid, required) if eligible else _ZERO


def trimmed_manager_mean(positive_manager_totals: Iterable[Number]) -> Decimal:
    """每名经理一笔正提成合计；不按金额去重，样本的岗位与人员去重由供数方核定。"""
    if not isinstance(positive_manager_totals, Iterable) or isinstance(
        positive_manager_totals, (str, bytes, Mapping)
    ):
        raise ValueError("须提供逐名经理的正提成合计样本")
    with _calculation():
        amounts = sorted(_number(value, "经理提成样本") for value in positive_manager_totals)
        if any(amount <= 0 for amount in amounts):
            raise ValueError("经理样本池只接受正提成合计")
        count = len(amounts)
        cut = (count + 9) // 10  # ceil(N × 10%)，不经过浮点。
        kept = count - 2 * cut
        if kept <= 0:
            raise ValueError("经理样本两端各去除 10% 后无剩余样本，应人工复核")
        mean = sum(amounts[cut : count - cut], _ZERO) / kept
        return mean.quantize(_CENT, rounding=ROUND_HALF_UP)


def manager_performance(
    *,
    positive_manager_totals: Iterable[Number],
    leverage: Number,
    base_score: Number,
    evidence_score: Number,
) -> Decimal:
    """AI = E × F × (G + H / 2)；仅截尾后的均值 E 取分，AI 不再取分。"""
    with _calculation():
        mean = trimmed_manager_mean(positive_manager_totals)
        factor = _number(leverage, "F 岗位杠杆", nonnegative=True)
        base = _number(base_score, "G 基础达标得分", nonnegative=True)
        evidence = _number(evidence_score, "H 价值举证得分", nonnegative=True)
        return mean * factor * (base + evidence / 2)


def pm_guaranteed_commission(
    *,
    commission: Number,
    monthly_guarantee: Number,
    required_days: Number,
    covered_workdays: Number,
) -> Decimal:
    """AH 就高公式。传保底有效期覆盖的企业工作日（满月为 L），不是本人出勤 O。"""
    with _calculation():
        profit_share = _number(commission, "项目利润提成", nonnegative=True)
        guarantee = _number(monthly_guarantee, "Offer 月保底", nonnegative=True)
        required = _required_days(required_days)
        covered = _number(covered_workdays, "保底有效期覆盖工作日", nonnegative=True)
        if covered > required:
            raise ValueError("保底有效期覆盖工作日不能超过 L 应出勤天数")
        return max(profit_share, ratio_amount(guarantee * covered, required))
