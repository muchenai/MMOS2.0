from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from erp_server.business import PositiveId
from modules.annotation.types import QuotationSigningInput

Offset = Annotated[int, Field(ge=0)]
Limit = Annotated[int, Field(ge=1, le=100)]


class TodoReview(QuotationSigningInput):
    version: PositiveId
    business_changes: dict | None = None
    edit_reason: str = Field(default_factory=str, max_length=1000)
    decision: Literal["APPROVE", "RETURN"]
    reason: str = Field(default="", max_length=1000)
    period_start: date | None = None
    period_end: date | None = None
    tax_basis: Literal["EXCLUSIVE", "INCLUSIVE"] | None = None
    tax_amount: Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)] | None = None
    idempotency_key: UUID | None = None


from modules.approval.routing_schemas import RoutingAssignmentOut  # noqa: E402

from .quotation_policy_schemas import QuotationDecisionOut  # noqa: E402


class ApprovalApplicationOut(RoutingAssignmentOut):
    has_application_files: bool = False
    initiation_source: str | None = None
    source_requirement_id: int | None = None
    source_requirement_version: int | None = None
    requirement_input: dict | None = None
    requirement_supplement: str | None = None
    submission_history: list[dict] = Field(default_factory=list)
    review_editable_fields: list[str] = Field(default_factory=list)
    can_view_quotation: bool = True
    quotation_policy: QuotationDecisionOut | None = None
    submission_policy: QuotationDecisionOut | None = None
    can_view_parent_project: bool = False
    can_view_project: bool = False
    withdrawal_history: list[dict] = Field(default_factory=list)
    can_edit: bool
    can_withdraw: bool
    can_review: bool
    can_approve: bool
    can_return: bool
    can_submit: bool
    can_direct_initiate: bool
    can_convert_to_direct: bool
    todo_id: int | None
    initiation_method: str | None
    initiation: dict | None
    review_history: list[dict]
    id: int
    project_type: Literal["ORDINARY", "SUBPROJECT"]
    parent_id: int | None
    quotation: dict | None
    approval_event_id: str | None = None
    confirmed_quote_id: int | None = None
    requirement_id: int | None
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
