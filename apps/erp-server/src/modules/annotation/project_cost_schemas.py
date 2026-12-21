from datetime import date, datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from .operating_amount_schemas import OperatingAmountPermissions


class ProjectMemberFinancialSummaryOut(Schema):
    quote_unit_price: str | None
    quote_pricing_method: str | None
    invoiced_amount: str | None
    received_amount: str | None
    invoice_status: str
    receipt_status: str


class ProjectCostMetric(Schema):
    permitted: bool = True
    value: str | None
    complete: bool
    issues: list[str]
    confirmed: bool
    # Known subtotal while ``value`` stays empty for an incomplete metric (2.15.0 §1.3).
    subtotal: str | None = None


class ProjectCostIssue(Schema):
    code: str
    message: str


class ProjectOutputReadinessOut(Schema):
    source_status: str
    sync_status: str
    latest_job_id: int | None
    latest_sync_at: datetime | None
    can_manage: bool
    can_sync: bool


class ProjectCostLine(Schema):
    id: int
    work_date: date
    employee_no: str
    external_subject_id: int | None = None
    external_subject_code: str | None = None
    person_name: str
    position_name: str | None
    source_kind: str
    attendance_hours: str | None
    hourly_cost: str | None
    cost_label: str | None = None
    cost_month: str | None
    external_rate: str | None
    output_quantity: str | None = None
    cost_pricing_method: str | None = None
    cost_quantity_field: str | None = None
    cost_quantity: str | None = None
    cost_quantity_unit: str | None = None
    cost_unit_price: str | None = None
    additional_trial_cost: str | None = None
    amount: str | None
    trial_cost: str | None
    source_version: int
    job_id: int
    report_id: int | None
    week_start: date
    issues: list[str]


class ApprovedSettlementCostOut(ProjectCostMetric):
    subtotal: str | None
    currency: str | None
    record_count: int
    undated_count: int
    undated_amount: str | None
    period_complete: bool
    pending_count: int


class ProjectCostDay(Schema):
    day: date
    value: str | None
    cost: str | None
    profit: str | None


class ActualPeriodOut(Schema):
    acceptance_net: ProjectCostMetric
    invoiced_net: ProjectCostMetric
    cost: ProjectCostMetric
    company_borne_cost: ProjectCostMetric
    profit: ProjectCostMetric


class ProjectCostProfitOut(Schema):
    actual: ActualPeriodOut | None = None
    daily: list[ProjectCostDay]
    approved_settlement: ApprovedSettlementCostOut
    amount_permissions: OperatingAmountPermissions = Field(
        default_factory=OperatingAmountPermissions
    )
    output_readiness: ProjectOutputReadinessOut
    project_id: int
    # Details never switch to the weekly report's checked value (2.15.0 §1.2, §4).
    value_basis: Literal["output"] = "output"
    scope: Literal["all", "custom"]
    date_from: date | None
    date_to: date | None
    totals: dict[str, ProjectCostMetric]
    components: dict[str, ProjectCostMetric]
    can_view_details: bool
    rows: list[ProjectCostLine]
    row_count: int
    offset: int
    limit: int
    pending_cost_label_count: int | None = None
    missing_week_count: int
    issues: list[ProjectCostIssue]
    computed_at: datetime
