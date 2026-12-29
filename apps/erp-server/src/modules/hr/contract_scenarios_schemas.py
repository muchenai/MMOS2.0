"""MMOS 2.18.0 闭环 C DTO：主体反查、跨公司换签、实习留任、纯兼职例外、批量补录与社保专项确认书。"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from ninja import Schema
from pydantic import Field


class ResolveContractCompanyIn(Schema):
    person_id: int | None = None
    event_type: Literal[
        "FIRST_SIGN",
        "PART_TIME_EXCEPTION",
        "IN_SERVICE",
        "SAME_COMPANY_RENEWAL",
        "CROSS_COMPANY_RESIGN",
        "RESIGNATION_CERT",
        "SCHOOL_DOC",
    ]
    as_of_date: date
    period_start: date | None = None
    period_end: date | None = None
    explicit_company_id: int | None = None
    source_contract_id: int | None = None
    require_signing_entity: bool = False


class ResolveContractCompanyOut(Schema):
    ok: bool
    error_code: str = ""
    error_message: str = ""
    company_id: int | None = None
    company_name: str = ""
    signing_entity_config_id: int | None = None
    source_contract_id: int | None = None
    termination_company_id: int | None = None
    termination_company_name: str = ""
    termination_entity_config_id: int | None = None
    new_company_id: int | None = None
    new_company_name: str = ""
    new_entity_config_id: int | None = None
    candidate_company_ids: list[int] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 1. 跨公司换签双文书（TC-16）
# ---------------------------------------------------------------------------


class CrossCompanyResignPreflightIn(Schema):
    person_id: int = Field(gt=0)
    original_contract_id: int = Field(gt=0)
    new_company_id: int = Field(gt=0)
    new_starts_on: date
    termination_template_id: int = Field(gt=0)
    new_contract_template_id: int = Field(gt=0)
    termination_field_overrides: dict[str, str] = Field(default_factory=dict)
    new_contract_field_overrides: dict[str, str] = Field(default_factory=dict)
    field_overrides: dict[str, str] = Field(default_factory=dict)


class CrossCompanyResignDocumentPlanOut(Schema):
    doc_role: Literal["TERMINATION", "NEW_CONTRACT"]
    contract_category: str
    company_id: int | None = None
    company_name: str = ""
    signing_entity_config_id: int | None = None
    template_id: int | None = None
    template_name: str = ""
    template_version_id: int | None = None
    template_version_no: int | None = None
    contract_type: str = ""
    blocked: bool = False
    blockers: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    resolved_fields: dict[str, str] = Field(default_factory=dict)


class CrossCompanyResignPreflightOut(Schema):
    ok: bool
    person_id: int
    person_name: str = ""
    employee_no: str = ""
    original_contract_id: int
    new_starts_on: date
    termination_company_id: int | None = None
    termination_company_name: str = ""
    new_company_id: int | None = None
    new_company_name: str = ""
    blockers: list[str] = Field(default_factory=list)
    termination_document: CrossCompanyResignDocumentPlanOut
    new_contract_document: CrossCompanyResignDocumentPlanOut


class CrossCompanyResignDispatchIn(CrossCompanyResignPreflightIn):
    idempotency_key: str = Field(..., min_length=1, max_length=128)


class CrossCompanyResignDispatchOut(Schema):
    cross_company_resign_group_id: str
    batch_id: int
    person_id: int
    original_contract_id: int
    termination_contract_id: int
    termination_company_id: int
    termination_batch_item_id: int
    new_contract_id: int
    new_company_id: int
    new_contract_batch_item_id: int
    replayed: bool = False


# ---------------------------------------------------------------------------
# 2. 实习留任草稿与 65.25 天抵扣试用期（TC-15）
# ---------------------------------------------------------------------------


class InternRetentionPeriodEntryIn(Schema):
    period_key: str = Field(..., min_length=1, max_length=64)
    effective_days: Decimal = Field(..., ge=0)
    overtime_hours: Decimal = Field(default=Decimal("0.00"), ge=0)


class InternRetentionDraftCreateIn(Schema):
    person_id: int = Field(gt=0)
    approval_instance_key: str = Field(..., min_length=1, max_length=128)
    source_intern_contract_id: int | None = None
    target_company_id: int | None = None
    attendance_source: Literal["PAYROLL_FUSION", "RETENTION_LEDGER", "MANUAL_IMPORT"] = (
        "MANUAL_IMPORT"
    )
    attendance_period_start: date | None = None
    attendance_period_end: date | None = None
    attendance_period_key: str = ""
    verified_effective_days: Decimal | None = None
    overtime_hours_excluded: Decimal = Field(default=Decimal("0.00"), ge=0)
    period_entries: list[InternRetentionPeriodEntryIn] = Field(default_factory=list)
    agreed_start_date: date | None = None
    field_overrides: dict[str, str] = Field(default_factory=dict)


class InternRetentionDraftUpdateIn(Schema):
    target_company_id: int | None = None
    source_intern_contract_id: int | None = None
    verified_effective_days: Decimal | None = None
    overtime_hours_excluded: Decimal | None = None
    confirmed_probation_months: str | None = None
    confirmed_regular_salary: Decimal | None = None
    confirmed_probation_salary: Decimal | None = None
    agreed_start_date: date | None = None
    status: Literal["DRAFT", "READY", "CANCELLED"] | None = None
    field_overrides: dict[str, str] | None = None


class InternRetentionDraftOut(Schema):
    id: int
    person_id: int
    person_name: str = ""
    employee_no: str = ""
    approval_instance_key: str
    source_intern_contract_id: int | None = None
    target_company_id: int | None = None
    target_company_name: str = ""
    attendance_source: str
    attendance_period_start: date | None = None
    attendance_period_end: date | None = None
    attendance_period_key: str = ""
    verified_effective_days: str | None = None
    overtime_hours_excluded: str = "0.00"
    deducted_months: str | None = None
    suggested_probation_display: str = ""
    confirmed_probation_months: str = ""
    confirmed_regular_salary: str | None = None
    confirmed_probation_salary: str | None = None
    agreed_start_date: date | None = None
    status: str
    dispatch_batch_id: int | None = None
    dispatched_contract_id: int | None = None
    field_overrides: dict[str, str] = Field(default_factory=dict)
    created: bool = False
    created_at: datetime
    updated_at: datetime


class InternRetentionDraftListOut(Schema):
    total: int
    offset: int
    limit: int
    items: list[InternRetentionDraftOut] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 3. 纯兼职例外项目经理提报与人事审核（TC-13）
# ---------------------------------------------------------------------------


class PartTimeExceptionItemSubmitIn(Schema):
    external_subject_id: int | None = None
    signer_name: str = Field(default="", max_length=128)
    signer_mobile: str = Field(default="", max_length=32)
    signer_id_number: str = Field(default="", max_length=64)
    signer_address: str = Field(default="", max_length=255)
    company_id: int | None = None
    pay_unit: Literal["DAILY", "HOURLY", "MONTHLY"] = "DAILY"
    salary_amount: Decimal | None = None
    reason: str = Field(..., min_length=1, max_length=500)


class PartTimeExceptionBatchSubmitIn(Schema):
    project_id: int = Field(gt=0)
    items: list[PartTimeExceptionItemSubmitIn] = Field(min_length=1, max_length=100)


class PartTimeExceptionOut(Schema):
    id: int
    project_id: int
    project_name: str = ""
    external_subject_id: int | None = None
    external_subject_code: str = ""
    signer_name: str
    signer_identifier: str
    signer_mobile_masked: str = ""
    signer_id_masked: str = ""
    has_verified_identity: bool = False
    signer_address: str = ""
    company_id: int | None = None
    company_name: str = ""
    pay_unit: str
    salary_amount: str | None = None
    reason: str = ""
    status: str
    submitted_by_name: str = "—"
    reviewed_by_name: str = "—"
    review_note: str = ""
    dispatched_contract_id: int | None = None
    created_at: datetime
    updated_at: datetime


class PartTimeExceptionSubmitRowOut(Schema):
    index: int
    outcome: Literal["created", "duplicate", "error"]
    message: str = ""
    request: PartTimeExceptionOut | None = None


class PartTimeExceptionBatchSubmitOut(Schema):
    project_id: int
    created_count: int
    duplicate_count: int
    error_count: int
    results: list[PartTimeExceptionSubmitRowOut] = Field(default_factory=list)


class PartTimeExceptionListOut(Schema):
    total: int
    offset: int
    limit: int
    can_review: bool = False
    items: list[PartTimeExceptionOut] = Field(default_factory=list)


class PartTimeExceptionReviewIn(Schema):
    decision: Literal["APPROVE", "REJECT"]
    company_id: int | None = None
    signer_name: str | None = None
    signer_mobile: str | None = None
    signer_id_number: str | None = None
    signer_address: str | None = None
    pay_unit: Literal["DAILY", "HOURLY", "MONTHLY"] | None = None
    salary_amount: Decimal | None = None
    review_note: str = Field(default="", max_length=500)


# ---------------------------------------------------------------------------
# 4. 历史合同与纸质解除协议批量补录 + 缺主合同提醒（TC-17 / TC-23）
# ---------------------------------------------------------------------------


class HistoricalBackfillItemIn(Schema):
    request_key: str = Field(default="", max_length=128)
    person_id: int | None = None
    employee_no: str = Field(default="", max_length=64)
    company_id: int | None = None
    affiliation: str = Field(default="", max_length=200)
    contract_category: Literal["MAIN", "AUXILIARY", "TERMINATION", "SPECIAL_CONFIRMATION"] = "MAIN"
    contract_type: str = Field(..., min_length=1, max_length=100)
    contract_number: str = Field(default="", max_length=128)
    contract_form: str = Field(default="纸质扫描件", max_length=100)
    term_type: Literal["fixed", "open_ended"] | None = "fixed"
    starts_on: date | None = None
    ends_on: date | None = None
    signed_at: datetime | date | None = None
    termination_effective_on: date | None = None
    replaces_contract_id: int | None = None
    terminates_contract_id: int | None = None
    pdf_base64: str | None = None
    pdf_filename: str = Field(default="", max_length=200)
    reason: str = Field(..., min_length=1, max_length=200)


class HistoricalBackfillBatchIn(Schema):
    items: list[HistoricalBackfillItemIn] = Field(min_length=1, max_length=100)


class HistoricalBackfillRowOut(Schema):
    index: int
    outcome: Literal["bound", "pending_review", "duplicate", "error"]
    contract_id: int | None = None
    person_id: int | None = None
    employee_no: str = ""
    pending_review: bool = False
    message: str = ""


class HistoricalBackfillBatchOut(Schema):
    bound_count: int
    pending_review_count: int
    duplicate_count: int
    error_count: int
    results: list[HistoricalBackfillRowOut] = Field(default_factory=list)


class MissingMainContractPersonOut(Schema):
    person_id: int
    employee_no: str = ""
    name: str
    employment_type: str = ""
    employment_status: str = ""
    company_id: int | None = None
    company_name: str = ""
    department_name: str = ""
    hire_date: date | None = None
    reason: str = ""


class MissingMainContractListOut(Schema):
    total: int
    offset: int
    limit: int
    items: list[MissingMainContractPersonOut] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 5. 社保专项确认书（TC-22，§5.4）
# ---------------------------------------------------------------------------


class SocialSecurityConfirmationCreateIn(Schema):
    person_id: int = Field(gt=0)
    company_id: int | None = None
    labor_relation_stage: Literal["PLANNED", "ESTABLISHED"]
    reason_code: Literal[
        "PRIOR_EMPLOYER_NOT_STOPPED",
        "FLEXIBLE_EMPLOYMENT_TRANSITION",
        "CROSS_REGION_TRANSFER",
        "OTHER",
    ]
    other_reason_detail: str = Field(default="", max_length=500)
    material_deadline: date
    template_id: int | None = None
    note: str = Field(default="", max_length=500)


class SocialSecurityConfirmationOut(Schema):
    contract_id: int
    person_id: int
    person_name: str = ""
    employee_no: str = ""
    company_id: int
    company_name: str = ""
    contract_category: str = "SPECIAL_CONFIRMATION"
    contract_type: str = "社保专项确认书"
    labor_relation_stage: str
    reason_code: str
    reason_label: str
    other_reason_detail: str = ""
    material_deadline: date
    template_id: int | None = None
    created_at: datetime


class SocialSecurityConfirmationListOut(Schema):
    total: int
    offset: int
    limit: int
    items: list[SocialSecurityConfirmationOut] = Field(default_factory=list)


class ContractScenarioOptionsOut(Schema):
    companies: list[dict[str, Any]] = Field(default_factory=list)
    templates: list[dict[str, Any]] = Field(default_factory=list)


class PersonScenarioContractItemOut(Schema):
    id: int
    contract_type: str = ""
    contract_category: str = "MAIN"
    contract_category_label: str = ""
    company_id: int | None = None
    company_name: str = ""
    starts_on: str = ""
    ends_on: str = ""
    state: str = ""
    state_label: str = ""
    is_main: bool = True
    label: str = ""


class PersonScenarioContractListOut(Schema):
    person_id: int
    total: int
    items: list[PersonScenarioContractItemOut] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 6. 跨公司换签双文书（批量）与社保专项确认书（批量）
# ---------------------------------------------------------------------------


class CrossCompanyResignPersonOverrideIn(Schema):
    original_contract_id: int | None = Field(default=None, gt=0)
    termination_field_overrides: dict[str, str] = Field(default_factory=dict)
    new_contract_field_overrides: dict[str, str] = Field(default_factory=dict)


class CrossCompanyResignBatchPreflightIn(Schema):
    person_ids: list[int] = Field(min_length=1, max_length=100)
    source_company_id: int | None = Field(default=None, gt=0)
    new_company_id: int = Field(gt=0)
    new_starts_on: date
    termination_template_id: int = Field(gt=0)
    new_contract_template_id: int = Field(gt=0)
    shared_termination_overrides: dict[str, str] = Field(default_factory=dict)
    shared_new_contract_overrides: dict[str, str] = Field(default_factory=dict)
    per_person_overrides: dict[str, CrossCompanyResignPersonOverrideIn] = Field(
        default_factory=dict
    )


class CrossCompanyResignBatchPreflightItemOut(Schema):
    person_id: int
    person_name: str = ""
    employee_no: str = ""
    ok: bool
    original_contract_id: int | None = None
    original_contract_label: str = ""
    available_main_contracts: list[PersonScenarioContractItemOut] = Field(default_factory=list)
    termination_company_id: int | None = None
    termination_company_name: str = ""
    new_company_id: int | None = None
    new_company_name: str = ""
    blockers: list[str] = Field(default_factory=list)
    termination_document: CrossCompanyResignDocumentPlanOut | None = None
    new_contract_document: CrossCompanyResignDocumentPlanOut | None = None


class CrossCompanyResignBatchPreflightOut(Schema):
    total_count: int
    sendable_count: int
    blocked_count: int
    items: list[CrossCompanyResignBatchPreflightItemOut] = Field(default_factory=list)


class CrossCompanyResignBatchDispatchIn(CrossCompanyResignBatchPreflightIn):
    idempotency_key: str = Field(..., min_length=1, max_length=128)
    skip_blocked: bool = False


class CrossCompanyResignBatchResultOut(Schema):
    person_id: int
    person_name: str = ""
    employee_no: str = ""
    cross_company_resign_group_id: str
    batch_id: int
    termination_contract_id: int
    new_contract_id: int
    replayed: bool = False


class CrossCompanyResignBatchSkippedOut(Schema):
    person_id: int
    person_name: str = ""
    employee_no: str = ""
    reason: str = ""


class CrossCompanyResignBatchDispatchOut(Schema):
    total_count: int
    dispatched_count: int
    skipped_count: int
    failed_count: int
    results: list[CrossCompanyResignBatchResultOut] = Field(default_factory=list)
    skipped_items: list[CrossCompanyResignBatchSkippedOut] = Field(default_factory=list)


class SocialSecurityConfirmationBatchCreateIn(Schema):
    person_ids: list[int] = Field(min_length=1, max_length=100)
    company_id: int | None = None
    labor_relation_stage: Literal["PLANNED", "ESTABLISHED"]
    reason_code: Literal[
        "PRIOR_EMPLOYER_NOT_STOPPED",
        "FLEXIBLE_EMPLOYMENT_TRANSITION",
        "CROSS_REGION_TRANSFER",
        "OTHER",
    ]
    other_reason_detail: str = Field(default="", max_length=500)
    material_deadline: date
    template_id: int | None = None
    note: str = Field(default="", max_length=500)


class SocialSecurityConfirmationBatchFailedItemOut(Schema):
    person_id: int
    person_name: str = ""
    employee_no: str = ""
    error_message: str = ""


class SocialSecurityConfirmationBatchCreateOut(Schema):
    total_count: int
    succeeded_count: int
    failed_count: int
    succeeded_items: list[SocialSecurityConfirmationOut] = Field(default_factory=list)
    failed_items: list[SocialSecurityConfirmationBatchFailedItemOut] = Field(default_factory=list)
