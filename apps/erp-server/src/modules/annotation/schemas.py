import re
from calendar import monthrange
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from django.utils import timezone
from ninja import Schema
from pydantic import AfterValidator, Field, field_validator, model_validator

from erp_server.business import NonEmpty, PositiveId, StrictSchema
from modules.approval.types import QuotationDecisionOut, RoutingAssignmentOut
from modules.iam.types import FinanceFieldAccessMap

from .customer_contacts_schemas import CustomerContactOption
from .pricing import PricingMethod
from .project_status import ProjectStatus
from .quotation_schemas import QuotedEfficiency

Offset = Annotated[int, Field(ge=0)]
Limit = Annotated[int, Field(ge=1, le=100)]


def unique_role_ids(values):
    if len(values) != len(set(values)):
        raise ValueError("角色人员不可重复")
    return values


RoleIds = Annotated[
    list[Annotated[int, Field(strict=True, gt=0, lt=2**63)]], AfterValidator(unique_role_ids)
]


class Capabilities(Schema):
    unified_initiation_enabled: bool | None = None
    can_view_member_trials: bool | None = None
    can_initiate_member_acceptance: bool | None = None
    finance_access: bool = False
    can_view_bank_accounts: bool = False
    finance_fields: dict[str, FinanceFieldAccessMap] = Field(default_factory=dict)
    can_manage_project_signing: bool = False
    manage_position_costs: bool = False
    position_costs: dict[str, bool] = Field(default_factory=dict)
    contracts: dict[str, bool] = Field(default_factory=dict)
    can_view_own_project_notifications: bool = False
    flow_revision: int = 1
    can_view_settlement: bool = False
    can_manage_settlement: bool = False
    can_record_receipt: bool = False
    operations: dict[str, bool] = Field(default_factory=dict)
    permissions_mode: Literal["LEGACY", "GRANULAR"] = "LEGACY"
    can_direct_create_project: bool = False
    can_pmo_ordinary_initiate: bool = False
    can_view_projects: bool
    can_edit_projects: bool
    manage_all_projects: bool
    manage_customers: bool
    manage_people: bool
    manage_organization: bool = False
    manage_assignments: bool = False
    manage_directory_sync: bool = False
    view_permission_management: bool = False
    manage_permission_management: bool = False
    manage_person_links: bool
    person_id: int | None


class CustomerFinancialFields(StrictSchema):
    customer_full_name: str = Field(default_factory=str, max_length=200)
    taxpayer_id: str = Field(default_factory=str, max_length=64)
    invoice_project_name: str = Field(default_factory=str, max_length=200)
    tax_classification_code: str = Field(default_factory=str, max_length=64)
    payment_terms_days: int | None = Field(default=None, strict=True, ge=0, le=2147483647)


class CustomerInput(CustomerFinancialFields):
    customer_name: NonEmpty | None = Field(default=None, max_length=200)
    status: Literal["ACTIVE", "INACTIVE"] | None = None
    requires_quotation_signing: bool | None = None
    # Optimistic lock: a stale value means someone else saved first.
    version: int = Field(strict=True, ge=1)


class CustomerCreate(CustomerFinancialFields):
    project_prefix: str = Field(min_length=1, max_length=16)

    @field_validator("project_prefix", mode="before")
    @classmethod
    def normalize_project_prefix(cls, value):
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9]{1,16}", value.strip()):
            raise ValueError("项目编号前缀须为1至16位英文字母或数字")
        return value.strip().upper()

    customer_name: NonEmpty = Field(max_length=200)
    idempotency_key: NonEmpty | None = Field(default=None, max_length=128)
    status: Literal["ACTIVE", "INACTIVE"] = Field(default_factory=lambda: "ACTIVE")
    requires_quotation_signing: bool = Field(default_factory=bool)


