"""Explicit safe projections for all current approval task variants."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.command_contracts import OperationSpec
from modules.annotation.types import CliAcceptanceOut, CliApplicationOut, CliQuotationOut


class EmptyInput(StrictSchema):
    pass


class TodoListInput(StrictSchema):
    tab: Literal["PENDING", "HANDLED", "INITIATED"] = "PENDING"
    offset: Annotated[int, Field(ge=0, le=100000)] = 0
    limit: Annotated[int, Field(ge=1, le=100)] = 50


class TodoGetInput(StrictSchema):
    id: PositiveId


class CliTodo(Schema):
    id: int
    type: str
    status: str
    title: str
    created_at: datetime
    handled_at: datetime | None = None
    application_id: int | None = None
    quote_id: int | None = None
    acceptance_id: int | None = None
    amendment_id: int | None = None
    output_request_id: int | None = None
    attendance_submission_id: int | None = None
    attendance_month_change_id: int | None = None
    project_id: int | None = None
    customer_name: str = ""
    initiator_name: str = ""
    initiator_department_name: str = ""
    initiator_id: int | None = None
    round: int | None = None
    can_review: bool
    effective_actions: list[str] = Field(default_factory=list)


class CliTodoPage(Schema):
    count: int
    items: list[CliTodo]
    has_more: bool
    truncated: bool = False
    pages_read: int = 1
    next_offset: int | None


class CliTodoCount(Schema):
    """Domain count includes startup, signing and operating work in addition to approvals."""

    count: int


class CliSnapshot(Schema):
    project_name: str | None = None
    project_code: str | None = None
    project_type: str | None = None
    parent_id: int | None = None
    customer_name: str | None = None
    pm_name: str | None = None
    month: str | None = None
    title: str | None = None
    reason: str | None = None
    version: int | None = None
    pricing_method: str | None = None
    unit_price: Decimal | None = None
    currency: str | None = None


class CliAttendance(Schema):
    id: int
    project_id: int
    month: str
    version: int
    approval_status: str
    read_status: str
    can_view_submission: bool
    valid_count: int
    error_count: int
    row_count: int
    actor_id: int
    actor_name: str
    submitted_at: datetime
    review_reason: str
    reviewer_id: int | None
    reviewer_name: str
    reviewed_at: datetime | None


class CliAttendanceMonth(Schema):
    id: int
    month_id: int
    owner_pm_id: int
    owner_pm_name: str
    month: str
    actor_id: int
    actor_name: str
    kind: str
    status: str
    submitted_at: datetime
    late: bool
    version: int
    valid_count: int
    error_count: int
    error_code: str
    can_review: bool
    review_reason: str
    reviewed_at: datetime | None


class CliOutputJob(Schema):
    id: int
    project_id: int
    actor_id: int | None
    actor_name: str
    project_code: str
    project_name: str
    trigger: str
    status: str
    date_from: date
    date_to: date
    version: int
    processed_count: int
    error_count: int
    error_code: str
    requested_at: datetime
    finished_at: datetime | None


class CliAmendment(Schema):
    id: int
    project_id: int
    quote_id: int
    base_version: int
    version: int
    status: str
    before: CliSnapshot
    after: CliSnapshot
    reason: str
    actor_id: int
    reviewer_id: int | None
    review_reason: str
    created_at: datetime
    decided_at: datetime | None


class CliTodoDetail(CliTodo):
    submitted_snapshot: CliSnapshot | None = None
    application: CliApplicationOut | None = None
    quotation: CliQuotationOut | None = None
    acceptance: CliAcceptanceOut | None = None
    attendance_request: CliAttendance | None = None
    attendance_month_change: CliAttendanceMonth | None = None
    output_request: CliOutputJob | None = None
    amendment: CliAmendment | None = None


def cli_operations():
    from .cli_sensitive import operations

    return (
        *operations(),
        OperationSpec(
            "approval.list",
            ("approval", "list"),
            "approval:read",
            TodoListInput,
            CliTodoPage,
            "GET /api/v1/approvals/todos",
            pagination_mode="offset",
        ),
        OperationSpec(
            "approval.count",
            ("approval", "count"),
            "approval:read",
            EmptyInput,
            CliTodoCount,
            "GET /api/v1/approvals/todos/count",
        ),
        OperationSpec(
            "approval.get",
            ("approval", "get"),
            "approval:read",
            TodoGetInput,
            CliTodoDetail,
            "GET /api/v1/approvals/todos/{task_id}",
        ),
    )


def cli_read(actor, command_id, params):
    from . import services

    if command_id == "approval.count":
        return services.todo_count(actor)
    if command_id == "approval.get":
        data = services.todo_detail(actor, params["id"])
        known = {
            "PROJECT_INITIATION",
            "PROJECT_QUOTATION",
            "PROJECT_ACCEPTANCE",
            "PROJECT_QUOTATION_AMENDMENT",
            "PROJECT_OUTPUT_BACKFILL",
            "PROJECT_MONTHLY_ATTENDANCE",
            "PM_MONTH_ATTENDANCE",
        }
        if data["type"] not in known:
            return CliTodo.model_validate(data).model_dump()
        return data
    if command_id == "approval.list":
        data = services.todos(actor, **params)
        next_offset = params["offset"] + len(data["items"])
        return {
            **data,
            "has_more": next_offset < data["count"],
            "next_offset": next_offset if next_offset < data["count"] else None,
        }
    raise ValueError("Unknown CLI approval operation")
