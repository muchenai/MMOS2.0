from datetime import datetime
from typing import Literal

from ninja import Router, Schema

from erp_server.business import ERRORS
from modules.annotation.types import (
    AcceptanceOut,
    AttendanceDetail,
    AttendanceSubmissionOut,
    OutputJobOut,
    QuotationAmendmentOut,
    QuotationOut,
)

from . import services
from .schemas import ApprovalApplicationOut, Limit, Offset, TodoReview

router = Router(tags=["approval"])


class TodoOut(Schema):
    amendment_id: int | None = None
    type: str
    customer_name: str
    initiator_name: str
    initiator_department_name: str
    id: int
    application_id: int
    quote_id: int | None = None
    acceptance_id: int | None = None
    output_request_id: int | None = None
    attendance_submission_id: int | None = None
    project_id: int | None = None
    status: str
    round: int
    title: str
    initiator_id: int
    created_at: datetime
    handled_at: datetime | None
    can_review: bool


class TodoPage(Schema):
    count: int
    items: list[TodoOut]


class TodoCount(Schema):
    count: int


class TodoDetail(TodoOut):
    application: ApprovalApplicationOut
    submitted_snapshot: dict


class QuotationTodoDetail(TodoOut):
    quotation: QuotationOut
    submitted_snapshot: dict


class AcceptanceTodoDetail(TodoOut):
    acceptance: AcceptanceOut
    submitted_snapshot: dict


class OutputBackfillTodoDetail(TodoOut):
    output_request: OutputJobOut
    submitted_snapshot: dict


class AttendanceTodoDetail(TodoOut):
    attendance_request: AttendanceDetail | None
    submitted_snapshot: dict


class QuotationAmendmentTodoDetail(TodoOut):
    amendment: QuotationAmendmentOut
    submitted_snapshot: dict


@router.get("todos", response={200: TodoPage, **ERRORS})
def todos(
    request,
    tab: Literal["PENDING", "HANDLED", "INITIATED"] = "PENDING",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.todos(request.auth, tab=tab, offset=offset, limit=limit)


@router.get("todos/count", response={200: TodoCount, **ERRORS})
def todo_count(request):
    return services.todo_count(request.auth)


@router.get(
    "todos/{task_id}",
    response={
        200: TodoDetail
        | QuotationTodoDetail
        | AcceptanceTodoDetail
        | OutputBackfillTodoDetail
        | AttendanceTodoDetail
        | QuotationAmendmentTodoDetail,
        **ERRORS,
    },
)
def todo_detail(request, task_id: int):
    return services.todo_detail(request.auth, task_id)


@router.post(
    "todos/{task_id}/review",
    response={
        200: ApprovalApplicationOut
        | QuotationOut
        | AcceptanceOut
        | OutputJobOut
        | AttendanceSubmissionOut
        | QuotationAmendmentOut,
        **ERRORS,
    },
)
def review_todo(request, task_id: int, payload: TodoReview):
    return services.review_todo(request.auth, task_id, payload.model_dump())
