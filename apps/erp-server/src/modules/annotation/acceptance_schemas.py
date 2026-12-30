from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from ninja import Schema
from pydantic import BeforeValidator, Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema
from modules.iam.types import FinanceFieldAccessMap

from .cash_schemas import MAX_BUSINESS_MONEY, cash_money
from .models.acceptance import AcceptanceStatus
from .startup_schemas import InvoiceWorkMemberOut

Amount = Annotated[
    Decimal,
    BeforeValidator(cash_money),
    Field(ge=0, le=MAX_BUSINESS_MONEY, max_digits=14, decimal_places=2, allow_inf_nan=False),
]
V2Amount = Annotated[
    Decimal,
    BeforeValidator(cash_money),
    Field(ge=0, le=MAX_BUSINESS_MONEY, max_digits=14, decimal_places=2, allow_inf_nan=False),
]


class AcceptanceTaxInput(StrictSchema):
    tax_basis: Literal["INCLUSIVE", "EXCLUSIVE"] | None = None
    tax_amount: Amount | None = None


class AcceptanceCreate(AcceptanceTaxInput):
    title: NonEmpty | None = Field(default=None, max_length=200)
    delivery_scope: NonEmpty | None = None
    amount: V2Amount
    material_url: str | None = Field(default=None, max_length=2000)
    is_final: bool = False
    project_id: PositiveId
    workflow_version: int | None = None
    idempotency_key: NonEmpty | None = Field(default=None, max_length=64)
    period_start: date | None = None
    period_end: date | None = None
    quantity_description: str = ""
    evidence_file_id: PositiveId | None = None
    acceptance_file_id: PositiveId | None = None
    acceptance_url: str = Field(default="", max_length=2000)
    remarks: str = ""


class AcceptanceUpdate(AcceptanceTaxInput):
    title: NonEmpty | None = Field(default=None, max_length=200)
    delivery_scope: NonEmpty | None = None
    amount: V2Amount
    material_url: str | None = Field(default=None, max_length=2000)
    is_final: bool = False
    version: PositiveId
    period_start: date | None = None
    period_end: date | None = None
    quantity_description: str = ""
    evidence_file_id: PositiveId | None = None
    acceptance_file_id: PositiveId | None = None
    acceptance_url: str = Field(default="", max_length=2000)
    remarks: str = ""


class AcceptanceV2Input(AcceptanceTaxInput):
    title: NonEmpty | None = Field(default=None, max_length=200)
    delivery_scope: NonEmpty | None = None
    amount: V2Amount
    material_url: str | None = Field(default=None, max_length=2000)
    is_final: bool = False
    period_start: date | None = None
    period_end: date | None = None
    quantity_description: str = ""
    evidence_file_id: PositiveId | None = None
    acceptance_file_id: PositiveId | None = None
    acceptance_url: str = Field(default="", max_length=2000)
    remarks: str = ""


class AcceptanceV2Create(AcceptanceV2Input):
    project_id: PositiveId
    idempotency_key: NonEmpty = Field(max_length=64)


class AcceptanceV2Update(AcceptanceV2Input):
    project_id: PositiveId | None = None
    version: PositiveId


class AcceptanceAction(StrictSchema):
    version: PositiveId


class AcceptanceTaxCorrection(AcceptanceTaxInput):
    version: PositiveId
    tax_basis: Literal["INCLUSIVE", "EXCLUSIVE"]
    reason: NonEmpty = Field(max_length=1000)
    idempotency_key: NonEmpty = Field(max_length=64)


class AcceptanceReview(AcceptanceAction, AcceptanceTaxInput):
    approve: bool
    reason: str = Field(default="", max_length=1000)
    period_start: date | None = None
    period_end: date | None = None
    # 列表行内通过时带上当时看到的审核待办，须与该批次当前开放的待办一致。
    task_id: PositiveId | None = None


class AcceptanceBatchCandidate(AcceptanceAction):
    acceptance_id: PositiveId
    task_id: PositiveId


class AcceptanceBatchPreview(StrictSchema):
    items: list[AcceptanceBatchCandidate] = Field(min_length=1, max_length=100)


class AcceptanceBatchApprovalItem(AcceptanceBatchCandidate, AcceptanceTaxInput):
    tax_basis: Literal["INCLUSIVE", "EXCLUSIVE"]
    period_start: date | None = None
    period_end: date | None = None
    reason: str = Field(default="", max_length=1000)


class AcceptanceBatchApprove(StrictSchema):
    items: list[AcceptanceBatchApprovalItem] = Field(min_length=1, max_length=100)
    idempotency_key: NonEmpty = Field(max_length=64)


