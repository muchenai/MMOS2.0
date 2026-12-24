from datetime import date, datetime
from typing import Literal
from uuid import UUID

from ninja import Query, Router, Schema
from pydantic import Field

from .services import operation_page, security_event_page

router = Router(tags=["audit"])


class SecurityEvent(Schema):
    id: int
    actor_id: int | None
    actor_name: str = "姓名未维护"
    target_user_id: int | None
    target_user_name: str = "—"
    action: str
    outcome: str
    request_id: UUID | None
    client_source: str | None = None
    command_id: str | None = None
    grant_id: UUID | None = None
    execution_id: UUID | None = None
    created_at: datetime


class SecurityEvents(Schema):
    items: list[SecurityEvent]
    total: int


class EventQuery(Schema):
    page: int = Field(default=1, ge=1, le=10000)
    actor: str = Field(default="", max_length=100)
    action: str = Field(default="", max_length=64)
    outcome: str = Field(default="", max_length=64)
    date_from: date | None = None
    date_to: date | None = None


@router.get("security-events", response=SecurityEvents)
def security_events(request, query: Query[EventQuery]):
    return security_event_page(
        request.user,
        page=query.page,
        actor_search=query.actor,
        action=query.action,
        outcome=query.outcome,
        date_from=query.date_from,
        date_to=query.date_to,
    )


class OperationFilters(Schema):
    source: Literal["AUDIT", "CLI", "PROJECT", "MESSAGE", "OBJECT"] = "AUDIT"
    page: int = Field(default=1, ge=1, le=10000)
    actor: str = Field(default="", max_length=100)
    owner: str = Field(default="", max_length=100)
    acting_mode: str = Field(default="", max_length=255)
    domain: str = Field(default="", max_length=32)
    channel: str = Field(default="", max_length=24)
    project_id: int | None = Field(default=None, gt=0)
    application_id: int | None = Field(default=None, gt=0)
    object_type: str = Field(default="", max_length=32)
    object_id: int | None = Field(default=None, gt=0)
    batch_key: str = Field(default="", max_length=128)
    delegated_only: bool = False
    exclude_routine_notifications: bool = False
    exclude_drafts: bool = False
    command_id: str = Field(default="", max_length=100)
    request_id: UUID | None = None
    grant_id: UUID | None = None
    event_id: UUID | None = None
    execution_id: UUID | None = None
    date_from: date | None = None
    date_to: date | None = None


class OperationChange(Schema):
    field: str
    before: str | int | bool | float | list[int] | None
    after: str | int | bool | float | list[int] | None


class DeliveryStatus(Schema):
    channel: str
    status: str
    attempts: int
    receipt: str
    sent_at: datetime | None
    read_at: datetime | None
    error_code: str


class BusinessAuditEntry(Schema):
    id: int
    event_id: UUID | None
    actor_name: str
    owner_name: str
    acting_mode: str
    channel: str
    domain: str
    project_id: int | None
    application_id: int | None
    round: int | None
    label: str
    action: str
    action_code: str = ""
    object_type: str
    object_id: int
    command_id: str
    execution_id: UUID | None
    grant_id: UUID | None
    request_id: UUID | None
    job_name: str
    job_id: str
    confirmed_at: datetime | None
    changes: list[OperationChange]
    basis: dict
    deliveries: list[DeliveryStatus]
    created_at: datetime


class OperationPage(Schema):
    total: int
    can_export: bool
    items: list[BusinessAuditEntry]


@router.get("operations", response=OperationPage)
def operation_history(request, query: Query[OperationFilters]):
    return operation_page(request.auth, query.model_dump())


@router.get("operations/export", response=str)
def export_operations(request, query: Query[OperationFilters]):
    return operation_page(request.auth, query.model_dump(), export=True)
