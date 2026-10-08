from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from ninja import Schema
from pydantic import Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema

from .models.acceptance import AcceptanceStatus

Amount = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=2)]


class AcceptanceInput(StrictSchema):
    title: NonEmpty = Field(max_length=200)
    delivery_scope: NonEmpty
    amount: Amount
    material_url: str = Field(default="", max_length=2000)
    is_final: bool = False


class AcceptanceCreate(AcceptanceInput):
    project_id: PositiveId


class AcceptanceUpdate(AcceptanceInput):
    version: PositiveId


class AcceptanceAction(StrictSchema):
    version: PositiveId


class AcceptanceReview(AcceptanceAction):
    approve: bool
    reason: str = ""


class AcceptanceConfirm(AcceptanceAction):
    accepted: bool
    evidence_url: str = Field(default="", max_length=2000)
    confirmed_on: date | None = None
    reason: str = ""


class AcceptanceVoid(AcceptanceAction):
    reason: NonEmpty


class AcceptanceEventOut(Schema):
    id: int
    action: str
    reason: str
    before: dict
    after: dict
    recorded_by_id: int
    recorded_at: datetime


class AcceptanceOut(Schema):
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


class AcceptancePage(Schema):
    count: int
    items: list[AcceptanceOut]