class CustomerOut(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    sync_status: str = "COMPLETE"
    sync_error: str = ""
    customer_id: int
    customer_code: str | None = None
    customer_name: str | None = None
    customer_full_name: str | None = None
    taxpayer_id: str | None = None
    invoice_project_name: str | None = None
    tax_classification_code: str | None = None
    payment_terms_days: int | None = None
    project_prefix: str | None = None
    status: str | None = None
    requires_quotation_signing: bool | None = None
    version: int = 1
    created_at: datetime


class CustomerSummaryOut(Schema):
    """The only customer fields a PM or PMO may read."""

    customer_id: int
    customer_code: str
    customer_name: str
    customer_full_name: str


class CustomerSummaryPage(Schema):
    count: int
    items: list[CustomerSummaryOut]


class CustomerDeleteInput(StrictSchema):
    version: int = Field(strict=True, ge=1)


class CustomerDeleteOut(Schema):
    customer_id: int
    deleted: bool


class CustomerPage(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    count: int
    items: list[CustomerOut]


class RequirementFields(StrictSchema):
    name: NonEmpty = Field(max_length=200)
    source_text: str = Field(default="", max_length=20000)
    customer_id: PositiveId
    business_type: NonEmpty = Field(max_length=100)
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
    headcount: Annotated[int, Field(ge=1, le=2147483647)] | None = None
    personnel_level: str = Field(default="", max_length=200)
    expected_city: str = Field(default="", max_length=200)
    resource_start_date: date | None = None
    resource_end_date: date | None = None
    target_efficiency: str = Field(default="", max_length=2000)
    target_accuracy: str = Field(default="", max_length=2000)
    accepts_part_time: bool | None = None
    daily_hours: str = Field(default="", max_length=1000)


class RequirementInput(RequirementFields):
    confidentiality_level: str = Field(default="", pattern=r"^(L[1-4])?$")
    # 需求计价方式可留空；读取历史记录仍使用 RequirementFields 的 str。
    pricing_method: PricingMethod | Literal[""] = ""
    requirement_code: str | None = Field(
        default=None, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9-]*$"
    )

    @field_validator("expires_at")
    @classmethod
    def deadline_requires_timezone(cls, value):
        if value is not None and value.utcoffset() is None:
            raise ValueError("需求截止时间必须包含时区")
        return value

    @field_validator("requirement_code", mode="before")
    @classmethod
    def empty_code_uses_generated_value(cls, value):
        return None if isinstance(value, str) and not value.strip() else value


class RequirementCreateInput(RequirementInput):
    attachment_file_ids: list[PositiveId] = Field(default_factory=list, max_length=10)
    ocr_source_file_ids: list[PositiveId] = Field(default_factory=list, max_length=10)
    ocr_receipt: str = Field(default="", max_length=4096)
    idempotency_key: str | None = Field(
        default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9-]+$"
    )


class RequirementUpdate(RequirementInput):
    append_attachment_file_ids: list[PositiveId] = Field(default_factory=list, max_length=10)
    version: PositiveId
    source_text: str | None = Field(default=None, max_length=20000)


class RequirementClaimSummary(Schema):
    application_id: int
    claimant_name: str
    claimed_at: datetime
    application_status: str


class StagedRequirementFile(Schema):
    file_id: int
    name: str
    status: str
    expires_at: datetime


class RequirementAttachment(Schema):
    file_id: int
    name: str
    content_type: str
    size: int
    attachment_role: str
    source_channel: str
    is_ocr_source: bool
    sort_order: int
    uploaded_by: int
    created_at: datetime


class RequirementOut(RequirementFields):
    attachments: list[RequirementAttachment] = Field(default_factory=list)
    attachment_count: int = Field(default_factory=int)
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
    customer_name: str | None = Field(None, alias="customer.customer_name")
    customer_code: str | None = Field(None, alias="customer.customer_code")
    version: int
    status: str
    claim: RequirementClaimSummary | None = None


class RequirementListItem(Schema):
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


class RequirementPage(Schema):
    count: int
    items: list[RequirementListItem]


class RequirementSubmit(StrictSchema):
    version: PositiveId


class RequirementUnpublish(StrictSchema):
    version: PositiveId
    reason: str = Field(default="", max_length=1000)


class RequirementClaim(StrictSchema):
    version: PositiveId
    idempotency_key: NonEmpty = Field(max_length=128)


class PmoApplicationCreate(RequirementClaim):
    requirement_id: PositiveId
    pm_id: PositiveId


class PmoRequirementOption(Schema):
    id: int
    label: str
    version: int


class PmoRequirementPage(Schema):
    count: int
    items: list[PmoRequirementOption]


