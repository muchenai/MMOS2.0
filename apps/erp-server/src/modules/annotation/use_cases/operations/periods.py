"""Calendar windows from operating-dashboard r27 sections 4.2 and 5.6.

All ranges include both endpoints. These functions only establish date eligibility;
callers must separately check permissions, data completeness and calculation state.
They neither read a clock nor allocate amounts or company working days.
"""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum


class PeriodKind(StrEnum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    CUSTOM = "custom"


class ComparisonPeriodStatus(StrEnum):
    READY = "ready"
    WAITING = "waiting"
    NOT_APPLICABLE = "not_applicable"


class ComparisonPeriodReason(StrEnum):
    DAY_NOT_ENDED = "day_not_ended"
    FUTURE_PERIOD = "future_period"
    CUSTOM_RANGE = "custom_range"


@dataclass(frozen=True, slots=True)
class DateRange:
    start: date
    end: date

    def __post_init__(self):
        if self.end < self.start:
            raise ValueError("Date range end must not precede its start.")


@dataclass(frozen=True, slots=True)
class OperatingPeriods:
    query_range: DateRange
    current_range: DateRange | None
    previous_range: DateRange | None
    comparison_status: ComparisonPeriodStatus
    reason: ComparisonPeriodReason | None = None
    is_fallback: bool = False
    through_yesterday: bool = False

    @property
    def can_compare(self) -> bool:
        """Whether the dates permit comparison, not whether source data is ready."""
        return self.comparison_status == ComparisonPeriodStatus.READY


def resolve_operating_periods(
    kind: PeriodKind,
    *,
    selected_date: date,
    today: date,
    custom_end: date | None = None,
) -> OperatingPeriods:
    """Resolve a selected day/week/month, or an explicit custom inclusive range.

    ``selected_date`` anchors the period; it need not be its first day. ``today``
    must be the caller's business-local date. The full query range never falls
    back or shortens when comparison dates do. Future periods retain the query
    but have no eligible comparison; no future-query business policy is implied.
    """
    kind = PeriodKind(kind)
    if kind == PeriodKind.CUSTOM:
        if custom_end is None:
            raise ValueError("A custom period requires an explicit end date.")
        return OperatingPeriods(
            query_range=DateRange(selected_date, custom_end),
            current_range=None,
            previous_range=None,
            comparison_status=ComparisonPeriodStatus.NOT_APPLICABLE,
            reason=ComparisonPeriodReason.CUSTOM_RANGE,
        )
    if custom_end is not None:
        raise ValueError("Only a custom period accepts a custom end date.")

    query = _whole_period(kind, selected_date)
    if query.start > today:
        return OperatingPeriods(
            query_range=query,
            current_range=None,
            previous_range=None,
            comparison_status=ComparisonPeriodStatus.WAITING,
            reason=ComparisonPeriodReason.FUTURE_PERIOD,
        )

    previous = _whole_period(kind, query.start - timedelta(days=1))
    if kind == PeriodKind.DAY:
        waiting = selected_date == today
        return OperatingPeriods(
            query_range=query,
            current_range=query,
            previous_range=previous,
            comparison_status=(
                ComparisonPeriodStatus.WAITING if waiting else ComparisonPeriodStatus.READY
            ),
            reason=ComparisonPeriodReason.DAY_NOT_ENDED if waiting else None,
        )
    if query.end < today:
        return OperatingPeriods(query, query, previous, ComparisonPeriodStatus.READY)
    if query.start == today:
        return OperatingPeriods(
            query_range=query,
            current_range=previous,
            previous_range=_whole_period(kind, previous.start - timedelta(days=1)),
            comparison_status=ComparisonPeriodStatus.READY,
            is_fallback=True,
        )

    yesterday = today - timedelta(days=1)
    elapsed = yesterday - query.start
    return OperatingPeriods(
        query_range=query,
        current_range=DateRange(query.start, yesterday),
        previous_range=DateRange(previous.start, min(previous.start + elapsed, previous.end)),
        comparison_status=ComparisonPeriodStatus.READY,
        through_yesterday=True,
    )


def _whole_period(kind: PeriodKind, anchor: date) -> DateRange:
    if kind == PeriodKind.DAY:
        return DateRange(anchor, anchor)
    if kind == PeriodKind.WEEK:
        start = anchor - timedelta(days=(anchor.weekday() - 4) % 7)
        return DateRange(start, start + timedelta(days=6))
    return DateRange(
        anchor.replace(day=1), anchor.replace(day=monthrange(anchor.year, anchor.month)[1])
    )
