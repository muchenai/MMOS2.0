"""Calendar-only operating comparisons, without database access."""

from dataclasses import FrozenInstanceError
from datetime import date

import pytest

from modules.annotation.use_cases.operations.periods import (
    ComparisonPeriodReason,
    ComparisonPeriodStatus,
    DateRange,
    PeriodKind,
    resolve_operating_periods,
)


@pytest.mark.parametrize(
    ("kind", "selected", "today", "query", "current", "previous", "fallback", "partial"),
    [
        (
            "day",
            "2026-01-01",
            "2026-10-26",
            ("2026-01-01", "2026-01-01"),
            ("2026-01-01", "2026-01-01"),
            ("2025-12-31", "2025-12-31"),
            False,
            False,
        ),
        (
            "week",
            "2026-01-01",
            "2026-10-26",
            ("2025-12-26", "2026-01-01"),
            ("2025-12-26", "2026-01-01"),
            ("2025-12-19", "2025-12-25"),
            False,
            False,
        ),
        (
            "week",
            "2026-10-23",
            "2026-10-26",
            ("2026-10-23", "2026-10-29"),
            ("2026-10-23", "2026-10-25"),
            ("2026-10-16", "2026-10-18"),
            False,
            True,
        ),
        (
            "week",
            "2026-10-29",
            "2026-10-29",
            ("2026-10-23", "2026-10-29"),
            ("2026-10-23", "2026-10-28"),
            ("2026-10-16", "2026-10-21"),
            False,
            True,
        ),
        (
            "week",
            "2026-10-24",
            "2026-10-24",
            ("2026-10-23", "2026-10-29"),
            ("2026-10-23", "2026-10-23"),
            ("2026-10-16", "2026-10-16"),
            False,
            True,
        ),
        (
            "week",
            "2027-01-01",
            "2027-01-01",
            ("2027-01-01", "2027-01-07"),
            ("2026-12-25", "2026-12-31"),
            ("2026-12-18", "2026-12-24"),
            True,
            False,
        ),
        (
            "month",
            "2026-01-10",
            "2026-10-26",
            ("2026-01-01", "2026-01-31"),
            ("2026-01-01", "2026-01-31"),
            ("2025-12-01", "2025-12-31"),
            False,
            False,
        ),
        (
            "month",
            "2024-03-15",
            "2026-10-26",
            ("2024-03-01", "2024-03-31"),
            ("2024-03-01", "2024-03-31"),
            ("2024-02-01", "2024-02-29"),
            False,
            False,
        ),
        (
            "month",
            "2026-03-31",
            "2026-03-31",
            ("2026-03-01", "2026-03-31"),
            ("2026-03-01", "2026-03-30"),
            ("2026-02-01", "2026-02-28"),
            False,
            True,
        ),
        (
            "month",
            "2024-03-31",
            "2024-03-31",
            ("2024-03-01", "2024-03-31"),
            ("2024-03-01", "2024-03-30"),
            ("2024-02-01", "2024-02-29"),
            False,
            True,
        ),
        (
            "month",
            "2026-02-28",
            "2026-02-28",
            ("2026-02-01", "2026-02-28"),
            ("2026-02-01", "2026-02-27"),
            ("2026-01-01", "2026-01-27"),
            False,
            True,
        ),
        (
            "month",
            "2026-10-26",
            "2026-10-26",
            ("2026-10-01", "2026-10-31"),
            ("2026-10-01", "2026-10-25"),
            ("2026-09-01", "2026-09-25"),
            False,
            True,
        ),
        (
            "month",
            "2026-01-01",
            "2026-01-01",
            ("2026-01-01", "2026-01-31"),
            ("2025-12-01", "2025-12-31"),
            ("2025-11-01", "2025-11-30"),
            True,
            False,
        ),
        (
            "month",
            "2024-03-01",
            "2024-03-01",
            ("2024-03-01", "2024-03-31"),
            ("2024-02-01", "2024-02-29"),
            ("2024-01-01", "2024-01-31"),
            True,
            False,
        ),
    ],
)
def test_calendar_comparison_windows(
    kind, selected, today, query, current, previous, fallback, partial
):
    result = resolve_operating_periods(
        PeriodKind(kind),
        selected_date=date.fromisoformat(selected),
        today=date.fromisoformat(today),
    )

    assert result.query_range == DateRange(*map(date.fromisoformat, query))
    assert result.current_range == DateRange(*map(date.fromisoformat, current))
    assert result.previous_range == DateRange(*map(date.fromisoformat, previous))
    assert result.is_fallback is fallback
    assert result.through_yesterday is partial
    assert result.comparison_status == ComparisonPeriodStatus.READY
    assert result.reason is None
    assert result.can_compare is True


