from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from ninja import Schema
from pydantic import AwareDatetime, Field, model_validator

from erp_server.business import NonEmpty, PositiveId, StrictSchema
from modules.approval.types import QuotationDecisionOut

from .pricing import PricingMethod

Price = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=6)]
# 报价人效（件/人/小时）精度与单价一致，但只接受正数；空值表示未填写。
QuotedEfficiency = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=6)]
QuotationStage = Literal[
    "WAITING_QUOTE", "DRAFT", "SUBMITTED", "RETURNED", "SUCCEEDED", "TERMINATED", "LEGACY"
]
QuotationStageFilter = QuotationStage | Literal["ACTIONABLE"]


class QuotationSigningInput(StrictSchema):
    aidp_project_id: str | None = Field(default=None, max_length=200)
    aidp_subproject_id: str | None = Field(default=None, max_length=200)
    signing_confirmation_result: Literal["", "CONFIRMED", "NOT_CONFIRMED"] | None = None
    signing_confirmed_at: AwareDatetime | None = None
    signing_file_id: PositiveId | None = None


class QuotationInput(StrictSchema):
    pricing_method: PricingMethod | None = None
    unit_price: Price | None = None
    quoted_efficiency: QuotedEfficiency | None = None
    project_plan: str = Field(default="", max_length=20000)
    theoretical_output: str = Field(default="", max_length=20000)
    profit_file_id: PositiveId | None = None
    profit_url: str = Field(default="", max_length=2000)


class QuotationCreate(QuotationInput, QuotationSigningInput):
    project_id: PositiveId
    manual_closure_id: PositiveId | None = None
    submit: bool = False
    idempotency_key: NonEmpty = Field(max_length=128)

    @model_validator(mode="after")
    def positive_submission(self):
        if self.submit and (not self.pricing_method or not self.unit_price or self.unit_price <= 0):
            raise ValueError("提交报价须选择计价方式并填写正单价")
        return self


class QuotationUpdate(QuotationSigningInput):
    version: PositiveId
    pricing_method: PricingMethod | None = None
    unit_price: Price | None = None
    quoted_efficiency: QuotedEfficiency | None = None
    project_plan: str | None = Field(default=None, max_length=20000)
    theoretical_output: str | None = Field(default=None, max_length=20000)
    profit_file_id: PositiveId | None = None
    profit_url: str | None = Field(default=None, max_length=2000)


class QuotationSubmit(QuotationSigningInput):
    version: PositiveId
    idempotency_key: NonEmpty = Field(max_length=128)


class QuotationSigningConfirm(QuotationSubmit):
    pass


class QuotationReview(QuotationSigningInput):
    version: PositiveId
    decision: Literal["APPROVE", "RETURN"]
    reason: str = Field(default="", max_length=1000)


class QuotationCapabilities(Schema):
    can_confirm_signing: bool = False
    submission_policy: QuotationDecisionOut | None = None
    can_submit_directly: bool = False
    can_request_amendment: bool = False
    can_apply_amendment: bool = False
    can_adjust_history: bool = False
    can_create: bool
    can_edit: bool
    can_submit: bool
    can_review: bool
    can_requote: bool


class QuotationSource(Schema):
    manual_closure_id: int | None = None
    project_type: Literal["ORDINARY", "SUBPROJECT"] = "ORDINARY"
    project_id: int
    project_code: str
    project_name: str
    customer_id: int
    customer_name: str
    requirement_id: int | None
    requirement_code: str | None
    requirement_name: str
    requirement_pricing_method: str
    initiation_id: int | None
    initiation_status: str | None
    pm_id: int
    pm_name: str
    trial_id: int | None
    trial_result: str
    trial_status: str
    trial_result_revision_id: int | None
    trial_result_revision: int | None


class QuotationHistoryOut(Schema):
    id: int
    round: int
    status: str
    version: int
    unit_price: Decimal | None
    pricing_method: str
    submitted_at: datetime | None
    submitted_by_id: int | None
    previous_quote_id: int | None


class QuotationListItem(Schema):
    is_deferred: bool = Field(default_factory=bool)
    flow_revision: int = 1
    project_type: Literal["ORDINARY", "SUBPROJECT"]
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
    stage: QuotationStage
    updated_at: datetime
    capabilities: QuotationCapabilities


class QuotationPage(Schema):
    count: int
    summary: dict[str, int]
    items: list[QuotationListItem]


class QuotationEventOut(Schema):
    actor_name: str = "姓名未维护"
    id: int
    action: str
    actor_id: int
    recorded_at: datetime
    reason: str
    before: dict
    after: dict


class QuotationOut(QuotationListItem):
    quotation_policy: QuotationDecisionOut | None = None
    is_deferred_completion: bool = Field(default_factory=bool)
    source_type: Literal[
        "INITIATION", "ORDINARY", "SUBPROJECT", "HISTORICAL_IMPORT", "SUPPLEMENTARY"
    ]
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
    # 当次提交的报价人效；visible 按本轮报价时的计价方式判断，修改报价后保持不变。
    quoted_efficiency: Decimal | None = None
    quoted_efficiency_visible: bool = False
    quote_id: int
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
    source: QuotationSource
    events: list[QuotationEventOut]
    history: list[QuotationHistoryOut]


class QuotationContext(Schema):
    flow_revision: int = 1
    requires_signing_confirmation: bool = False
    project_id: int
    commercial_workflow_version: int
    eligible: bool
    blocked_reason: str
    source: QuotationSource
    latest_quote: QuotationOut | None
    history: list[QuotationHistoryOut]
    pricing_methods: list[str]
    capabilities: QuotationCapabilities
