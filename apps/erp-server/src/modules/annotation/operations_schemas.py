"""Stable operating report contracts; exact decimals travel as finite numeric strings."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from ninja import Schema
from pydantic import BeforeValidator, Field, model_validator

from erp_server.business import NonEmpty, PositiveId, StrictSchema
from modules.iam.types import FinanceFieldAccessMap

from .operating_amount_schemas import OperatingAmountPermissions


def decimal_text(value):
    if not isinstance(value, str):
        raise ValueError("数值必须使用十进制字符串")
    value = value.strip()
    # Bound parsing/allocation work; this is transport protection, not a monetary business rule.
    if len(value) > 256:
        raise ValueError("数值表示过长，请使用256字符以内的十进制字符串")
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ValueError("请输入有效数值") from None
    if not number.is_finite():
        raise ValueError("请输入有限数值")
    if abs(number.as_tuple().exponent) > 256 or abs(number.adjusted()) > 256:
        raise ValueError("数值指数超出安全解析范围")
    return str(number)


DecimalText = Annotated[str, BeforeValidator(decimal_text), Field(max_length=256)]


def optional_checked_text(value):
    return "" if isinstance(value, str) and not value.strip() else decimal_text(value)


def optional_charge_text(value):
    return "0" if isinstance(value, str) and not value.strip() else decimal_text(value)


CheckedText = Annotated[str, BeforeValidator(optional_checked_text), Field(max_length=256)]
ChargeText = Annotated[str, BeforeValidator(optional_charge_text), Field(max_length=256)]
Version = Annotated[int, Field(strict=True, ge=1)]


class WeeklyFields(StrictSchema):
    checked_quantity: CheckedText = ""
    subsidy: ChargeText = Field(default_factory=lambda: "0")
    extra_cost: ChargeText = Field(default_factory=lambda: "0")
    deviation: NonEmpty
    measures: NonEmpty
    plan_quantity: DecimalText | None = None
    staffing_plan: str = ""
    remarks: str = ""


class OperatingReportCreate(WeeklyFields):
    project_id: PositiveId
    idempotency_key: Annotated[NonEmpty, Field(max_length=200)]
    week_start: date | None = None


class OperatingReportUpdate(StrictSchema):
    version: Version
    checked_quantity: CheckedText | None = None
    subsidy: ChargeText | None = None
    extra_cost: ChargeText | None = None
    deviation: NonEmpty | None = None
    measures: NonEmpty | None = None
    plan_quantity: DecimalText | None = None
    staffing_plan: str | None = None
    remarks: str | None = None

    @model_validator(mode="after")
    def explicit_nulls(self):
        for name in self.model_fields_set - {"plan_quantity"}:
            if getattr(self, name) is None:
                raise ValueError("字段不可清空为null")
        return self


class OperatingCommentUpdate(StrictSchema):
    version: Annotated[int, Field(strict=True, ge=0)]
    comment: str


class OperatingCapabilities(Schema):
    finance_access: bool = False
    can_view_bank_accounts: bool = False
    finance_fields: dict[str, FinanceFieldAccessMap] = Field(default_factory=dict)
    can_view: bool
    can_submit: bool
    can_comment: bool
    is_finance: bool
    can_manage_sources: bool
    can_view_cash_balance: bool = False
    can_view_cash: bool
    can_manage_cash: bool
    can_create_cash: bool = False
    can_allocate_cash: bool = False
    can_manage_external_rates: bool = False
    can_manage_month_days: bool = False
    can_manage_calendar: bool = False
    can_supervise: bool
    scope: Literal["none", "self", "all", "all_except_self", "member"]
    current_week_start: date
    current_week_end: date


class OperatingPeriodManager(Schema):
    id: int
    name: str


class OperatingProject(Schema):
    managers: list[OperatingPeriodManager] | None = None
    amount_permissions: OperatingAmountPermissions = Field(
        default_factory=OperatingAmountPermissions
    )
    id: int
    name: str
    code: str
    group_id: int | None = None
    pm_id: int | None
    pm_name: str
    can_submit: bool


class OperatingProjectPage(Schema):
    items: list[OperatingProject]
    total: int


class OperatingIssue(Schema):
    code: str
    message: str


class OperatingCalculationIssue(OperatingIssue):
    count: int
    source_ids: list[int]
    dates: list[date]
    job_id: int | None


class OperatingCalculationMetric(Schema):
    permitted: bool = True
    key: str
    label: str
    unit: str
    value: str | None
    subtotal: str | None
    complete: bool
    known_count: int
    missing_count: int
    issues: list[OperatingIssue]


class OperatingCalculationRow(Schema):
    source_id: int
    job_id: int
    date: date
    employee_no: str
    external_subject_id: int | None = None
    external_subject_code: str | None = None
    person_name: str
    source_kind: str
    position_name: str | None
    work_type: str
    attendance_hours: str | None
    settlement_hours: str | None
    effective_quantity: str | None
    output_quantity: str | None = None
    cost_pricing_method: str | None = None
    cost_quantity_field: str | None = None
    cost_quantity: str | None = None
    cost_quantity_unit: str | None = None
    cost_unit_price: str | None = None
    additional_trial_cost: str | None = None
    quantity: str | None
    unit_price: str | None
    hourly_cost: str | None
    external_rate: str | None = None
    external_trial_fee: str | None = Field(
        default=None,
        description="来源表试标成本（元）：外部试标行的完整成本；外部正式作业行的独立附加试标费用。",
    )
    external_cost_quantity: str | None = None
    external_pricing_method: str | None = None
    external_rate_date: date | None = None
    external_person_type: str | None = None
    cost_effective_month: str | None = None
    cost_label: str | None = None
    value: str | None
    cost: str | None
    issues: list[OperatingIssue]


class OperatingPositionAttendance(Schema):
    position_name: str | None
    person_count: int
    attendance_hours: str | None
    attendance_days: str | None
    known_count: int
    missing_count: int
    complete: bool
    issues: list[OperatingIssue]


class OperatingCalculationDetail(Schema):
    can_view_quote: bool = Field(default_factory=bool)
    amount_permissions: OperatingAmountPermissions = Field(
        default_factory=OperatingAmountPermissions
    )
    trial_only: bool = False
    cost_only: bool = False
    status: Literal["COMPLETE", "PARTIAL", "UNAVAILABLE"]
    cutoff: date
    pricing_method: str | None
    source_url: str
    latest_sync_id: int | None
    latest_sync_status: str | None
    metrics: list[OperatingCalculationMetric]
    position_attendance: list[OperatingPositionAttendance] | None = None
    rows: list[OperatingCalculationRow]
    issues: list[OperatingCalculationIssue]


class OperatingAuditEvent(Schema):
    id: int
    actor_id: int
    actor_name: str
    action: str
    created_at: datetime
    version: int
    comment_version: int
    changed_fields: list[str]


class OperatingDetailMetric(Schema):
    permitted: bool = True
    key: str
    label: str
    section: Literal["operating", "staffing"]
    value: str | None
    unit: str
    complete: bool
    issues: list[str]


class OperatingLookups(Schema):
    main_project_id: int | None = None
    main_project_name: str | None = None
    mentor_pm_id: int | None = None
    mentor_pm_name: str | None = None
    pricing_method: str | None = None
    unit_price: str | None = None
    first_submission_month: str | None = None


class OperatingFinancialSummary(Schema):
    available: bool
    reason: str
    basis: Literal["PROJECT_CUMULATIVE"]
    accepted_amount: str | None
    invoiced_amount: str | None
    received_amount: str | None
    outstanding_amount: str | None
    unallocated_amount: str | None
    invoice_status: str | None
    receipt_status: str | None


class OperatingReportOut(Schema):
    can_view_quote: bool = Field(default_factory=bool)
    amount_permissions: OperatingAmountPermissions = Field(
        default_factory=OperatingAmountPermissions
    )
    id: int
    inclusion_reasons: list[str] = []
    scope_issues: list[OperatingIssue] = []
    project_id: int
    project_name: str
    project_code: str
    pm_id: int | None
    pm_name: str
    week_start: date
    week_end: date
    first_submitted_at: datetime
    updated_at: datetime
    version: int
    comment_version: int
    checked_quantity: str
    subsidy: str | None
    extra_cost: str | None
    deviation: str
    measures: str
    plan_quantity: str | None
    staffing_plan: str
    remarks: str
    pmo_comment: str
    can_edit: bool
    can_comment: bool
    confirmation_status: str
    calculation_status: str
    computed_at: datetime | None
    input_version: int
    calculated_version: int
    baseline_version: str
    automatic_quantity: str | None
    output_value: str | None
    total_cost: str | None
    profit: str | None
    profit_margin: str | None
    quantity_unit: str | None = None
    reference_unit: str | None = None
    issues: list[OperatingIssue]
    audit: list[OperatingAuditEvent]
    metrics: list[OperatingDetailMetric]
    lookups: OperatingLookups
    financial_summary: OperatingFinancialSummary | None
    calculation_detail: OperatingCalculationDetail | None = None


class OperatingReportPage(Schema):
    items: list[OperatingReportOut]
    total: int


class OperatingWorkItemOut(Schema):
    id: int
    project_id: int
    project_name: str
    pm_id: int | None
    pm_name: str
    kind: str
    title: str
    week_start: date | None
    report_id: int | None
    issues: list[OperatingIssue]
    created_at: datetime
    can_create: bool
    target_url: str


class OperatingWorkItemPage(Schema):
    count: int
    items: list[OperatingWorkItemOut]


class OperatingManager(Schema):
    pm_id: int
    pm_name: str


class OperatingManagerPage(Schema):
    items: list[OperatingManager]
