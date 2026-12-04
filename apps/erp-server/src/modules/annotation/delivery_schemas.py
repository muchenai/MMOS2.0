from decimal import Decimal
from typing import Literal

from ninja import Schema
from pydantic import Field, model_validator

from erp_server.business import PositiveId, StrictSchema

from .acceptance_schemas import AcceptanceOut


class DeliveryAction(StrictSchema):
    version: PositiveId
    action: Literal[
        "PAUSE",
        "RESUME",
        "CONFIRM_OPERATING",
    ]
    reason: str = Field(default="", max_length=1000)
    idempotency_key: str = Field(default="", max_length=128)

    @model_validator(mode="after")
    def validate_reason(self):
        if not self.reason.strip():
            self.reason = ""
        return self


class BatchSettlementOut(AcceptanceOut):
    amount: Decimal | None
    invoiced_amount: Decimal | None = None
    received_amount: Decimal | None = None
    outstanding_amount: Decimal | None = None
    overdue_amount: Decimal | None = None
    invoice_status: str
    receipt_status: str


class DeliveryActionResult(Schema):
    project_id: int
    project_status: str
    project_version: int
    lifecycle_actions: list[str]


class ProjectSettlementSummary(Schema):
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
    batches: list[BatchSettlementOut]
    acceptance_source: dict = Field(default_factory=dict)
    lifecycle_actions: list[str]
