from datetime import date, datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from .operating_amount_schemas import OperatingAmountPermissions
from .project_cost_schemas import ActualPeriodOut, ProjectCostMetric


class OperatingStaleRange(Schema):
    project_id: int
    start: date
    end: date
    computed_at: datetime | None


class OperatingMetric(Schema):
    permitted: bool = True
    value: str | None
    complete: bool
    issues: list[str]
    confirmed: bool
    subtotal: str | None = None
    missing_project_count: int = 0
    scope_label: str | None = None
    stale_ranges: list[OperatingStaleRange] = Field(default_factory=list)
    permission_scope: Literal["FULL", "PARTIAL"] | None = None


class OperatingTotals(Schema):
    value: OperatingMetric
    cost: OperatingMetric
    profit: OperatingMetric
    margin: OperatingMetric


class OperatingDateRange(Schema):
    start: date
    end: date


class OperatingActualSummaryOut(ActualPeriodOut):
    partial: bool
    cost_including_company: ProjectCostMetric | None = None
    profit_including_company: ProjectCostMetric | None = None


class OperatingSummaryOut(Schema):
    actual: OperatingActualSummaryOut | None = None
    amount_permissions: OperatingAmountPermissions = Field(
        default_factory=OperatingAmountPermissions
    )
    period: OperatingDateRange
    totals: OperatingTotals
    quick: dict[str, OperatingTotals]
    company_borne_cost: OperatingMetric | None = None
    cost_including_company: OperatingMetric | None = None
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


class OperatingRankMember(Schema):
    project_id: int
    project_name: str
    metrics: OperatingTotals
    includes_unsubmitted: bool


class OperatingGroupRank(Schema):
    group_id: int
    group_name: str | None
    group_code: str | None
    rank: int | None
    reason: Literal["permission_partial", "incomplete_amount"] | None
    metrics: OperatingTotals
    includes_unsubmitted: bool
    members: list[OperatingRankMember]


class OperatingComparisonOut(Schema):
    ranked_groups: list[OperatingGroupRank] = Field(default_factory=list)
    unranked: list[OperatingGroupRank] = Field(default_factory=list)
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


class OperatingWeekMember(Schema):
    project_id: int
    project_name: str
    report_id: int | None
    source: Literal["REPORT", "OUTPUT_PREVIEW"]
    totals: OperatingTotals


class OperatingWeekGroup(Schema):
    group_id: int
    group_name: str | None
    group_code: str | None
    totals: OperatingTotals
    members: list[OperatingWeekMember]


class OperatingGroupWeek(Schema):
    week_start: date
    week_end: date
    totals: OperatingTotals
    groups: list[OperatingWeekGroup]


class OperatingWeeklyGroupsPage(Schema):
    items: list[OperatingGroupWeek]
    total: int


class OperatingDashboardOut(Schema):
    summary: OperatingSummaryOut
    trend: OperatingTrendOut | None
    comparison: OperatingComparisonOut
    margin_comparison: OperatingComparisonOut
    periods: OperatingPeriodComparisonOut