class InitiationApplicationOut(RoutingAssignmentOut):
    has_application_files: bool = False
    pending_attachment_file_ids: list[int] = Field(default_factory=list)
    initiation_source: str | None = None
    source_requirement_id: int | None = None
    source_requirement_version: int | None = None
    requirement_input: dict | None = None
    requirement_supplement: str | None = None
    submission_history: list[dict] = Field(default_factory=list)
    review_editable_fields: list[str] = Field(default_factory=list)
    group_decision: str | None = None
    flow_revision: int = 1
    can_view_quotation: bool = True
    quotation_policy: QuotationDecisionOut | None = None
    submission_policy: QuotationDecisionOut | None = None
    parent_name: str | None = None
    requires_business_fields: bool = False
    requires_quotation_confirmation: bool = False
    quotation_customer_id: int | None = None
    initiation_entry: Literal["PM", "PMO"] = "PM"
    initiator_id: int | None = None
    initiator_name: str = ""
    can_assign_pm: bool = False
    withdrawal_history: list[dict] = Field(default_factory=list)
    approval_event_id: str | None = None
    confirmed_quote_id: int | None = None
    entry_source: Literal["CREATE", "PROJECT_DETAIL"] | None
    entry_parent_id: int | None
    project_type: Literal["ORDINARY", "SUBPROJECT"]
    parent_id: int | None
    parent_version: int | None
    inheritance_snapshot: dict
    quotation: dict | None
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
    initiation: dict | None
    review_history: list[dict]
    id: int
    requirement_id: int | None
    requirement_code: str | None = None
    responsible_pm_id: int
    status: str
    version: int
    snapshot: dict
    project_id: int | None
    project_code: str | None
    project_status: str | None
    review: dict | None
    created_at: datetime
    updated_at: datetime


class InitiationApplicationPage(Schema):
    count: int
    items: list[InitiationApplicationOut]


class ApplicationCandidate(Schema):
    project_type: Literal["ORDINARY", "SUBPROJECT"]
    parent_id: int | None
    row_key: str
    kind: Literal["REQUIREMENT", "APPLICATION"]
    requirement_id: int | None
    requirement_code: str | None
    application_id: int | None
    project_code: str | None
    project_name: str
    customer_name: str
    pm_name: str
    task_type: str
    status: Literal["AVAILABLE", "EDITING", "RETURNED", "WITHDRAWN"]
    updated_at: datetime


class ApplicationCandidatePage(Schema):
    count: int
    can_claim: bool
    items: list[ApplicationCandidate]


def validate_application_start_date(value):
    if value is None:
        return value
    today = timezone.localdate()

    def boundary(year):
        return date(year, today.month, min(today.day, monthrange(year, today.month)[1]))

    if not boundary(today.year - 2) <= value <= boundary(today.year + 2):
        raise ValueError("起始日期只能选择今天前后两年以内的日期")
    return value


ApplicationStartDate = Annotated[date, AfterValidator(validate_application_start_date)]


class ApplicationUpdate(StrictSchema):
    company_id: PositiveId | None = None
    customer_type: Literal["DIRECT", "RESELL"] | None = None
    customer_poc_ids: list[PositiveId] = Field(default_factory=list)
    customer_pm_ids: list[PositiveId] = Field(default_factory=list)
    resource_bp_ids: list[PositiveId] = Field(default_factory=list)
    version: PositiveId
    pm_id: PositiveId | None = None
    project_name: str | None = Field(default=None, max_length=200)
    customer_id: PositiveId | None = None
    task_type: str | None = Field(default=None, max_length=100)
    start_date: ApplicationStartDate | None = None
    terminal: str | None = Field(default=None, max_length=200)
    security_level: str | None = Field(default=None, pattern=r"^(L[1-4])?$")
    pa_ids: RoleIds = Field(default_factory=list)
    qa_lead_ids: RoleIds = Field(default_factory=list)
    deputy_pm_id: PositiveId | None = None
    mentor_pm_id: PositiveId | None = None
    project_tag: str | None = Field(default=None, max_length=200)


class ApplicationAction(StrictSchema):
    version: PositiveId


class ApplicationWithdraw(StrictSchema):
    version: PositiveId
    reason: NonEmpty = Field(max_length=1000)


class ApplicationReview(StrictSchema):
    idempotency_key: UUID | None = None
    version: PositiveId
    decision: Literal["APPROVE", "RETURN"]
    reason: str = Field(default="", max_length=1000)
    business_changes: dict | None = None
    edit_reason: str = Field(default="", max_length=2000)


class TrialFailureFields(StrictSchema):
    failure_reason_code: str = Field(default="", max_length=48)
    responsibility_code: str = Field(default="", max_length=32)
    failure_description: str = Field(default="", max_length=1000)
    evidence_text: str = Field(default="", max_length=4000)
    evidence_url: str = Field(default="", max_length=2000)


