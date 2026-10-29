from datetime import date
from typing import Literal

from ninja import Schema


class OperatingMetric(Schema):
    value: str | None
    complete: bool
    issues: list[str]
    confirmed: bool
    subtotal: str | None = None
    missing_project_count: int = 0


class OperatingTotals(Schema):
    value: OperatingMetric
    cost: OperatingMetric
    profit: OperatingMetric
    margin: OperatingMetric


class OperatingDateRange(Schema):
    start: date
    end: date


class OperatingSummaryOut(Schema):
    period: OperatingDateRange
    totals: OperatingTotals
    quick: dict[str, OperatingTotals]
    project_count: int
    incomplete_project_count: int = 0
    issues: list[str]
    computed_at: str | None


class OperatingTrendPoint(OperatingDateRange):
    value: str | None
    cost: str | None
    profit: str | None
    complete: bool
    metrics: OperatingTotals


class OperatingTrendOut(Schema):
    points: list[OperatingTrendPoint]
    project_ids: list[int]


class OperatingComparisonItem(Schema):
    project_id: int
    project_name: str
    value: str | None
    cost: str | None
    profit: str | None
    margin: str | None
    metrics: OperatingTotals


class OperatingComparisonOut(Schema):
    items: list[OperatingComparisonItem]
    mode: str
    project_ids: list[int]


class OperatingComparisonPeriods(Schema):
    query_range: OperatingDateRange
    current_range: OperatingDateRange | None
    previous_range: OperatingDateRange | None
    comparison_status: Literal["ready", "waiting", "not_applicable"]
    reason: str | None = None
    is_fallback: bool = False
    through_yesterday: bool = False


class OperatingAmountComparison(Schema):
    status: Literal[
        "available",
        "missing",
        "incomplete",
        "calculating",
        "failed",
        "not_calculable",
        "waiting",
        "not_applicable",
    ]
    label: str
    change: str | None = None
    direction: str | None = None
    color: str = "neutral"
    raw_difference: str | None = None
    display_difference: str | None = None
    percent: str | None = None
    includes_unconfirmed: bool = False
    reasons: list[str] = []


class OperatingPeriodComparisonOut(Schema):
    periods: OperatingComparisonPeriods
    current: OperatingTotals | None
    previous: OperatingTotals | None
    metrics: dict[str, OperatingAmountComparison]
