from datetime import date
from decimal import Decimal
from typing import Literal


def _validate_month(month: date) -> None:
    if type(month) is not date or month.day != 1:
        raise ValueError("Cost boundaries must be dates on the first day of a month")


def _validate_value(value: Decimal | None) -> None:
    if value is not None and (not isinstance(value, Decimal) or not value.is_finite() or value < 0):
        raise ValueError("Costs must be finite nonnegative Decimal values or None")


def _validate_timeline(timeline: dict[date, Decimal | None]) -> None:
    for month, value in timeline.items():
        _validate_month(month)
        _validate_value(value)


def plan_cost_change(
    before: dict[date, Decimal | None],
    *,
    month: date,
    value: Decimal | None,
    mode: Literal["FORWARD", "MONTH_ONLY"],
) -> dict[date, Decimal | None]:
    """Return explicit cost boundaries, retaining later changes and missing values."""
    _validate_timeline(before)
    _validate_month(month)
    _validate_value(value)
    if mode not in ("FORWARD", "MONTH_ONLY"):
        raise ValueError("Unknown cost change mode")

    after = before.copy()
    if mode == "MONTH_ONLY":
        if month == date(9999, 12, 1):
            raise ValueError("The next month is outside the supported date range")
        next_month = (
            date(month.year + 1, 1, 1)
            if month.month == 12
            else date(month.year, month.month + 1, 1)
        )
        if next_month not in before:
            applicable_month = max(
                (boundary for boundary in before if boundary <= next_month), default=None
            )
            after[next_month] = before[applicable_month] if applicable_month is not None else None
    after[month] = value
    return after


def changed_cost_intervals(
    before: dict[date, Decimal | None], after: dict[date, Decimal | None]
) -> list[tuple[date, date | None]]:
    """Return merged half-open spans whose effective numeric costs differ."""
    _validate_timeline(before)
    _validate_timeline(after)
    intervals: list[tuple[date, date | None]] = []
    before_value = after_value = None
    start = None
    for month in sorted(before.keys() | after.keys()):
        before_value = before.get(month, before_value)
        after_value = after.get(month, after_value)
        if before_value != after_value:
            if start is None:
                start = month
        elif start is not None:
            intervals.append((start, month))
            start = None
    if start is not None:
        intervals.append((start, None))
    return intervals