class TrialResultInput(TrialFailureFields):
    version: PositiveId
    result: Literal["SUCCESS", "FAILURE"]
    failure_reason: str = Field(default="", max_length=1000)
    responsibility: str | None = Field(default=None, max_length=200)
    idempotency_key: str | None = Field(default=None, max_length=128)
    retrospective_content: str = Field(default="", max_length=9000)
    lessons_learned: str = Field(default="", max_length=4000)
    improvement_actions: str = Field(default="", max_length=4000)
    material_url: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def require_failure_review(self):
        if self.result == "FAILURE":
            self.failure_reason = self.failure_reason.strip()
            self.retrospective_content = self.retrospective_content.strip()
            if not self.failure_reason and not self.failure_reason_code:
                raise ValueError("试标失败必须填写失败原因")
        return self


class TrialRetrospectiveComplete(StrictSchema):
    version: PositiveId
    failure_reason: str | None = Field(default=None, max_length=1000)
    responsibility: str | None = Field(default=None, max_length=200)
    retrospective_content: str | None = Field(default=None, max_length=9000)
    material_url: str | None = Field(default=None, max_length=2000)
    idempotency_key: str | None = Field(default=None, max_length=128)


class TrialRetrospectiveStart(StrictSchema):
    version: PositiveId


class TrialCorrection(TrialResultInput):
    reason: NonEmpty = Field(max_length=1000)


class TrialFailureOut(Schema):
    failure_flow: str = ""
    failure_category: str = ""
    failure_reason_code: str = ""
    responsibility_code: str = ""
    failure_description: str = ""
    evidence_text: str = ""
    evidence_url: str = ""
    confirmation_round: int = 0
    failure_revision: int | None = None


class TrialResultRevisionOut(TrialFailureOut):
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


class MemberProgressItem(Schema):
    id: int
    label: str
    status: str
    updated_at: datetime


class MemberOutputProgressItem(MemberProgressItem):
    output_quantity: Decimal | None
    effective_quantity: Decimal | None


class MemberProgressPage(Schema):
    count: int
    items: list[MemberOutputProgressItem | MemberProgressItem]


class TrialOut(TrialFailureOut):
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
    project_code: str = ""
    project_name: str = ""
    project_status: str
    # 项目当前的报价时点，只读；空值表示历史项目未配置。
    quotation_timing: str = ""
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
    revisions: list[TrialResultRevisionOut]


class TrialListItem(TrialFailureOut):
    can_record_failure_review: bool = False
    output_binding_required: bool = False
    output_binding_valid: bool = False
    can_configure_output: bool = False
    flow_revision: int = 1
    responsibility: str = ""
    can_record_failure: bool = False
    trial_id: int
    project_id: int
    project_status: str
    quotation_timing: str = ""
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


class TrialPage(Schema):
    count: int
    items: list[TrialListItem]


class ProjectCreate(StrictSchema):
    idempotency_key: NonEmpty = Field(max_length=128)
    project_name: NonEmpty = Field(max_length=200)
    requirement_id: PositiveId
    purpose: NonEmpty = Field(max_length=1000)
    pm_id: PositiveId
    parent_id: PositiveId | None = None
    remarks: str = Field(default="", max_length=4000)
    management_document_url: str = Field(default="", max_length=2000)
    key_progress: str = Field(default="", max_length=4000)
    started_on: date | None = None
    ended_on: date | None = None


class ProjectUpdate(StrictSchema):
    version: PositiveId
    project_name: NonEmpty | None = Field(default=None, max_length=200)
    terminal: str | None = Field(default=None, max_length=200)
    project_tag: str | None = Field(default=None, max_length=1000)
    risk_level: Literal["LOW", "MEDIUM", "HIGH", ""] | None = None
    pa_ids: RoleIds = Field(default_factory=list)
    qa_lead_ids: RoleIds = Field(default_factory=list)
    deputy_pm_id: PositiveId | None = None
    mentor_pm_id: PositiveId | None = None
    remarks: str | None = Field(default=None, max_length=4000)
    management_document_url: str | None = Field(default=None, max_length=2000)
    key_progress: str | None = Field(default=None, max_length=4000)
    business_type: NonEmpty | None = Field(default=None, max_length=100)
    confidentiality_level: str | None = Field(default=None, pattern=r"^(L[1-4])?$")
    started_on: date | None = None
    ended_on: date | None = None
    # 计件项目的当前报价人效；显式 null 表示清空。
    quoted_efficiency: QuotedEfficiency | None = None

    @model_validator(mode="after")
    def disallow_explicit_null_strings(self):
        for field in self.model_fields_set - {
            "started_on",
            "ended_on",
            "deputy_pm_id",
            "mentor_pm_id",
            "risk_level",
            "quoted_efficiency",
        }:
            if getattr(self, field) is None:
                raise ValueError("非日期字段不可为空")
        return self