def test_today_day_waits_until_day_has_ended():
    result = resolve_operating_periods(
        PeriodKind.DAY, selected_date=date(2026, 10, 26), today=date(2026, 10, 26)
    )

    assert result.query_range == DateRange(date(2026, 10, 26), date(2026, 10, 26))
    assert result.current_range == result.query_range
    assert result.previous_range == DateRange(date(2026, 10, 25), date(2026, 10, 25))
    assert result.comparison_status == ComparisonPeriodStatus.WAITING
    assert result.reason == ComparisonPeriodReason.DAY_NOT_ENDED
    assert result.can_compare is False
    assert result.is_fallback is False
    assert result.through_yesterday is False


def test_custom_dates_preserve_query_and_have_no_comparison():
    result = resolve_operating_periods(
        PeriodKind.CUSTOM,
        selected_date=date(2026, 10, 1),
        custom_end=date(2026, 10, 9),
        today=date(2026, 10, 26),
    )

    assert result.query_range == DateRange(date(2026, 10, 1), date(2026, 10, 9))
    assert result.current_range is None
    assert result.previous_range is None
    assert result.comparison_status == ComparisonPeriodStatus.NOT_APPLICABLE
    assert result.reason == ComparisonPeriodReason.CUSTOM_RANGE
    assert result.can_compare is False
    assert result.is_fallback is False
    assert result.through_yesterday is False


def test_resolved_periods_and_ranges_cannot_be_changed_by_consumers():
    result = resolve_operating_periods(
        PeriodKind.WEEK, selected_date=date(2026, 10, 23), today=date(2026, 10, 26)
    )

    with pytest.raises(FrozenInstanceError):
        result.query_range = DateRange(date(2026, 10, 1), date(2026, 10, 31))
    with pytest.raises(FrozenInstanceError):
        result.query_range.start = date(2026, 10, 1)


@pytest.mark.parametrize(
    ("kind", "start", "end"),
    [
        (PeriodKind.DAY, date(2026, 12, 25), date(2026, 12, 25)),
        (PeriodKind.WEEK, date(2026, 12, 25), date(2026, 12, 31)),
        (PeriodKind.MONTH, date(2026, 12, 1), date(2026, 12, 31)),
    ],
)
def test_future_period_preserves_query_without_inventing_a_comparison(kind, start, end):
    result = resolve_operating_periods(
        kind, selected_date=date(2026, 12, 25), today=date(2026, 10, 26)
    )

    assert result.query_range == DateRange(start, end)
    assert result.comparison_status == ComparisonPeriodStatus.WAITING
    assert result.reason == ComparisonPeriodReason.FUTURE_PERIOD
    assert result.current_range is None
    assert result.previous_range is None
    assert result.can_compare is False
    assert result.is_fallback is False
    assert result.through_yesterday is False


def test_custom_period_requires_an_explicit_end():
    with pytest.raises(ValueError, match="自定义周期必须指定结束日期"):
        resolve_operating_periods(
            PeriodKind.CUSTOM, selected_date=date(2026, 10, 1), today=date(2026, 10, 26)
        )


def test_date_range_rejects_reversed_bounds():
    with pytest.raises(ValueError, match="结束日期不能早于开始日期"):
        DateRange(date(2026, 10, 26), date(2026, 10, 1))


def test_standard_period_cannot_silently_ignore_custom_end():
    with pytest.raises(ValueError, match="仅自定义周期支持传入结束日期"):
        resolve_operating_periods(
            PeriodKind.MONTH,
            selected_date=date(2026, 10, 1),
            custom_end=date(2026, 10, 9),
            today=date(2026, 10, 26),
        )
