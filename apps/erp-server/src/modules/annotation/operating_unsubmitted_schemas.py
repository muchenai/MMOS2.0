from datetime import date, datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from .operating_amount_schemas import OperatingAmountPermissions
from .operations_schemas import (
    OperatingCalculationDetail,
    OperatingDetailMetric,
    OperatingIssue,
    OperatingLookups,
)


class OperatingUnsubmittedOut(Schema):
    can_view_quote: bool = Field(default_factory=bool)
    amount_permissions: OperatingAmountPermissions = Field(
        default_factory=OperatingAmountPermissions
    )
    id: None = None
    project_id: int
    project_name: str
    project_code: str
    pm_id: int | None
    pm_name: str
    week_start: date
    week_end: date
    first_submitted_at: None = None
    confirmation_status: Literal["UNSUBMITTED", "RECONCILIATION_REQUIRED", "NOT_REQUIRED"]
    calculation_status: Literal["PREVIEW"]
    can_create: bool
    is_backfill: bool = False
    inclusion_reasons: list[str] = []
    scope_issues: list[OperatingIssue] = []
    baseline_version: str
    computed_at: datetime | None
    automatic_quantity: str | None
    output_value: str | None
    total_cost: str | None
    profit: str | None
    profit_margin: str | None
    quantity_unit: str | None
    reference_unit: str | None
    issues: list[OperatingIssue]
    warnings: list[OperatingIssue]
    metrics: list[OperatingDetailMetric]
    lookups: OperatingLookups
    calculation_detail: OperatingCalculationDetail | None = None


class OperatingUnsubmittedPage(Schema):
    items: list[OperatingUnsubmittedOut]
    total: int
