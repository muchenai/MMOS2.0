from datetime import datetime
from decimal import Decimal
from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema
from modules.iam.finance_schemas import FinanceFieldAccessMap

from .acceptance_schemas import AcceptanceGroupItem, AcceptanceOut

BillingApplicationStatus = Literal[
    "SUBMITTED", "RETURNED", "CANCELLED", "INVOICED", "COMPLETED_ZERO"
]


class BillingApplicationCreate(StrictSchema):
    items: list[AcceptanceGroupItem] = Field(min_length=1, max_length=100)
    idempotency_key: NonEmpty = Field(max_length=64)
    reason: str = Field(default="", max_length=1000)


class BillingApplicationAction(StrictSchema):
    version: PositiveId
    idempotency_key: NonEmpty = Field(max_length=64)
    reason: NonEmpty = Field(max_length=1000)


class BillingApplicationCompanyConfirm(StrictSchema):
    company_id: PositiveId
    version: PositiveId
    idempotency_key: NonEmpty = Field(max_length=64)


class BillingApplicationCandidateOut(AcceptanceOut):
    customer_id: int
    customer_name: str
    customer_full_name: str
    taxpayer_id: str
    invoice_project_name: str
    tax_classification_code: str
    target_amount: Decimal


class BillingApplicationCandidatePage(Schema):
    count: int
    items: list[BillingApplicationCandidateOut]


class BillingApplicationMemberOut(Schema):
    company_id: int | None = None
    company_snapshot: dict = Field(default_factory=dict)
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    batch_id: int | None = None
    acceptance_id: int | None = None
    billing_request_id: int | None = None
    version: int
    project_id: int | None = None
    project_code: str | None = None
    project_name: str | None = None
    acceptance_no: str | None = None
    amount: Decimal | None = None
    target_amount: Decimal | None = None
    current_target_amount: Decimal | None = None
    customer_name: str | None = None
    customer_full_name: str | None = None
    taxpayer_id: str | None = None
    invoice_project_name: str | None = None
    tax_classification_code: str | None = None
    evidence_file_id: int | None = None
    acceptance_file_id: int | None = None


class BillingApplicationHistoryOut(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    id: int
    action: str | None = None
    reason: str | None = None
    actor_id: int | None = None
    created_at: datetime


class BillingApplicationOut(Schema):
    company_confirmed: bool = False
    company_confirmed_at: datetime | None = None
    company_confirmed_by_id: int | None = None
    company_confirmed_by_name: str | None = None
    can_confirm_company: bool = False
    customer_full_name: str | None = None
    taxpayer_id: str | None = None
    invoice_project_name: str | None = None
    tax_classification_code: str | None = None
    payment_terms_days: int | None = None
    company_id: int | None = None
    company_snapshot: dict = Field(default_factory=dict)
    company_current_status: str | None = None
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    id: int
    version: int
    status: BillingApplicationStatus | None = None
    customer_id: int | None = None
    customer_name: str | None = None
    total_amount: Decimal | None = None
    submitted_by_id: int | None = None
    submitted_at: datetime
    reason: str | None = None
    closed_reason: str | None = None
    invoice_id: int | None = None
    can_cancel: bool = False
    can_return: bool = False
    can_create_invoice: bool = False
    can_complete_zero: bool = False
    needs_reconfirmation: bool = False
    reconfirmation_reason: str = ""
    members: list[BillingApplicationMemberOut]
    application_history: list[BillingApplicationHistoryOut] = Field(default_factory=list)


class BillingApplicationPage(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    count: int
    items: list[BillingApplicationOut]


InvoiceMatterStatus = Literal["PENDING", "PROCESSING", "COMPLETED", "NEEDS_INFO", "CANCELLED"]


class InvoiceMatterMemberOut(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    batch_id: int | None = None
    project_id: int | None = None
    project_code: str | None = None
    project_name: str | None = None
    acceptance_no: str | None = None
    amount: Decimal | None = None
    current_target_amount: Decimal | None = None
    customer_name: str | None = None


class InvoiceMatterOut(Schema):
    key: str
    source_type: Literal["APPLICATION", "REQUEST", "GROUP"]
    source_id: int
    target_url: str | None = None
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    status: InvoiceMatterStatus | None = None
    source_status: str | None = None
    customer_name: str | None = None
    company_id: int | None = None
    company_snapshot: dict = Field(default_factory=dict)
    total_amount: Decimal | None = None
    created_at: datetime
    members: list[InvoiceMatterMemberOut]


class InvoiceMatterPage(Schema):
    count: int
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    items: list[InvoiceMatterOut]