class ReassignInput(StrictSchema):
    version: PositiveId
    pm_id: PositiveId
    reason: NonEmpty = Field(max_length=1000)


class ParentSummary(Schema):
    project_id: int | None = None
    project_code: str
    project_name: str


class ProjectStageHistory(Schema):
    history_id: int
    from_status: str
    to_status: str


class ProjectQuotationSummary(Schema):
    is_supplementary: bool = Field(default_factory=bool)
    submitted_by_name: str | None = None
    quote_id: int | None
    quote_round: int | None
    latest_quote_status: str | None
    has_newer_quote: bool
    pricing_method: str | None
    unit_price: Decimal | None


class ProjectSigningSummary(Schema):
    required: bool = False
    version: int = 1
    can_manage: bool = False
    can_view_quotation: bool = False
    state: Literal["CONFIRMED", "PENDING", "HISTORICAL", "NOT_REQUIRED"]
    quote_id: int | None
    quote_round: int | None
    latest_quote_status: str | None
    has_newer_quote: bool
    aidp_project_id: str
    aidp_subproject_id: str
    signing_confirmation_result: str
    signing_confirmed_at: datetime | None
    signing_file_id: int | None
    signing_file_name: str
    signing_file_content_type: str


class ProjectRolePerson(Schema):
    id: int
    name: str
    employee_no: str
    status: str | None = None
    employment_status: str | None = None


class ProjectManualClose(StrictSchema):
    version: PositiveId
    reason: str = Field(max_length=1000)
    idempotency_key: NonEmpty = Field(max_length=128)


class ProjectManualClosureOut(Schema):
    from_status: str
    reason: str
    closed_at: datetime
    closed_by_id: int


class ProjectManualCloseResult(Schema):
    project_status: str
    project_version: int
    closure: ProjectManualClosureOut
    terminated: dict[str, int]


class ProjectOut(Schema):
    can_supplement_quote: bool = False
    requires_trial: bool | None = None
    quotation_timing: str = Field(default_factory=str)
    pending_deferred_price: bool = Field(default_factory=bool)
    editable_fields: list[str] = Field(default_factory=list)
    member_only_read: bool | None = None
    member_actions: list[str] = Field(default_factory=list)
    can_manage_member_permissions: bool = False
    can_view_full_output: bool | None = None
    company_id: int | None = None
    company_snapshot: dict | None = None
    customer_type: Literal["DIRECT", "RESELL"] | None = None
    customer_poc_ids: list[PositiveId] = Field(default_factory=list)
    customer_pm_ids: list[PositiveId] = Field(default_factory=list)
    resource_bp_ids: list[PositiveId] = Field(default_factory=list)
    customer_poc: list[CustomerContactOption] = Field(default_factory=list)
    customer_pm: list[CustomerContactOption] = Field(default_factory=list)
    resource_bp: list[CustomerContactOption] = Field(default_factory=list)
    flow_revision: int = 1
    first_started_at: datetime | None = None
    project_origin: Literal["NATIVE", "HISTORICAL_IMPORT"] = "NATIVE"
    historical_import_metadata: dict = Field(default_factory=dict)
    project_group_state: str | None = None
    project_group_chat_id: str = ""
    project_type: Literal["ORDINARY", "SUBPROJECT"]
    non_applicable_stages: list[str]
    signing_summary: ProjectSigningSummary | None = None
    quotation_summary: ProjectQuotationSummary | None = None
    # 报价人效：能打开项目详情即可读，不受财务权限限制；仅当前生效报价为计件时显示。
    quoted_efficiency: Decimal | None = None
    quoted_efficiency_visible: bool = False
    execution_plan: str = ""
    terminal: str = ""
    project_tag: str = ""
    pa_ids: list[int] = Field(default_factory=list)
    qa_lead_ids: list[int] = Field(default_factory=list)
    pa_people: list[ProjectRolePerson] = Field(default_factory=list)
    qa_lead_people: list[ProjectRolePerson] = Field(default_factory=list)
    deputy_pm_id: int | None = None
    mentor_pm_id: int | None = None
    pa_name: str = ""
    qa_lead_name: str = ""
    deputy_pm_name: str = ""
    mentor_pm_name: str = ""
    stage_history: list[ProjectStageHistory] = Field(default_factory=list)
    commercial_workflow_version: int
    can_view_finance: bool = False
    lifecycle_actions: list[str]
    can_manual_close: bool = False
    manual_closure: ProjectManualClosureOut | None = None
    can_view_acceptance: bool
    can_create_acceptance: bool = False
    can_request_execution_recruitment: bool = False
    can_retry_execution_recruitment: bool = False
    can_view_settlement_summary: bool
    can_view_settlement_invoice: bool
    can_view_settlement_receipt: bool
    can_view_settlement_receivable: bool
    acceptance_summary: str = "尚无验收批次"
    invoice_status: str = "HIDDEN"
    receipt_status: str = "HIDDEN"
    overdue_amount: str | None = None
    can_view_history: bool = False
    can_view_trial: bool = False
    trial_status: str | None = None
    can_edit_basics: bool = False
    can_update_progress: bool = False
    project_id: int
    project_code: str
    project_name: str
    requirement_id: int | None
    requirement_name: str
    requirement_code: str | None = None
    purpose: str
    customer_id: int
    customer_name: str
    pm_id: int
    pm_name: str
    parent: ParentSummary | None
    remarks: str
    management_document_url: str
    key_progress: str
    business_type: str
    confidentiality_level: str
    risk_level: str | None
    started_on: date | None
    ended_on: date | None
    status: ProjectStatus
    version: int
    created_at: datetime
    updated_at: datetime
    can_edit: bool
    can_reassign: bool
    can_void: bool


