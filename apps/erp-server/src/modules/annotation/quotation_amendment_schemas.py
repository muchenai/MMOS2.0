from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema
from modules.approval.types import QuotationDecisionOut
from modules.iam.finance_schemas import FinanceFieldAccess

from .pricing import PricingMethod
from .quotation_schemas import QuotationOut

Money = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]


class QuotationHistoryTarget(StrictSchema):
    batch_id: PositiveId
    target_amount: Money


class QuotationAmendmentPreviewInput(StrictSchema):
    version: PositiveId
    pricing_method: PricingMethod
    unit_price: Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=6)]
    project_plan: str = Field(default="", max_length=20000)
    theoretical_output: str = Field(default="", max_length=20000)
    profit_file_id: PositiveId | None = None
    profit_url: str = Field(default="", max_length=2000)
    reason: NonEmpty = Field(max_length=1000)
    history: list[QuotationHistoryTarget] = Field(default_factory=list, max_length=100)


class QuotationAmendmentSubmit(QuotationAmendmentPreviewInput):
    preview_fingerprint: str = Field(min_length=64, max_length=64)
    idempotency_key: NonEmpty = Field(max_length=128)
    direct: bool = False


class QuotationAmendmentReview(StrictSchema):
    version: PositiveId
    decision: Literal["APPROVE", "RETURN"]
    reason: str = Field(default="", max_length=1000)


class QuotationAmendmentWithdraw(StrictSchema):
    version: PositiveId
    reason: NonEmpty = Field(max_length=1000)


class QuotationAmendmentCapabilities(Schema):
    submission_policy: QuotationDecisionOut | None = None
    can_request: bool = False
    can_apply: bool = False
    can_adjust_history: bool = False
    can_view_adjustments: bool = False
    can_review: bool = False
    can_withdraw: bool = False


class QuotationHistoryImpact(Schema):
    batch_id: int
    title: str
    status: str
    version: int
    amount: Decimal
    target_amount: Decimal
    difference: Decimal
    invoiced_amount: Decimal | None
    received_amount: Decimal | None
    invoice_difference: Decimal | None
    receipt_difference: Decimal | None


class QuotationAmendmentPreview(Schema):
    fingerprint: str
    before: dict
    after: dict
    history: list[QuotationHistoryImpact]


class QuotationAmendmentOut(Schema):
    quotation_policy: QuotationDecisionOut | None = None
    id: int
    project_id: int
    quote_id: int
    base_version: int
    version: int
    status: str
    before: dict
    after: dict
    history: list[QuotationHistoryImpact]
    reason: str
    actor_id: int
    reviewer_id: int | None
    review_reason: str
    created_at: datetime
    decided_at: datetime | None
    capabilities: QuotationAmendmentCapabilities


class QuotationAmendmentPage(Schema):
    count: int
    items: list[QuotationAmendmentOut]


class QuotationAmendmentContext(Schema):
    quotation: QuotationOut
    pending_amendment_id: int | None
    capabilities: QuotationAmendmentCapabilities


class QuotationHistoryCandidate(Schema):
    batch_id: int
    title: str
    status: str
    version: int
    amount: Decimal
    selectable: bool
    blocked_reason: str


class QuotationHistoryCandidatePage(Schema):
    count: int
    items: list[QuotationHistoryCandidate]


class QuotationAdjustmentResolve(StrictSchema):
    bank_account_id: int | None = Field(default=None, gt=0)
    business_date: date | None = None
    version: PositiveId
    method: Literal["RECONCILE", "REFUND", "TRANSFER_ADVANCE"]
    amount: Money
    receipt_id: PositiveId | None = None
    target_project_id: PositiveId | None = None
    evidence_url: NonEmpty = Field(max_length=2000)
    reference: NonEmpty = Field(max_length=128)
    reason: NonEmpty = Field(max_length=1000)
    idempotency_key: NonEmpty = Field(max_length=128)


class QuotationAdjustmentResolutionOut(Schema):
    id: int
    method: str
    amount: Decimal
    receipt_id: int | None
    target_receipt_id: int | None
    evidence_url: str
    reference: str
    reason: str
    actor_id: int
    created_at: datetime


class QuotationAdjustmentOut(Schema):
    id: int
    project_id: int
    amendment_id: int
    batch_id: int
    status: str
    version: int
    target_amount: Decimal
    invoiced_amount: Decimal | None
    received_amount: Decimal | None
    invoice_difference: Decimal | None
    receipt_difference: Decimal | None
    can_resolve: bool
    resolutions: list[QuotationAdjustmentResolutionOut]


class QuotationAdjustmentPage(Schema):
    count: int
    items: list[QuotationAdjustmentOut]


class QuotationAdjustmentReceiptOption(Schema):
    id: int
    reference: str
    amount: Decimal
    available_amount: Decimal


class QuotationTransferProjectOption(Schema):
    id: int
    project_code: str
    project_name: str


class FinanceQuotationAdjustmentResolutionOut(QuotationAdjustmentResolutionOut):
    field_access: dict[str, FinanceFieldAccess]
    evidence_url: str | None
    actor_id: int | None


class FinanceQuotationAdjustmentOut(QuotationAdjustmentOut):
    field_access: dict[str, FinanceFieldAccess]
    resolutions: list[FinanceQuotationAdjustmentResolutionOut]


class FinanceQuotationAdjustmentReceiptOption(QuotationAdjustmentReceiptOption):
    field_access: dict[str, FinanceFieldAccess]
    id: int | None


class QuotationAdjustmentResolutionContext(Schema):
    field_access: dict[str, FinanceFieldAccess]
    available_methods: list[Literal["RECONCILE", "REFUND", "TRANSFER_ADVANCE"]]
    adjustment: FinanceQuotationAdjustmentOut
    max_outgoing_amount: Decimal
    receipts: list[FinanceQuotationAdjustmentReceiptOption]
    receipt_count: int
    transfer_projects: list[QuotationTransferProjectOption]
    transfer_project_count: int