class AcceptanceBatchResult(Schema):
    acceptance_id: int
    status: Literal[
        "READY", "APPROVED", "ALREADY_HANDLED", "STALE", "FORBIDDEN", "SELF_SUBMITTED", "CONFLICT"
    ]
    message: str


class AcceptanceBatchProject(Schema):
    project_id: int
    project_name: str


class AcceptanceBatchPreviewOut(Schema):
    items: list[AcceptanceBatchResult]
    projects_to_close: list[AcceptanceBatchProject]


class AcceptanceBatchApproveOut(Schema):
    items: list[AcceptanceBatchResult]
    success_count: int
    failure_count: int
    closed_projects: list[AcceptanceBatchProject]


class AcceptanceZeroComplete(StrictSchema):
    reason: NonEmpty = Field(max_length=1000)


class AcceptanceEventOut(Schema):
    recorded_by_name: str = "姓名未维护"
    id: int
    action: str
    reason: str
    before: dict
    after: dict
    recorded_by_id: int
    recorded_at: datetime


class AcceptanceSubmittedValues(Schema):
    """最近一次提交时的申请值，取自 SUBMIT 事件；审核调整不会改写它。"""

    submission_number: int | None = None
    submitted_at: datetime | None = None
    submitted_by_id: int | None = None
    period_start: date | None = None
    period_end: date | None = None
    quantity_description: str = ""
    amount: Decimal | None = None
    # 历史事件按原样读取，不在这里收窄取值。
    tax_basis: str | None = None
    tax_amount: Decimal | None = None


class AcceptanceOut(Schema):
    submitted_values: AcceptanceSubmittedValues | None = None
    tax_basis: Literal["INCLUSIVE", "EXCLUSIVE"] | None = None
    tax_amount: Decimal | None = None
    tax_confirmed_at: datetime | None = None
    tax_confirmed_by_id: int | None = None
    net_amount: Decimal | None = None
    can_correct_tax: bool = False
    review_todo_id: int | None = None
    company_id: int | None = None
    company_snapshot: dict = Field(default_factory=dict)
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
    status: AcceptanceStatus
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
    revisions: list[AcceptanceEventOut]
    source: dict = Field(default_factory=dict)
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


class AcceptancePage(Schema):
    count: int
    summary: dict[str, int] = Field(default_factory=dict)
    items: list[AcceptanceOut]


class AcceptanceGroupItem(StrictSchema):
    acceptance_id: PositiveId
    version: PositiveId


class AcceptanceGroupApprove(StrictSchema):
    items: list[AcceptanceGroupItem] = Field(min_length=1, max_length=100)
    idempotency_key: NonEmpty = Field(max_length=64)
    reason: str = Field(default="", max_length=1000)


class AcceptanceGroupRetry(StrictSchema):
    idempotency_key: NonEmpty = Field(max_length=64)


class AcceptanceGroupMemberOut(Schema):
    source_event_id: int | None = None
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    batch_id: int | None = None
    project_id: int | None = None
    project_code: str | None = None
    project_name: str | None = None
    pm_name: str | None = None
    mentor_pm_name: str | None = None
    customer_name: str | None = None
    customer_full_name: str | None = None
    taxpayer_id: str | None = None
    invoice_project_name: str | None = None
    tax_classification_code: str | None = None
    acceptance_no: str | None = None
    amount: Decimal | None = None
    current_target_amount: Decimal | None = None
    is_final: bool | None = None
    period_start: date | None = None
    period_end: date | None = None
    evidence_file_id: int | None = None
    acceptance_file_id: int | None = None
    acceptance_url: str | None = None
    material_url: str | None = None
    quantity_description: str | None = None
    remarks: str | None = None


class AcceptanceGroupAttemptOut(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    id: int
    status: str | None = None
    error_code: str
    attempted_at: datetime | None = None


class AcceptanceGroupOut(Schema):
    company_current_status: str | None = None
    company_id: int | None = None
    company_snapshot: dict = Field(default_factory=dict)
    approved_by_id: int | None = None
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    id: int
    customer_id: int | None = None
    customer_name: str | None = None
    total_amount: Decimal | None = None
    current_target_amount: Decimal | None = None
    approved_at: datetime | None = None
    handoff_status: str | None = None
    error_code: str
    attempts: int
    can_retry: bool
    can_create_invoice: bool = False
    can_complete_zero: bool = False
    finance_status: str | None = None
    invoice_facts: list[InvoiceWorkMemberOut] | None = None
    members: list[AcceptanceGroupMemberOut]
    history: list[AcceptanceGroupAttemptOut]


class AcceptanceGroupPage(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    count: int
    items: list[AcceptanceGroupOut]
