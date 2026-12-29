"""MMOS 2.16.0 薪资体系一期闭环一 REST 与 CLI 契约 Schema。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from ninja import Schema
from pydantic import Field, StrictStr, field_validator

from erp_server.business import NonEmpty, StrictSchema

TaxTypeLiteral = Literal[
    "WAGES_SALARIES",
    "CONTINUOUS_LABOR",
    "NON_CONTINUOUS_LABOR",
    "LABOR_REMUNERATION",
    "INTERN_STIPEND",
]
SalaryLineLiteral = Literal["PROJECT", "FUNCTIONAL"]
PayUnitLiteral = Literal["DAILY", "MONTHLY"]
ChangeTypeLiteral = Literal[
    "INITIAL",
    "CONVERSION",
    "INTERN_LOCATION_CHANGE",
    "TRANSFER",
    "PROMOTION",
    "INTERN_RETENTION",
    "MANUAL_ADJUSTMENT",
]


def _validate_money(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    if not value.is_finite() or value < 0 or value >= Decimal("1e10"):
        raise ValueError("金额必须在 0 到 100 亿之间")
    return value.quantize(Decimal("0.01"))


# ---------------------------------------------------------------------------
# 1. 公司发薪主体
# ---------------------------------------------------------------------------


class PayrollEntityQuery(StrictSchema):
    enabled_only: bool = False
    search: str = Field("", max_length=128)


class PayrollEntityOptionsQuery(StrictSchema):
    enabled_only: bool = True


class PayrollEntityRow(Schema):
    id: int
    code: str
    name: str
    taxpayer_id: str
    region_note: str
    is_enabled: bool
    version: int
    profile_count: int = 0
    created_at: str
    updated_at: str
    updated_by_name: str | None = None


class PayrollEntityListOut(Schema):
    can_manage: bool
    items: list[PayrollEntityRow]
    total: int


class PayrollEntityOptionRow(Schema):
    id: int
    code: str
    name: str
    taxpayer_id: str
    region_note: str
    is_enabled: bool


class PayrollEntityOptionsOut(Schema):
    items: list[PayrollEntityOptionRow]


class PayrollEntityCreateIn(StrictSchema):
    code: NonEmpty = Field(max_length=32)
    name: NonEmpty = Field(max_length=128)
    taxpayer_id: NonEmpty = Field(max_length=64)
    region_note: StrictStr = Field("", max_length=255)


class PayrollEntityUpdateIn(StrictSchema):
    name: NonEmpty = Field(max_length=128)
    taxpayer_id: NonEmpty = Field(max_length=64)
    region_note: StrictStr = Field("", max_length=255)
    reason: StrictStr = Field("", max_length=500)
    expected_version: int = Field(strict=True, ge=1, lt=2**31)


class PayrollEntityStatusIn(StrictSchema):
    is_enabled: bool
    reason: StrictStr = Field("", max_length=500)
    expected_version: int = Field(strict=True, ge=1, lt=2**31)


class PayrollEntityChangeRow(Schema):
    id: int
    entity_id: int
    action: str
    before_snapshot: dict[str, Any]
    after_snapshot: dict[str, Any]
    reason: str
    actor_name: str | None = None
    created_at: str


class PayrollEntityChangesOut(Schema):
    items: list[PayrollEntityChangeRow]


# ---------------------------------------------------------------------------
# 2. 个人薪资档案 & 生效期多版本 & 同日冲突 & 线路分段
# ---------------------------------------------------------------------------


class PayrollProfileListQuery(StrictSchema):
    search: str = Field("", max_length=128)
    payroll_entity_id: int | None = Field(None, gt=0, lt=2**63)
    salary_line: Literal["", "PROJECT", "FUNCTIONAL"] = ""
    cost_label: str = Field("", max_length=64)
    has_conflict: bool | None = None
    employment_status: str = Field("", max_length=32)
    offset: int = Field(0, ge=0)
    limit: int = Field(20, ge=1, le=100)


class PayrollProfileListRow(Schema):
    id: int
    person_id: int
    employee_no: str
    person_name: str
    employment_status: str
    employment_type: str
    department_name: str
    position_name: str
    payroll_entity_id: int
    payroll_entity_name: str
    payroll_entity_current_name: str | None = None
    payroll_entity_enabled: bool
    tax_type: str
    salary_line: str
    position_grade: str
    is_probation: bool
    probation_ratio: str
    probation_end_date: str | None = None
    p_amount: str
    p_unit: str
    a_amount: str
    a_unit: str
    m_amount: str
    m_unit: str
    retention_subsidy_active: bool
    retention_subsidy_amount: str
    current_cost_label: str
    effective_cost_label: str
    cost_source_mode: str
    payroll_card_summary: str | None = None
    id_number_masked: str | None = None
    has_conflict: bool
    version: int
    updated_at: str


class PayrollProfilePageOut(Schema):
    can_manage: bool
    can_change_bank_card: bool
    can_manage_special_cost: bool
    can_export_sensitive: bool
    items: list[PayrollProfileListRow]
    total: int
    offset: int
    limit: int


class PayrollProfilePersonOptionsQuery(StrictSchema):
    search: str = Field("", max_length=128)
    limit: int = Field(20, ge=1, le=50)


class PayrollProfilePersonOptionRow(Schema):
    person_id: int
    employee_no: str
    name: str
    employment_status: str
    employment_type: str
    department_name: str
    position_name: str
    default_salary_line: str
    default_payroll_entity_id: int | None = None
    default_p_unit: str
    default_a_unit: str
    default_m_unit: str
    probation_start_date: str | None = None


class PayrollProfilePersonOptionsOut(Schema):
    items: list[PayrollProfilePersonOptionRow]


class PayrollProfileVersionRow(Schema):
    id: int
    version_no: int
    effective_from: str
    effective_to: str | None = None
    change_type: str
    status: str
    conflict_group_date: str | None = None
    sort_order: int
    payroll_entity_id: int
    payroll_entity_name: str
    payroll_entity_current_name: str | None = None
    payroll_entity_enabled: bool
    tax_type: str
    salary_line: str
    p_amount: str
    p_unit: str
    a_amount: str
    a_unit: str
    m_amount: str
    m_unit: str
    is_probation: bool
    probation_ratio: str
    probation_months: int | None = None
    probation_end_date: str | None = None
    intern_probation_offset_days: int
    position_grade: str
    default_performance_plan: str
    pm_guaranteed_performance: str | None = None
    pm_guaranteed_until: str | None = None
    approval_ref: str
    reason: str
    cost_label_snapshot: str
    created_by_name: str | None = None
    created_at: str


class PayrollLineSegmentRow(Schema):
    id: int
    salary_line: str
    effective_from: str
    effective_to: str | None = None
    source_version_id: int | None = None
    reason: str
    created_by_name: str | None = None
    created_at: str


class PayrollBankCardRow(Schema):
    account_id: int
    bank_name: str
    branch_name: str
    account_number_masked: str
    last4: str
    state: str
    is_payroll_card: bool


class PayrollCardChangeLogRow(Schema):
    id: int
    person_id: int
    action: str
    from_account_id: int | None = None
    from_bank_name: str
    from_last4: str
    to_account_id: int
    to_bank_name: str
    to_last4: str
    effective_at: str
    reason: str
    approval_ref: str
    entrypoint: str
    actor_name: str | None = None
    created_at: str


class PayrollCostGradeInfo(Schema):
    effective_label: str
    standard_label: str
    source_mode: str
    special_plan_id: int | None = None
    special_plan_name: str | None = None
    special_effective_from: str | None = None
    special_effective_to: str | None = None
    daily_rate: str | None = None
    in_delivery_scope: bool | None = None
    specialist_m_nonzero: bool | None = None


class PayrollSpecialCostPlanRow(Schema):
    id: int
    person_id: int
    plan_name: str
    label: str
    daily_rate: str | None = None
    effective_from: str
    effective_to: str
    note: str
    is_active: bool
    status: str
    version: int
    updated_by_name: str | None = None
    created_at: str
    updated_at: str


class PayrollCostGradeLogRow(Schema):
    id: int
    trigger_version_id: int | None = None
    special_plan_id: int | None = None
    before_label: str
    after_label: str
    source_mode: str
    effective_month: str
    reason: str
    actor_name: str | None = None
    created_at: str


class PayrollProfileDetailOut(Schema):
    id: int
    person_id: int
    employee_no: str
    person_name: str
    employment_status: str
    employment_type: str
    department_name: str
    position_name: str
    payroll_entity_id: int
    payroll_entity_name: str
    payroll_entity_current_name: str | None = None
    payroll_entity_enabled: bool
    tax_type: str
    salary_line: str
    position_grade: str
    default_performance_plan: str
    is_probation: bool
    probation_ratio: str
    probation_months: int | None = None
    probation_end_date: str | None = None
    pm_guaranteed_performance: str | None = None
    pm_guaranteed_until: str | None = None
    retention_subsidy_active: bool
    retention_subsidy_amount: str
    retention_subsidy_effective_month: str | None = None
    retention_subsidy_cancelled_month: str | None = None
    retention_subsidy_note: str
    id_number_masked: str | None = None
    has_id_number: bool
    version: int
    as_of: str
    as_of_version: PayrollProfileVersionRow | None = None
    conflict_dates: list[str]
    versions: list[PayrollProfileVersionRow]
    line_segments: list[PayrollLineSegmentRow]
    current_card: PayrollBankCardRow | None = None
    bank_cards: list[PayrollBankCardRow]
    card_change_logs: list[PayrollCardChangeLogRow]
    cost_grade: PayrollCostGradeInfo
    special_cost_plans: list[PayrollSpecialCostPlanRow]
    cost_grade_logs: list[PayrollCostGradeLogRow]
    can_manage: bool
    can_change_bank_card: bool
    can_manage_special_cost: bool
    can_export_sensitive: bool
    created_at: str
    updated_at: str


class PayrollPersonProfileSummaryDetail(Schema):
    profile_id: int
    payroll_entity_name: str
    payroll_entity_enabled: bool
    tax_type: str
    salary_line: str
    position_grade: str
    default_performance_plan: str
    is_probation: bool
    probation_ratio: str
    probation_end_date: str | None = None
    p_amount: str
    p_unit: str
    a_amount: str
    a_unit: str
    m_amount: str
    m_unit: str
    pm_guaranteed_performance: str | None = None
    pm_guaranteed_until: str | None = None
    retention_subsidy_active: bool
    retention_subsidy_amount: str
    effective_cost_label: str
    standard_cost_label: str
    cost_source_mode: str
    effective_from: str | None = None


class PayrollPersonProfileSummaryOut(Schema):
    authorized: bool
    has_profile: bool
    person_id: int
    summary: PayrollPersonProfileSummaryDetail | None = None


class PayrollProfileCreateIn(StrictSchema):
    person_id: int = Field(strict=True, gt=0, lt=2**63)
    effective_from: date
    payroll_entity_id: int | None = Field(None, gt=0, lt=2**63)
    tax_type: TaxTypeLiteral = "WAGES_SALARIES"
    salary_line: SalaryLineLiteral | None = None
    position_grade: StrictStr = Field("", max_length=64)
    default_performance_plan: StrictStr = Field("", max_length=128)
    is_probation: bool = False
    probation_ratio: Decimal = Field(default=Decimal("0.8000"), gt=0, le=1)
    probation_months: int | None = Field(None, ge=1, le=24)
    probation_end_date: date | None = None
    intern_probation_offset_days: int = Field(default=0, ge=0, le=366)
    p_amount: Decimal = Field(default=Decimal("0.00"))
    p_unit: PayUnitLiteral | None = None
    a_amount: Decimal = Field(default=Decimal("0.00"))
    a_unit: PayUnitLiteral | None = None
    m_amount: Decimal = Field(default=Decimal("0.00"))
    m_unit: PayUnitLiteral | None = None
    pm_guaranteed_performance: Decimal | None = None
    pm_guaranteed_until: date | None = None
    id_number: StrictStr | None = Field(None, max_length=64)
    approval_ref: StrictStr = Field("", max_length=128)
    reason: StrictStr = Field("", max_length=500)

    @field_validator("p_amount", "a_amount", "m_amount", "pm_guaranteed_performance")
    @classmethod
    def check_money(cls, value):
        return _validate_money(value)


class PayrollProfileVersionCreateIn(StrictSchema):
    effective_from: date
    change_type: Literal[
        "CONVERSION",
        "INTERN_LOCATION_CHANGE",
        "TRANSFER",
        "PROMOTION",
        "INTERN_RETENTION",
        "MANUAL_ADJUSTMENT",
    ]
    expected_version: int = Field(strict=True, ge=1, lt=2**31)
    payroll_entity_id: int | None = Field(None, gt=0, lt=2**63)
    tax_type: TaxTypeLiteral | None = None
    salary_line: SalaryLineLiteral | None = None
    p_amount: Decimal
    p_unit: PayUnitLiteral
    a_amount: Decimal
    a_unit: PayUnitLiteral
    m_amount: Decimal
    m_unit: PayUnitLiteral
    is_probation: bool | None = None
    probation_ratio: Decimal | None = Field(None, gt=0, le=1)
    probation_months: int | None = Field(None, ge=1, le=24)
    probation_end_date: date | None = None
    intern_probation_offset_days: int = Field(default=0, ge=0, le=366)
    position_grade: StrictStr | None = Field(None, max_length=64)
    default_performance_plan: StrictStr | None = Field(None, max_length=128)
    pm_guaranteed_performance: Decimal | None = None
    pm_guaranteed_until: date | None = None
    approval_ref: StrictStr = Field("", max_length=128)
    reason: StrictStr = Field("", max_length=500)

    @field_validator("p_amount", "a_amount", "m_amount", "pm_guaranteed_performance")
    @classmethod
    def check_money(cls, value):
        return _validate_money(value)


class PayrollConflictResolveIn(StrictSchema):
    conflict_date: date
    ordered_version_ids: list[int] = Field(min_length=2, max_length=20)
    reason: NonEmpty = Field(max_length=500)
    expected_version: int = Field(strict=True, ge=1, lt=2**31)


class PayrollLineSegmentCreateIn(StrictSchema):
    salary_line: SalaryLineLiteral
    effective_from: date
    reason: StrictStr = Field("", max_length=255)
    expected_version: int = Field(strict=True, ge=1, lt=2**31)


class PayrollIdentityUpdateIn(StrictSchema):
    id_number: NonEmpty = Field(max_length=64)
    reason: StrictStr = Field("", max_length=500)


class PayrollIdentityOut(Schema):
    person_id: int
    id_number_masked: str
    updated_at: str


class PayrollRetentionSubsidyIn(StrictSchema):
    active: bool
    amount: Decimal = Field(default=Decimal("500.00"))
    effective_month: date | None = None
    cancelled_month: date | None = None
    note: StrictStr = Field("", max_length=255)
    expected_version: int = Field(strict=True, ge=1, lt=2**31)

    @field_validator("amount")
    @classmethod
    def check_amount(cls, value):
        return _validate_money(value)


# ---------------------------------------------------------------------------
# 3. 唯一发薪卡
# ---------------------------------------------------------------------------


class PayrollCardOverviewOut(Schema):
    person_id: int
    can_change: bool
    current_card: PayrollBankCardRow | None = None
    cards: list[PayrollBankCardRow]
    change_logs: list[PayrollCardChangeLogRow]


class PayrollCardSwitchIn(StrictSchema):
    target_account_id: int | None = Field(None, gt=0, lt=2**63)
    bank_name: StrictStr | None = Field(None, max_length=200)
    branch_name: StrictStr = Field("", max_length=300)
    account_number: StrictStr | None = Field(None, max_length=64)
    reason: NonEmpty = Field(max_length=500)
    approval_ref: StrictStr = Field("", max_length=128)
    entrypoint: Literal["PAYROLL_PROFILE", "PERSON_BANK_TAB"] = "PAYROLL_PROFILE"


class PayrollCardSwitchOut(Schema):
    person_id: int
    current_card: PayrollBankCardRow
    cards: list[PayrollBankCardRow]
    change_log: PayrollCardChangeLogRow


# ---------------------------------------------------------------------------
# 4. 16 项成本标签目录 & 特殊成本方案
# ---------------------------------------------------------------------------


class CostGradeCatalogItem(Schema):
    label: str
    display_name: str | None = None
    daily_rate: str | None = None
    reference_salary_lower: int | None = None
    reference_salary_upper: int | None = None
    description: str
    persona: str | None = None
    is_grade_band: bool


class CostGradeCatalogOut(Schema):
    items: list[CostGradeCatalogItem]


class PayrollSpecialCostPlanListOut(Schema):
    items: list[PayrollSpecialCostPlanRow]


class PayrollSpecialCostPlanCreateIn(StrictSchema):
    plan_name: NonEmpty = Field(max_length=128)
    label: NonEmpty = Field(max_length=64)
    effective_from: date
    effective_to: date
    daily_rate: Decimal | None = None
    note: StrictStr = Field("", max_length=500)

    @field_validator("daily_rate")
    @classmethod
    def check_rate(cls, value):
        return _validate_money(value)


class PayrollSpecialCostPlanDeactivateIn(StrictSchema):
    reason: StrictStr = Field("", max_length=500)
    expected_version: int = Field(strict=True, ge=1, lt=2**31)


# ---------------------------------------------------------------------------
# 5. 受控敏感明文查看 / 导出 / 审计日志
# ---------------------------------------------------------------------------


class PayrollSensitiveRevealIn(StrictSchema):
    fields: list[Literal["bank_card", "id_number"]] = Field(min_length=1, max_length=2)
    reason: NonEmpty = Field(max_length=500)


class PayrollSensitiveRevealOut(Schema):
    person_id: int
    bank_name: str | None = None
    bank_card_plain: str | None = None
    id_number_plain: str | None = None
    audit_log_id: int


class PayrollSensitiveExportIn(StrictSchema):
    reason: NonEmpty = Field(max_length=500)
    person_ids: list[int] | None = Field(None, max_length=500)
    include_plaintext: bool = True


class PayrollSensitiveExportOut(Schema):
    filename: str
    content_csv: str
    row_count: int
    export_sha256: str
    audit_log_id: int


class PayrollSensitiveAuditLogQuery(StrictSchema):
    person_id: int | None = Field(None, gt=0, lt=2**63)
    action: str = Field("", max_length=64)
    offset: int = Field(0, ge=0)
    limit: int = Field(20, ge=1, le=100)


class PayrollSensitiveAuditLogRow(Schema):
    id: int
    actor_name: str | None = None
    person_id: int | None = None
    person_name: str | None = None
    action: str
    object_type: str
    object_id: str
    reason: str
    export_sha256: str | None = None
    created_at: str


class PayrollSensitiveAuditLogPageOut(Schema):
    items: list[PayrollSensitiveAuditLogRow]
    total: int
    offset: int
    limit: int
