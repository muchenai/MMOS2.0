"""Pure amount comparisons from operating dashboard source r27, section 5.6.

Callers supply independently aggregated period totals under identical scope and
permissions. This module neither selects projects nor fills missing amounts.
"""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Literal

Metric = Literal["output", "cost", "profit"]
CalculationState = Literal["success", "pending", "calculating", "failed"]
ComparisonStatus = Literal[
    "available", "missing", "incomplete", "calculating", "failed", "not_calculable"
]
Change = Literal[
    "unchanged",
    "new",
    "increase",
    "decrease",
    "small_increase",
    "small_decrease",
    "loss_reduced",
    "loss_increased",
    "turned_profitable",
    "break_even",
    "turned_loss",
]
Direction = Literal["up", "down", "flat"]
Color = Literal["green", "red", "gray", "neutral"]

_LABELS: dict[Change, str] = {
    "unchanged": "持平",
    "new": "新增",
    "increase": "增加",
    "decrease": "减少",
    "small_increase": "小幅增长",
    "small_decrease": "小幅下降",
    "loss_reduced": "减亏",
    "loss_increased": "增亏",
    "turned_profitable": "扭亏为盈",
    "break_even": "盈亏平衡",
    "turned_loss": "由盈转亏",
}


@dataclass(frozen=True, slots=True)
class AmountComparison:
    status: ComparisonStatus
    label: str
    change: Change | None = None
    direction: Direction | None = None
    color: Color = "neutral"
    raw_difference: Decimal | None = None
    display_difference: Decimal | None = None
    percent: Decimal | None = None
    includes_unconfirmed: bool = False
    reasons: tuple[str, ...] = ()


def _decimal_at_scale(coefficient: int, exponent: int) -> Decimal:
    value = Decimal(coefficient).as_tuple()
    return Decimal((value.sign, value.digits, exponent))


def _difference(current: Decimal, previous: Decimal) -> Decimal:
    """Subtract finite decimal coefficients exactly, without ambient precision."""
    left, right = current.as_tuple(), previous.as_tuple()
    exponent = min(left.exponent, right.exponent)
    left_integer = int(Decimal((left.sign, left.digits, 0)))
    right_integer = int(Decimal((right.sign, right.digits, 0)))
    coefficient = left_integer * 10 ** (left.exponent - exponent) - right_integer * 10 ** (
        right.exponent - exponent
    )
    return _decimal_at_scale(coefficient, exponent)


def _round_half_up(value: Fraction, places: int) -> Decimal:
    """Exact ROUND_HALF_UP, including ties, without intermediate ratio rounding.

    Rational integer arithmetic avoids imposing an unconfirmed monetary precision
    limit or allowing the caller's Decimal context to round before presentation.
    """
    scaled = value * 10**places
    whole, remainder = divmod(abs(scaled.numerator), scaled.denominator)
    if remainder * 2 >= scaled.denominator:
        whole += 1
    if scaled < 0:
        whole = -whole
    return _decimal_at_scale(whole, -places)


def compare_amounts(
    *,
    current_amount: Decimal | None,
    previous_amount: Decimal | None,
    metric: Metric,
    current_complete: bool,
    previous_complete: bool,
    current_calculation_state: CalculationState,
    previous_calculation_state: CalculationState,
    current_confirmed: bool,
    previous_confirmed: bool,
    current_reasons: tuple[str, ...] = (),
    previous_reasons: tuple[str, ...] = (),
) -> AmountComparison:
    """Compare one metric; ``percent=20.0`` means 20.0%, not a fraction.

    Quality flags describe the entire supplied period aggregate, never its
    complete subset. Pending/failed calculations hide old comparisons. Reasons
    carry caller-provided source detail; dates and related records remain the
    caller's responsibility. Display amounts are signed differences in yuan.
    """
    if metric not in ("output", "cost", "profit"):
        raise ValueError("Unknown comparison metric")
    states = (current_calculation_state, previous_calculation_state)
    if any(state not in ("success", "pending", "calculating", "failed") for state in states):
        raise ValueError("Unknown calculation state")
    for amount in (current_amount, previous_amount):
        if amount is not None and not isinstance(amount, Decimal):
            raise TypeError("Amounts must be Decimal totals or None")

    reasons = tuple(current_reasons) + tuple(previous_reasons)
    if "failed" in states:
        return AmountComparison("failed", "计算失败", reasons=reasons or ("计算失败",))
    if any(state in ("pending", "calculating") for state in states):
        return AmountComparison("calculating", "计算中", reasons=reasons or ("计算尚未完成",))
    if not current_complete or not previous_complete:
        return AmountComparison("incomplete", "数据不完整", reasons=reasons or ("数据不完整",))
    if current_amount is None or previous_amount is None:
        missing = tuple(
            label
            for amount, label in (
                (current_amount, "本期金额缺失"),
                (previous_amount, "上期金额缺失"),
            )
            if amount is None
        )
        return AmountComparison("missing", "数据缺失", reasons=reasons + missing)
    if not current_amount.is_finite() or not previous_amount.is_finite():
        return AmountComparison("not_calculable", "无法计算", reasons=reasons + ("金额非有限值",))

    difference = _difference(current_amount, previous_amount)
    direction: Direction = "flat" if difference == 0 else "up" if difference > 0 else "down"
    color: Color = (
        "gray"
        if direction == "flat"
        else "neutral"
        if metric == "cost"
        else "green"
        if direction == "up"
        else "red"
    )
    change: Change = (
        "unchanged" if difference == 0 else "increase" if difference > 0 else "decrease"
    )
    percent = None
    if previous_amount == 0:
        if current_amount > 0:
            change = "new"
    elif previous_amount < 0:
        if metric == "profit" and difference != 0:
            if current_amount > 0:
                change = "turned_profitable"
            elif current_amount == 0:
                change = "break_even"
            else:
                change = "loss_reduced" if difference > 0 else "loss_increased"
    elif metric == "profit" and current_amount < 0:
        change = "turned_loss"
    else:
        percent = _round_half_up(Fraction(difference) / Fraction(previous_amount) * 100, 1)
        if difference != 0 and percent == 0:
            change = "small_increase" if difference > 0 else "small_decrease"

    return AmountComparison(
        status="available",
        label=_LABELS[change],
        change=change,
        direction=direction,
        color=color,
        raw_difference=difference,
        display_difference=_round_half_up(Fraction(difference), 2),
        percent=percent,
        includes_unconfirmed=not (current_confirmed and previous_confirmed),
    )
