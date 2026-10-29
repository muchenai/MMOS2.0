from datetime import datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema

from .output_schemas import OutputConfigurationInput


class StartupDocumentsInput(StrictSchema):
    version: int = Field(strict=True, gt=0)
    idempotency_key: str = Field(min_length=1, max_length=128)
    management_url: str | None = Field(default=None, min_length=1, max_length=2000)
    output: OutputConfigurationInput | None = None


class StartupLinkInput(StrictSchema):
    kind: Literal["MANAGEMENT", "OUTPUT"]
    url: str = Field(min_length=1, max_length=2000)
    version: int = Field(strict=True, gt=0)
    idempotency_key: str = Field(min_length=1, max_length=128)


class StartupLinkOut(Schema):
    url: str
    submitted_by_id: int
    submitted_at: datetime | None
    validated: bool = False
    source_kind: str = ""
    file_name: str = ""
    source_version: int = 0


class ProjectStartupOut(Schema):
    management_document_url: str = ""
    latest_attendance_url: str = ""
    project_id: int
    project_version: int
    flow_revision: int
    project_status: str
    first_started_at: datetime | None
    links: dict[str, StartupLinkOut]
    missing_conditions: list[str]
    progression_status: str
    can_submit: bool
    can_submit_management: bool = False
    can_view_output: bool = False
    can_manage_output: bool = False
    can_retry: bool = False


class InvoiceWorkMemberOut(Schema):
    billing_request_id: int
    batch_id: int
    project_code: str
    project_name: str
    acceptance_no: str
    amount: str
    current_target_amount: str
    customer_name: str
    customer_full_name: str = ""
    taxpayer_id: str = ""
    invoice_project_name: str = ""
    tax_classification_code: str = ""
    payment_terms_days: int | None = None
    invoice_serial_number: str = ""
    invoice_type: str = ""
    is_tax_inclusive: bool | None = None
    ocr_remark: str = ""
    quantity: str | None = None
    unit_price: str | None = None
    tax_rate: str | None = None
    pm_name: str
    status: str


class ProjectWorkItemOut(Schema):
    id: int
    project_id: int
    project_name: str
    project_code: str
    kind: str
    title: str
    status: str
    created_at: datetime
    completed_at: datetime | None
    target_url: str
    audience: str = "PM"
    acceptance_task: bool = False
    error_code: str = ""
    customer_id: int | None = None
    total_amount: str | None = None
    current_target_total_amount: str | None = None
    member_count: int = 0
    members: list[InvoiceWorkMemberOut] = []


class ProjectWorkItemPage(Schema):
    count: int
    items: list[ProjectWorkItemOut]