class ProjectChildOut(Schema):
    project_id: int
    project_code: str
    project_name: str
    pm_name: str
    status: ProjectStatus
    started_on: date | None


class ProjectChildPage(Schema):
    count: int
    items: list[ProjectChildOut]


class ProjectPage(Schema):
    count: int
    items: list[ProjectOut]


class ProjectOverviewSummary(Schema):
    projects: int
    applications: int = Field(description="当前权限和搜索范围内的待审核立项申请数量")
    trials: int
    quotations: int
    operating: int
    accepting: int


class ProjectOverviewEntry(Schema):
    project_type: Literal["ORDINARY", "SUBPROJECT"]
    row_key: str
    kind: Literal["PROJECT", "APPLICATION"]
    project_id: int | None
    application_id: int | None
    project_code: str | None
    project_name: str
    customer_name: str
    pm_name: str
    status: ProjectStatus | Literal["SUBMITTED"]


class ProjectOverviewPage(Schema):
    count: int
    items: list[ProjectOverviewEntry]


class ProjectFilterChoice(Schema):
    value: str
    label: str


class ProjectFilterOptions(Schema):
    count: int
    items: list[ProjectFilterChoice]


class Option(Schema):
    id: int
    label: str


class Options(Schema):
    count: int
    items: list[Option]


class StatusEntry(Schema):
    changed_by_name: str = "姓名未维护"
    history_id: int
    # 仅不可变历史允许读取已下线的项目状态。
    from_status: ProjectStatus | Literal["", "TRIAL_FAILURE_REVIEW"]
    to_status: ProjectStatus | Literal["TRIAL_FAILURE_REVIEW"]
    changed_by_id: int | None
    changed_at: datetime
    reason: str


class OperationEntry(Schema):
    actor_name: str = "姓名未维护"
    id: int
    actor_id: int | None
    action: str
    before: dict
    after: dict
    reason: str
    created_at: datetime


class ApplicationProjectSnapshot(Schema):
    project_name: str
    requirement_id: int
    purpose: str
    pm_id: int
    parent_id: int | None
    remarks: str
    management_document_url: str
    key_progress: str
    started_on: date | None
    ended_on: date | None
    requirement: RequirementOut


class ApplicationOut(RoutingAssignmentOut):
    can_view_parent_project: bool = False
    can_view_project: bool = False
    actor_name: str = "姓名未维护"
    id: int
    actor_id: int
    created_at: datetime
    source: Literal["ERP_WEB"]
    status: str
    version: int
    snapshot: dict
    reviews: list[dict]


class ProjectHistory(Schema):
    project_origin: Literal["NATIVE", "HISTORICAL_IMPORT"] = "NATIVE"
    historical_import_metadata: dict = Field(default_factory=dict)
    statuses: list[StatusEntry]
    operations: list[OperationEntry]
    application: ApplicationOut | None
