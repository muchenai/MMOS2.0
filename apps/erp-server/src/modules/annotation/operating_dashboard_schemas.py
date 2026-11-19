from datetime import date, datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from .operating_amount_schemas import OperatingAmountPermissions


class OperatingMetric(Schema):
    permitted: bool = True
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
    amount_permissions: OperatingAmountPermissions = Field(
        default_factory=OperatingAmountPermissions
    )
    period: OperatingDateRange
    totals: OperatingTotals
    quick: dict[str, OperatingTotals]
    project_count: int
    source_issue_project_count: int = 0
    incomplete_project_count: int = 0
    unconfirmed_project_count: int = 0
    unconfirmed_week_count: int = 0
    issues: list[str]
    computed_at: str | None


class OperatingTrendPoint(OperatingDateRange):
    value: str | None
    cost: str | None
    profit: str | None
    complete: bool
    metrics: OperatingTotals


class OperatingSourceReference(Schema):
    id: int
    person_name: str
    employee_no: str
    date: date
    external_category: str = ""


class OperatingSyncErrorCount(Schema):
    code: str
    count: int


class OperatingExplanationReason(Schema):
    code: str
    message: str
    count: int
    dates: list[str]
    record_count: int
    records: list[OperatingSourceReference]
    records_note: str
    job_id: int | None
    job_status: str | None
    can_view_job: bool
    job_errors: list[OperatingSyncErrorCount]


class OperatingExplanationItem(Schema):
    amount_permissions: OperatingAmountPermissions = Field(
        default_factory=OperatingAmountPermissions
    )
    project_id: int
    project_code: str
    project_name: str
    week_start: date
    week_end: date
    report_id: int | None
    report_status: str
    calculation_state: str
    computed_at: str | None
    affected_metrics: list[str]
    reasons: list[OperatingExplanationReason]
    can_create: bool
    can_view_output: bool


class OperatingExplanationsOut(Schema):
    amount_permissions: OperatingAmountPermissions = Field(
        default_factory=OperatingAmountPermissions
    )
    period: OperatingDateRange
    total: int
    offset: int
    limit: int
    matching_project_count: int
    unconfirmed_project_count: int
    unconfirmed_week_count: int
    checked_at: datetime
    items: list[OperatingExplanationItem]


class OperatingTrendOut(Schema):
    amount_permissions: OperatingAmountPermissions = Field(
        default_factory=OperatingAmountPermissions
    )
    points: list[OperatingTrendPoint]
    project_ids: list[int]


class OperatingComparisonItem(Schema):
    amount_permissions: OperatingAmountPermissions = Field(
        default_factory=OperatingAmountPermissions
    )
    project_id: int
    project_name: str
    value: str | None
    cost: str | None
    profit: str | None
    margin: str | None
    metrics: OperatingTotals


class OperatingComparisonOut(Schema):
    ranking_permitted: bool = True
    amount_permissions: OperatingAmountPermissions = Field(
        default_factory=OperatingAmountPermissions
    )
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
        "forbidden",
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
    amount_permissions: OperatingAmountPermissions = Field(
        default_factory=OperatingAmountPermissions
    )
    excluded_source_project_count: int = 0
    periods: OperatingComparisonPeriods
    current: OperatingTotals | None
    previous: OperatingTotals | None
    metrics: dict[str, OperatingAmountComparison]


class OperatingDashboardOut(Schema):
    summary: OperatingSummaryOut
    trend: OperatingTrendOut | None
    comparison: OperatingComparisonOut
    margin_comparison: OperatingComparisonOut
    periods: OperatingPeriodComparisonOut
