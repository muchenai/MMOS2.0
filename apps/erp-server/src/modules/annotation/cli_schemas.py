"""Explicit CLI output projections, frozen independently of browser DTO expansion.

Fields mirror the reviewed public domain schemas at M1b. New browser fields require
an explicit CLI contract review before being added here.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from ninja import Schema
from pydantic import Field, model_serializer

from modules.iam.types import FinanceFieldAccessMap

from .schemas import RequirementAttachment, TrialFailureOut


class CliSparseProjection(Schema):
    """Project only reviewed keys while preserving sparse JSON and explicit nulls."""

    @model_serializer(mode="wrap")
    def serialize_present_fields(self, handler):
        values = handler(self)
        return {key: value for key, value in values.items() if key in self.model_fields_set}


class CliSnapshotPerson(CliSparseProjection):
    id: int | None = None
    name: str | None = None
    employee_no: str | None = None
    status: str | None = None
    employment_status: str | None = None


class CliRequirementSnapshot(CliSparseProjection):
    name: str | None = None
    source_text: str | None = None
    customer_id: int | None = None
    business_type: str | None = None
    pricing_method: str | None = None
    confidentiality_level: str | None = None
    business_tags: str | None = None
    domain_knowledge: str | None = None
    languages: str | None = None
    tool_capabilities: str | None = None
    rule_document_url: str | None = None
    claim_deadline: date | Literal[""] | None = None
    expires_at: datetime | Literal[""] | None = None
    personnel_profile: str | None = None
    headcount: int | Literal[""] | None = None
    personnel_level: str | None = None
    expected_city: str | None = None
    resource_start_date: date | Literal[""] | None = None
    resource_end_date: date | Literal[""] | None = None
    target_efficiency: str | None = None
    target_accuracy: str | None = None
    accepts_part_time: bool | None = None
    daily_hours: str | None = None
    flow_revision: int | None = None
    can_relist: bool | None = None
    can_edit: bool | None = None
    can_submit: bool | None = None
    can_claim: bool | None = None
    can_unpublish: bool | None = None
    unpublished_at: datetime | None = None
    unpublish_reason: str | None = None
    unpublish_source: str | None = None
    id: int | None = None
    requirement_code: str | None = None
    version: int | None = None
    status: str | None = None
    claim: CliRequirementClaimSummary | None = None


class CliCompanySnapshot(Schema):
    company_id: int | None = None
    company_code: str | None = None
    customer_id: int | None = None
    customer_code: str | None = None
    customer_name: str | None = None
    short_name: str | None = None
    full_name: str | None = None
    status: str | None = None


class CliApplicationSnapshot(CliSparseProjection):
    requires_trial: bool | None = None
    quotation_timing: str | None = None
    auto_create_feishu_group: bool | None = None
    plan_end_date: date | None = None
    company_id: int | None = None
    company_snapshot: CliCompanySnapshot | None = None
    project_name: str | None = None
    project_code: str | None = None
    project_type: str | None = None
    purpose: str | None = None
    remarks: str | None = None
    management_document_url: str | None = None
    key_progress: str | None = None
    task_type: str | None = None
    business_type: str | None = None
    security_level: str | None = None
    confidentiality_level: str | None = None
    risk_level: str | None = None
    execution_plan: str | None = None
    terminal: str | None = None
    project_tag: str | None = None
    customer_name: str | None = None
    customer_code: str | None = None
    customer_type: str | None = None
    main_project_name: str | None = None
    pm_name: str | None = None
    pm_employee_no: str | None = None
    initiator_name: str | None = None
    pa: str | None = None
    qa_lead: str | None = None
    deputy_pm: str | None = None
    mentor_pm: str | None = None
    pa_name: str | None = None
    qa_lead_name: str | None = None
    deputy_pm_name: str | None = None
    mentor_pm_name: str | None = None
    pa_employee_no: str | None = None
    qa_lead_employee_no: str | None = None
    deputy_pm_employee_no: str | None = None
    mentor_pm_employee_no: str | None = None
    requirement_id: int | None = None
    parent_id: int | None = None
    parent_version: int | None = None
    customer_id: int | None = None
    pm_id: int | None = None
    deputy_pm_id: int | None = None
    mentor_pm_id: int | None = None
    pa_id: int | None = None
    qa_lead_id: int | None = None
    version: int | None = None
    pa_ids: list[int] | None = None
    qa_lead_ids: list[int] | None = None
    customer_poc_ids: list[int] | None = None
    customer_pm_ids: list[int] | None = None
    resource_bp_ids: list[int] | None = None
    start_date: date | Literal[""] | None = None
    started_on: date | Literal[""] | None = None
    ended_on: date | Literal[""] | None = None
    pa_people: list[CliSnapshotPerson] | None = None
    qa_lead_people: list[CliSnapshotPerson] | None = None
    requirement: CliRequirementSnapshot | None = None
    name: str | None = None
    pricing_method: str | None = None
    business_tags: str | None = None
    domain_knowledge: str | None = None
    languages: str | None = None
    tool_capabilities: str | None = None
    rule_document_url: str | None = None
    claim_deadline: date | Literal[""] | None = None
    expires_at: datetime | Literal[""] | None = None
    personnel_profile: str | None = None
    headcount: int | Literal[""] | None = None
    personnel_level: str | None = None
    expected_city: str | None = None
    resource_start_date: date | Literal[""] | None = None
    resource_end_date: date | Literal[""] | None = None
    target_efficiency: str | None = None
    target_accuracy: str | None = None
    accepts_part_time: bool | None = None
    daily_hours: str | None = None
    id: int | None = None
    initiator_employee_no: str | None = None


class CliApplicationQuotation(CliSparseProjection):
    pricing_method: str | None = None
    unit_price: str | None = None
    currency: str | None = None


class CliApplicationReview(CliSparseProjection):
    edit_reason: str | None = None
    decision: str | None = None
    reason: str | None = None
    reviewer_id: int | None = None
    reviewer_name: str | None = None
    round: int | None = None
    decided_at: datetime | Literal[""] | None = None
    project_id: int | None = None


class CliApplicationWithdrawal(CliSparseProjection):
    reason: str | None = None
    actor_id: int | None = None
    at: datetime | None = None
    round: int | None = None


class CliApplicationInitiation(CliSparseProjection):
    method: str | None = None
    actor_id: int | None = None
    at: datetime | None = None
    basis: str | None = None
    snapshot: CliApplicationSnapshot | None = None


class CliHistoricalImportMetadata(CliSparseProjection):
    batch_id: int | None = None
    row_key: str | None = None
    source_url: str | None = None
    source_label: str | None = None
    original_project_code: str | None = None


class CliProjectOutputActivityFact(CliSparseProjection):
    id: int | None = None
    source_record_key: str | None = None
    job_id: int | None = None
    output_quantity: str | None = None
    effective_quantity: str | None = None


class CliProjectEvidence(CliSparseProjection):
    quote_id: int | None = None
    acceptance_id: int | None = None
    final_acceptance_id: int | None = None
    acceptance_ids: list[int] | None = None
    pending_acceptance_ids: list[int] | None = None
    maintenance_action: str | None = None
    maintenance_event_id: int | None = None
    trigger: str | None = None
    flow_revision: int | None = None
    kind: str | None = None
    submitted: bool | None = None
    group_id: int | None = None
    billing_application_id: int | None = None
    business_date: date | Literal[""] | None = None
    fact_ids: list[int] | None = None
    facts: list[CliProjectOutputActivityFact] | None = None
    logical_source_id: str | None = None
    error_code: str | None = None


class CliProjectChange(CliSparseProjection):
    project_name: str | None = None
    project_code: str | None = None
    project_type: str | None = None
    purpose: str | None = None
    remarks: str | None = None
    management_document_url: str | None = None
    key_progress: str | None = None
    task_type: str | None = None
    business_type: str | None = None
    security_level: str | None = None
    confidentiality_level: str | None = None
    risk_level: str | None = None
    execution_plan: str | None = None
    terminal: str | None = None
    project_tag: str | None = None
    customer_name: str | None = None
    customer_code: str | None = None
    customer_type: str | None = None
    main_project_name: str | None = None
    pm_name: str | None = None
    pm_employee_no: str | None = None
    initiator_name: str | None = None
    pa: str | None = None
    qa_lead: str | None = None
    deputy_pm: str | None = None
    mentor_pm: str | None = None
    pa_name: str | None = None
    qa_lead_name: str | None = None
    deputy_pm_name: str | None = None
    mentor_pm_name: str | None = None
    pa_employee_no: str | None = None
    qa_lead_employee_no: str | None = None
    deputy_pm_employee_no: str | None = None
    mentor_pm_employee_no: str | None = None
    requirement_id: int | None = None
    parent_id: int | None = None
    parent_version: int | None = None
    customer_id: int | None = None
    pm_id: int | None = None
    deputy_pm_id: int | None = None
    mentor_pm_id: int | None = None
    pa_id: int | None = None
    qa_lead_id: int | None = None
    version: int | None = None
    pa_ids: list[int] | None = None
    qa_lead_ids: list[int] | None = None
    customer_poc_ids: list[int] | None = None
    customer_pm_ids: list[int] | None = None
    resource_bp_ids: list[int] | None = None
    start_date: date | Literal[""] | None = None
    started_on: date | Literal[""] | None = None
    ended_on: date | Literal[""] | None = None
    pa_people: list[CliSnapshotPerson] | None = None
    qa_lead_people: list[CliSnapshotPerson] | None = None
    requirement: CliRequirementSnapshot | None = None
    status: str | None = None
    state: str | None = None
    source_kind: str | None = None
    error_code: str | None = None
    missing_columns: list[str] | None = None
    commercial_workflow_version: int | None = None
    project_origin: str | None = None
    historical_import_metadata: CliHistoricalImportMetadata | None = None
    evidence: CliProjectEvidence | str | None = None
    record_id: int | str | None = None
    record_type: str | None = None


class CliQuotationChange(CliSparseProjection):
    source: CliQuotationSource | None = None
    flow_revision: int | None = None
    project_type: str | None = None
    project_id: int | None = None
    project_code: str | None = None
    project_name: str | None = None
    customer_name: str | None = None
    pm_name: str | None = None
    project_status: str | None = None
    quote_id: int | None = None
    pricing_method: str | None = None
    unit_price: Decimal | None = None
    submitted_round_count: int | None = None
    stage: str | None = None
    updated_at: datetime | None = None
    quotation_policy: CliQuotationDecisionOut | None = None
    source_type: str | None = None
    source_application_id: int | None = None
    requires_signing_confirmation: bool | None = None
    signing_required_at_review: bool | None = None
    aidp_project_id: str | None = None
    aidp_subproject_id: str | None = None
    signing_confirmation_result: str | None = None
    signing_confirmed_at: datetime | None = None
    signing_file_id: int | None = None
    signing_file_name: str | None = None
    signing_file_content_type: str | None = None
    status: str | None = None
    round: int | None = None
    previous_quote_id: int | None = None
    version: int | None = None
    currency: str | None = None
    project_plan: str | None = None
    theoretical_output: str | None = None
    profit_file_id: int | None = None
    profit_url: str | None = None
    created_by_id: int | None = None
    submitted_by_id: int | None = None
    submitted_at: datetime | None = None
    created_at: datetime | None = None
    trial_result_revision_id: int | None = None
    id: int | None = None


class CliAcceptanceChange(CliSparseProjection):
    approval_group_id: int | None = None
    flow_revision: int | None = None
    recorded_by_name: str | None = None
    acceptance_id: int | None = None
    project_id: int | None = None
    project_code: str | None = None
    project_name: str | None = None
    project_status: str | None = None
    sequence: int | None = None
    title: str | None = None
    delivery_scope: str | None = None
    amount: Decimal | None = None
    material_url: str | None = None
    is_final: bool | None = None
    status: str | None = None
    version: int | None = None
    submission_number: int | None = None
    evidence_url: str | None = None
    confirmed_on: date | None = None
    recorded_by_id: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    can_edit: bool | None = None
    can_submit: bool | None = None
    can_review: bool | None = None
    can_approve: bool | None = None
    can_return: bool | None = None
    can_confirm: bool | None = None
    can_customer_return: bool | None = None
    can_void: bool | None = None
    can_view_history: bool | None = None
    workflow_version: int | None = None
    acceptance_no: str | None = None
    period_start: date | None = None
    period_end: date | None = None
    quantity_description: str | None = None
    evidence_file_id: int | None = None
    acceptance_file_id: int | None = None
    evidence_file_name: str | None = None
    acceptance_file_name: str | None = None
    acceptance_url: str | None = None
    remarks: str | None = None
    submitted_by_id: int | None = None
    submitted_at: datetime | None = None
    approved_by_id: int | None = None
    approved_at: datetime | None = None
    effective_at: datetime | None = None
    billing_error_code: str | None = None
    billing_request_status: str | None = None
    invoice_status: str | None = None
    receipt_status: str | None = None
    can_withdraw: bool | None = None
    can_retry_billing: bool | None = None


class CliAcceptanceSource(CliSparseProjection):
    project_id: int | None = None
    project_code: str | None = None
    project_name: str | None = None
    customer_id: int | None = None
    customer_name: str | None = None
    pm_id: int | None = None
    pm_name: str | None = None
    pricing_method: str | None = None
    unit_price: str | None = None
    currency: str | None = None


class CliRequirementClaimSummary(Schema):
    application_id: int
    claimant_name: str
    claimed_at: datetime
    application_status: str
    effective_actions: list[str] = Field(default_factory=list)


class CliRequirementOut(Schema):
    attachments: list[RequirementAttachment] = Field(default_factory=list)
    attachment_count: int = 0
    name: str = Field(max_length=200)
    source_text: str = Field(default="", max_length=20000)
    customer_id: int
    business_type: str = Field(max_length=100)
    pricing_method: str = Field(default="", max_length=200)
    confidentiality_level: str = Field(default="", max_length=100)
    business_tags: str = Field(default="", max_length=1000)
    domain_knowledge: str = Field(default="", max_length=2000)
    languages: str = Field(default="", max_length=500)
    tool_capabilities: str = Field(default="", max_length=2000)
    rule_document_url: str = Field(default="", max_length=2000)
    claim_deadline: date | None = None
    expires_at: datetime | None = None
    personnel_profile: str = Field(default="", max_length=4000)
    headcount: int | None = None
    personnel_level: str = Field(default="", max_length=200)
    expected_city: str = Field(default="", max_length=200)
    resource_start_date: date | None = None
    resource_end_date: date | None = None
    target_efficiency: str = Field(default="", max_length=2000)
    target_accuracy: str = Field(default="", max_length=2000)
    accepts_part_time: bool | None = None
    daily_hours: str = Field(default="", max_length=1000)
    flow_revision: int = 1
    can_relist: bool = False
    can_edit: bool = False
    can_submit: bool = False
    can_claim: bool = False
    can_unpublish: bool = False
    unpublished_at: datetime | None = None
    unpublish_reason: str = ""
    unpublish_source: str = ""
    id: int
    requirement_code: str | None
    version: int
    status: str
    claim: CliRequirementClaimSummary | None = None
    effective_actions: list[str] = Field(default_factory=list)


class CliRequirementListItem(Schema):
    can_edit: bool = False
    can_submit: bool = False
    can_claim: bool = False
    id: int
    requirement_code: str | None
    name: str
    customer_id: int | None
    customer_name: str | None = Field(None, alias="customer.customer_name")
    customer_code: str | None = Field(None, alias="customer.customer_code")
    business_type: str
    confidentiality_level: str
    expires_at: datetime | None = None
    status: str
    version: int
    effective_actions: list[str] = Field(default_factory=list)


class CliRoutingSourceOut(Schema):
    name: str
    kind: str
    id: int
    include_descendants: bool = False
    effective_actions: list[str] = Field(default_factory=list)


class CliRoutingCandidate(Schema):
    person_id: int
    user_id: int | None
    name: str
    sources: list[CliRoutingSourceOut]
    eligible: bool
    exclusion_reason: str
    can_approve: bool
    can_return: bool
    effective_actions: list[str] = Field(default_factory=list)


class CliQuotationDecisionOut(Schema):
    kind: str
    mode: str
    policy_version_id: int | None
    direct: bool
    blocked_reason: str = ""
    effective_actions: list[str] = Field(default_factory=list)


class CliInheritedProjectFields(CliSparseProjection):
    security_level: str | None = None
    risk_level: str | None = None
    main_project_name: str | None = None


class CliApplicationInheritance(CliSparseProjection):
    parent_id: int | None = None
    parent_version: int | None = None
    snapshot: CliInheritedProjectFields


class CliInitiationApplicationOut(Schema):
    attachments: list[RequirementAttachment] = Field(default_factory=list)
    attachment_round: int | None = None
    initiation_source: str = ""
    source_requirement_id: int | None = None
    source_requirement_version: int | None = None
    review_editable_fields: list[str] = Field(default_factory=list)
    group_decision: str = ""
    routing_mode: str = "LEGACY"
    quotation_policy_kind: str | None = None
    quotation_policy_mode: str | None = None
    assignment_version: int = 0
    candidates: list[CliRoutingCandidate] = Field(default_factory=list)
    can_reassign: bool = False
    flow_revision: int = 1
    can_view_quotation: bool = True
    quotation_policy: CliQuotationDecisionOut | None = None
    submission_policy: CliQuotationDecisionOut | None = None
    parent_name: str | None = None
    requires_business_fields: bool = False
    requires_quotation_confirmation: bool = False
    quotation_customer_id: int | None = None
    initiation_entry: str = "PM"
    initiator_id: int | None = None
    initiator_name: str = ""
    can_assign_pm: bool = False
    withdrawal_history: list[CliApplicationWithdrawal] = Field(default_factory=list)
    approval_event_id: str | None = None
    confirmed_quote_id: int | None = None
    entry_source: str | None
    entry_parent_id: int | None
    project_type: str
    parent_id: int | None
    parent_version: int | None
    inheritance_snapshot: CliApplicationInheritance | CliApplicationSnapshot = Field(
        union_mode="left_to_right"
    )
    quotation: CliApplicationQuotation | None
    can_approve: bool = False
    can_return: bool = False
    can_force_withdraw: bool = False
    can_edit: bool
    can_withdraw: bool
    can_review: bool
    can_submit: bool
    can_direct_initiate: bool
    can_convert_to_direct: bool
    todo_id: int | None
    initiation_method: str | None
    initiation: CliApplicationInitiation | None
    review_history: list[CliApplicationReview]
    id: int
    requirement_id: int | None
    responsible_pm_id: int
    status: str
    version: int
    snapshot: CliApplicationSnapshot
    project_id: int | None
    project_code: str | None
    project_status: str | None
    review: CliApplicationReview | None
    created_at: datetime
    updated_at: datetime
    effective_actions: list[str] = Field(default_factory=list)


class CliTrialResultRevisionOut(TrialFailureOut):
    action: str = ""
    responsibility: str = ""
    recorded_by_name: str = "姓名未维护"
    revision: int
    result: str
    failure_reason: str
    lessons_learned: str
    improvement_actions: str
    material_url: str
    is_correction: bool
    reason: str
    recorded_by_id: int
    recorded_at: datetime
    effective_actions: list[str] = Field(default_factory=list)


class CliTrialOut(TrialFailureOut):
    can_confirm_failure: bool = False
    can_withdraw_failure: bool = False
    can_resubmit_failure: bool = False
    can_record_failure_review: bool = False
    output_binding_required: bool = False
    output_binding_valid: bool = False
    can_configure_output: bool = False
    work_update_status: str = "COMPLETE"
    can_retry_work: bool = False
    flow_revision: int = 1
    responsibility: str = ""
    can_correct_result: bool = False
    can_correct_failure: bool = False
    can_record_failure: bool = False
    can_request_recommendation: bool = False
    can_request_secondment: bool = False
    can_request_recruitment: bool = False
    trial_id: int
    project_id: int
    project_status: str
    can_record_result: bool
    can_start_retrospective: bool
    can_complete_retrospective: bool
    status: str
    result: str
    started_at: datetime | None
    first_result_at: datetime | None
    retrospective_completed_at: datetime | None
    failure_reason: str
    retrospective_content: str
    lessons_learned: str
    improvement_actions: str
    material_url: str
    version: int
    revisions: list[CliTrialResultRevisionOut]
    effective_actions: list[str] = Field(default_factory=list)


class CliTrialListItem(TrialFailureOut):
    output_binding_required: bool = False
    output_binding_valid: bool = False
    can_configure_output: bool = False
    flow_revision: int = 1
    responsibility: str = ""
    can_record_failure: bool = False
    trial_id: int
    project_id: int
    project_status: str
    project_code: str
    project_name: str
    status: str
    result: str
    started_at: datetime | None
    updated_at: datetime
    version: int
    can_record_result: bool
    can_complete_retrospective: bool
    failure_reason: str
    retrospective_content: str
    material_url: str
    effective_actions: list[str] = Field(default_factory=list)


class CliProjectOverviewSummary(Schema):
    projects: int
    applications: int = Field(description="当前权限和搜索范围内的待审核立项申请数量")
    trials: int
    quotations: int
    operating: int
    accepting: int
    effective_actions: list[str] = Field(default_factory=list)


class CliStatusEntry(Schema):
    changed_by_name: str = "姓名未维护"
    history_id: int
    from_status: str
    to_status: str
    changed_by_id: int | None = None
    changed_at: datetime
    reason: str = ""
    effective_actions: list[str] = Field(default_factory=list)


class CliOperationEntry(Schema):
    actor_name: str = "姓名未维护"
    id: int
    actor_id: int | None = None
    action: str
    before: CliProjectChange
    after: CliProjectChange
    reason: str = ""
    created_at: datetime
    effective_actions: list[str] = Field(default_factory=list)


class CliHistoryApplicationOut(Schema):
    routing_mode: str = "LEGACY"
    quotation_policy_kind: str | None = None
    quotation_policy_mode: str | None = None
    assignment_version: int = 0
    candidates: list[CliRoutingCandidate] = Field(default_factory=list)
    can_reassign: bool = False
    can_view_parent_project: bool = False
    can_view_project: bool = False
    actor_name: str = "姓名未维护"
    id: int
    actor_id: int | None = None
    created_at: datetime
    source: str
    status: str
    version: int
    snapshot: CliApplicationSnapshot
    reviews: list[CliApplicationReview] = Field(default_factory=list)
    effective_actions: list[str] = Field(default_factory=list)


class CliProjectHistory(Schema):
    project_origin: str = "NATIVE"
    historical_import_metadata: CliHistoricalImportMetadata = Field(
        default_factory=CliHistoricalImportMetadata
    )
    statuses: list[CliStatusEntry]
    operations: list[CliOperationEntry]
    application: CliHistoryApplicationOut | None
    effective_actions: list[str] = Field(default_factory=list)


class CliQuotationCapabilities(Schema):
    can_confirm_signing: bool = False
    submission_policy: CliQuotationDecisionOut | None = None
    can_submit_directly: bool = False
    can_request_amendment: bool = False
    can_apply_amendment: bool = False
    can_adjust_history: bool = False
    can_create: bool
    can_edit: bool
    can_submit: bool
    can_review: bool
    can_requote: bool
    effective_actions: list[str] = Field(default_factory=list)


class CliQuotationSource(CliSparseProjection):
    project_type: str | None = None
    project_id: int | None = None
    project_code: str | None = None
    project_name: str | None = None
    customer_id: int | None = None
    customer_name: str | None = None
    requirement_id: int | None = None
    requirement_code: str | None = None
    requirement_name: str | None = None
    requirement_pricing_method: str | None = None
    initiation_id: int | None = None
    initiation_status: str | None = None
    pm_id: int | None = None
    pm_name: str | None = None
    trial_id: int | None = None
    trial_result: str | None = None
    trial_status: str | None = None
    trial_result_revision_id: int | None = None
    trial_result_revision: int | None = None


class CliQuotationEventOut(Schema):
    actor_name: str = "姓名未维护"
    id: int
    action: str
    actor_id: int
    recorded_at: datetime
    reason: str
    before: CliQuotationChange
    after: CliQuotationChange
    effective_actions: list[str] = Field(default_factory=list)


class CliQuotationHistoryOut(Schema):
    id: int
    round: int
    status: str
    version: int
    unit_price: Decimal | None
    pricing_method: str
    submitted_at: datetime | None
    submitted_by_id: int | None
    previous_quote_id: int | None
    effective_actions: list[str] = Field(default_factory=list)


class CliQuotationOut(Schema):
    is_deferred: bool = Field(default_factory=bool)
    is_deferred_completion: bool = Field(default_factory=bool)
    flow_revision: int = 1
    project_type: str
    project_id: int
    project_code: str
    project_name: str
    customer_name: str
    pm_name: str
    project_status: str
    quote_id: int
    pricing_method: str | None
    unit_price: Decimal | None
    submitted_round_count: int
    stage: str
    updated_at: datetime
    capabilities: CliQuotationCapabilities
    quotation_policy: CliQuotationDecisionOut | None = None
    source_type: str
    source_application_id: int | None
    requires_signing_confirmation: bool = False
    signing_required_at_review: bool | None = None
    aidp_project_id: str = ""
    aidp_subproject_id: str = ""
    signing_confirmation_result: str = ""
    signing_confirmed_at: datetime | None = None
    signing_file_id: int | None = None
    signing_file_name: str = ""
    signing_file_content_type: str = ""
    quoted_efficiency: Decimal | None = None
    quoted_efficiency_visible: bool = False
    status: str
    round: int
    previous_quote_id: int | None
    version: int
    currency: str
    project_plan: str
    theoretical_output: str
    profit_file_id: int | None
    profit_url: str
    created_by_id: int
    submitted_by_id: int | None
    submitted_at: datetime | None
    created_at: datetime
    source: CliQuotationSource
    events: list[CliQuotationEventOut]
    history: list[CliQuotationHistoryOut]
    effective_actions: list[str] = Field(default_factory=list)


class CliQuotationListItem(Schema):
    is_deferred: bool = Field(default_factory=bool)
    flow_revision: int = 1
    project_type: str
    project_id: int
    project_code: str
    project_name: str
    customer_name: str
    pm_name: str
    project_status: str
    quote_id: int | None
    pricing_method: str | None
    unit_price: Decimal | None
    submitted_round_count: int
    stage: str
    updated_at: datetime
    capabilities: CliQuotationCapabilities
    effective_actions: list[str] = Field(default_factory=list)


class CliAcceptanceEventOut(Schema):
    recorded_by_name: str = "姓名未维护"
    id: int
    action: str
    reason: str
    before: CliAcceptanceChange
    after: CliAcceptanceChange
    recorded_by_id: int
    recorded_at: datetime
    effective_actions: list[str] = Field(default_factory=list)


class CliAcceptanceOut(Schema):
    tax_basis: Literal["INCLUSIVE", "EXCLUSIVE"] | None = None
    tax_amount: Decimal | None = None
    approval_group_id: int | None = None
    flow_revision: int = 1
    recorded_by_name: str = "姓名未维护"
    acceptance_id: int
    project_id: int
    project_code: str
    project_name: str
    project_status: str
    sequence: int
    title: str
    delivery_scope: str
    amount: Decimal
    material_url: str
    is_final: bool
    status: str
    version: int
    submission_number: int
    evidence_url: str
    confirmed_on: date | None
    recorded_by_id: int
    created_at: datetime
    updated_at: datetime
    can_edit: bool
    can_submit: bool
    can_review: bool
    can_approve: bool
    can_return: bool
    can_confirm: bool
    can_customer_return: bool
    can_void: bool
    can_view_history: bool
    revisions: list[CliAcceptanceEventOut]
    source: CliAcceptanceSource = Field(default_factory=CliAcceptanceSource)
    workflow_version: int = 1
    acceptance_no: str | None = None
    period_start: date | None = None
    period_end: date | None = None
    quantity_description: str = ""
    evidence_file_id: int | None = None
    acceptance_file_id: int | None = None
    evidence_file_name: str = ""
    acceptance_file_name: str = ""
    acceptance_url: str = ""
    remarks: str = ""
    submitted_by_id: int | None = None
    submitted_at: datetime | None = None
    approved_by_id: int | None = None
    approved_at: datetime | None = None
    effective_at: datetime | None = None
    billing_error_code: str = ""
    billing_request_status: str | None = None
    invoice_status: str = "NOT_APPLICABLE"
    receipt_status: str = "NOT_APPLICABLE"
    can_withdraw: bool = False
    can_retry_billing: bool = False
    effective_actions: list[str] = Field(default_factory=list)


class CliSettlementInvoiceLineOut(Schema):
    field_access: dict = Field(default_factory=dict)
    project_id: int | None = None
    project_name: str | None = None
    id: int
    batch_id: int | None = None
    batch_title: str | None = None
    amount: str | None = None
    due_date: date | None = None
    receivable_id: int | None = None
    project_code: str | None = None
    acceptance_no: str | None = None
    ocr_remark: str | None = None
    pm_name: str | None = None
    previous_pm_name: str | None = None
    mentor_pm_name: str | None = None
    parent_project_name: str | None = None
    project_started_on: date | None = None
    project_ended_on: date | None = None
    is_final: bool | None = None
    period_start: date | None = None
    period_end: date | None = None
    approved_at: datetime | None = None
    quantity_description: str | None = None
    evidence_file_id: int | None = None
    acceptance_file_id: int | None = None
    acceptance_url: str | None = None
    received_amount: str | None = None
    outstanding_amount: str | None = None
    customer_full_name: str | None = None
    taxpayer_id: str | None = None
    invoice_project_name: str | None = None
    tax_classification_code: str | None = None
    effective_actions: list[str] = Field(default_factory=list)


class CliSettlementInvoiceOut(Schema):
    field_access: dict = Field(default_factory=dict)
    id: int
    project_id: int | None = None
    project_name: str | None = None
    currency: str | None = None
    amount: str | None = None
    status: str | None = None
    version: int
    evidence_url: str | None = None
    reason: str | None = None
    reversal_evidence_url: str | None = None
    can_reverse: bool
    group_id: int | None = None
    invoice_no: str | None = None
    issued_on: date | None = None
    invoice_file_id: int | None = None
    invoice_file_name: str | None = None
    invoice_type: str | None = None
    invoice_serial_number: str | None = None
    quantity: str | None = None
    unit_price: str | None = None
    unit_price_source: str | None = None
    is_tax_inclusive: bool | None = None
    tax_rate: str | None = None
    net_amount: str | None = None
    tax_amount: str | None = None
    confirmed_at: datetime | None = None
    confirmed_by_name: str | None = None
    can_view_receipts: bool = False
    received_amount: str | None = None
    outstanding_amount: str | None = None
    receipt_status: str | None = None
    allocations: list[CliSettlementInvoiceLineOut]
    can_record_receipt: bool = False
    effective_actions: list[str] = Field(default_factory=list)


class CliSettlementReceiptLineOut(Schema):
    field_access: dict = Field(default_factory=dict)
    id: int
    receivable_id: int | None = None
    batch_title: str | None = None
    invoice_no: str | None = None
    amount: str | None = None
    status: str | None = None
    version: int
    can_reverse: bool
    reason: str | None = None
    evidence_url: str | None = None
    effective_actions: list[str] = Field(default_factory=list)


class CliSettlementReceiptOut(Schema):
    field_access: dict = Field(default_factory=dict)
    id: int
    project_id: int | None = None
    project_name: str | None = None
    currency: str | None = None
    amount: str | None = None
    status: str | None = None
    version: int
    evidence_url: str | None = None
    reason: str | None = None
    reversal_evidence_url: str | None = None
    can_reverse: bool
    cash_entry_id: int | None = None
    cash_amount: str | None = None
    source_kind: str | None = None
    reference: str | None = None
    received_on: date | None = None
    unallocated_amount: str | None = None
    can_allocate: bool
    allocations: list[CliSettlementReceiptLineOut]
    effective_actions: list[str] = Field(default_factory=list)


class CliSettlementReceivableOut(Schema):
    field_access: dict = Field(default_factory=dict)
    id: int
    project_id: int | None = None
    project_name: str | None = None
    batch_id: int | None = None
    batch_title: str | None = None
    invoice_id: int | None = None
    invoice_no: str | None = None
    currency: str | None = None
    amount: str | None = None
    due_date: date | None = None
    received_amount: str | None = None
    outstanding_amount: str | None = None
    overdue_amount: str | None = None
    is_overdue: bool | None = None
    effective_actions: list[str] = Field(default_factory=list)


class CliBatchSettlementOut(Schema):
    approval_group_id: int | None = None
    flow_revision: int = 1
    recorded_by_name: str = "姓名未维护"
    acceptance_id: int
    project_id: int
    project_code: str
    project_name: str
    project_status: str
    sequence: int
    title: str
    delivery_scope: str
    amount: Decimal
    material_url: str
    is_final: bool
    status: str
    version: int
    submission_number: int
    evidence_url: str
    confirmed_on: date | None
    recorded_by_id: int
    created_at: datetime
    updated_at: datetime
    can_edit: bool
    can_submit: bool
    can_review: bool
    can_approve: bool
    can_return: bool
    can_confirm: bool
    can_customer_return: bool
    can_void: bool
    can_view_history: bool
    revisions: list[CliAcceptanceEventOut]
    source: CliAcceptanceSource = Field(default_factory=CliAcceptanceSource)
    workflow_version: int = 1
    acceptance_no: str | None = None
    period_start: date | None = None
    period_end: date | None = None
    quantity_description: str = ""
    evidence_file_id: int | None = None
    acceptance_file_id: int | None = None
    evidence_file_name: str = ""
    acceptance_file_name: str = ""
    acceptance_url: str = ""
    remarks: str = ""
    submitted_by_id: int | None = None
    submitted_at: datetime | None = None
    approved_by_id: int | None = None
    approved_at: datetime | None = None
    effective_at: datetime | None = None
    billing_error_code: str = ""
    billing_request_status: str | None = None
    invoice_status: str
    receipt_status: str
    can_withdraw: bool = False
    can_retry_billing: bool = False
    invoiced_amount: Decimal | None = None
    received_amount: Decimal | None = None
    outstanding_amount: Decimal | None = None
    overdue_amount: Decimal | None = None
    effective_actions: list[str] = Field(default_factory=list)


class CliProjectSettlementSummary(Schema):
    quotation_adjustment_pending: bool = False
    project_id: int
    project_status: str
    project_version: int
    execution_plan: str = ""
    currency: str = "CNY"
    acceptance_summary: str
    invoice_status: str
    receipt_status: str
    accepted_amount: Decimal | None = None
    invoiced_amount: Decimal | None = None
    received_amount: Decimal | None = None
    outstanding_amount: Decimal | None = None
    overdue_amount: Decimal | None = None
    unallocated_amount: Decimal | None = None
    can_view_finance: bool
    can_create_acceptance: bool
    batches: list[CliBatchSettlementOut]
    acceptance_source: CliAcceptanceSource = Field(default_factory=CliAcceptanceSource)
    lifecycle_actions: list[str]
    effective_actions: list[str] = Field(default_factory=list)


class CliInvoiceWorkMemberOut(Schema):
    company_id: int | None = None
    company_current_status: str | None = None
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    billing_request_id: int
    batch_id: int | None = None
    project_id: int | None = None
    project_code: str | None = None
    project_name: str | None = None
    acceptance_no: str | None = None
    amount: str | None = None
    current_target_amount: str | None = None
    customer_name: str | None = None
    customer_full_name: str | None = None
    taxpayer_id: str | None = None
    invoice_project_name: str | None = None
    tax_classification_code: str | None = None
    payment_terms_days: int | None = None
    invoice_serial_number: str | None = None
    invoice_type: str | None = None
    is_tax_inclusive: bool | None = None
    ocr_remark: str | None = None
    quantity: str | None = None
    unit_price: str | None = None
    tax_rate: str | None = None
    pm_name: str | None = None
    status: str | None = None
    effective_actions: list[str] = Field(default_factory=list)


class CliBillingRequestOut(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    invoice_facts: CliInvoiceWorkMemberOut | None = None
    current_target_amount: Decimal | None = None
    id: int
    batch_id: int | None = None
    project_id: int | None = None
    customer_id: int | None = None
    customer_name: str | None = None
    customer_full_name: str | None = None
    taxpayer_id: str | None = None
    invoice_project_name: str | None = None
    tax_classification_code: str | None = None
    payment_terms_days: int | None = None
    pm_name: str | None = None
    project_code: str | None = None
    project_name: str | None = None
    acceptance_no: str | None = None
    amount: Decimal | None = None
    is_final: bool | None = None
    period_start: date | None = None
    period_end: date | None = None
    approved_at: datetime | None = None
    evidence_file_id: int | None = None
    status: str | None = None
    invoice_status: str | None = None
    receipt_status: str | None = None
    can_complete_zero: bool
    created_at: datetime
    completed_at: datetime | None = None
    effective_actions: list[str] = Field(default_factory=list)


class CliApplicationSummary(Schema):
    visible: int
    pending: int
    my_drafts: int
    my_returned: int
    effective_actions: list[str] = Field(default_factory=list)


class CliTrialSummary(Schema):
    in_progress: int
    retrospective: int
    succeeded: int
    failed: int
    effective_actions: list[str] = Field(default_factory=list)


CliApplicationOut = CliInitiationApplicationOut

CliQuotationChange.model_rebuild()

CliRequirementSnapshot.model_rebuild()
CliAcceptanceChange.model_rebuild()
CliApplicationSnapshot.model_rebuild()
