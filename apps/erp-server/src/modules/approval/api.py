from datetime import date, datetime
from typing import Literal

from ninja import Router, Schema
from pydantic import Field

from erp_server.business import ERRORS, PositiveId
from modules.annotation.types import (
    AcceptanceOut,
    AttendanceMonthChangeOut,
    OutputJobOut,
    QuotationAmendmentOut,
    QuotationOut,
)
from modules.hr.types import (
    ContractRenewalDetail,
    RecruitmentRequestOut,
    TrainingReminderDetail,
)

from . import services
from .schemas import ApprovalApplicationOut, Limit, Offset, TodoReview

router = Router(tags=["approval"])


from .routing_schemas import RoutingAssignmentOut  # noqa: E402


class TodoOut(RoutingAssignmentOut):
    current_node_name: str = Field(default_factory=str)
    assignee_scope_mode: str = Field(default_factory=str)
    pending_departments: list[str] = Field(default_factory=list)
    pending_candidates: list[str] = Field(default_factory=list)
    handled_by: int | None = None
    handled_by_name: str = Field(default_factory=str)
    handled_by_department: str = Field(default_factory=str)
    handled_channel: str = Field(default_factory=str)
    submitted_by_name: str = Field(default_factory=str)
    history_only: bool = Field(default_factory=bool)
    work_item_id: int | None = None
    work_source: str = Field(default_factory=str)
    decision_reason: str = Field(default_factory=str)
    overdue: bool | None = None
    remaining_count: int | None = None
    recruitment_request_id: int | None = None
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
    renewal_id: int | None = None
    attendance_month_change_id: int | None = None
    project_id: int | None = None
    status: str
    round: int
    title: str
    initiator_id: int | None
    created_at: datetime
    handled_at: datetime | None
    can_review: bool


class TodoPage(Schema):
    count: int
    items: list[TodoOut]


class PendingInboxItem(Schema):
    key: str
    kind: Literal[
        "APPROVAL",
        "PERSONNEL_CONFIRM",
        "PERSONNEL_BACKFILL",
        "PERSONNEL_RETURN",
        "PROJECT_QUOTATION",
    ]
    title: str
    created_at: datetime | None
    target_url: str
    approval: TodoOut | None
    project_name: str
    person_name: str
    period_summary: str | None = None
    hours_summary: str | None = None
    reason_label: str | None = None


class PendingInboxPage(Schema):
    count: int
    items: list[PendingInboxItem]


class TodoCount(Schema):
    count: int


class TodoCountSummary(Schema):
    count: int
    approval: int = 0
    invoice: int = 0
    operating: int = 0
    project_work: int = 0
    signing: int = 0
    quotation: int = 0
    personnel_confirm: int = 0
    personnel_backfill: int = 0
    personnel_return: int = 0
    personnel_coordination: int = 0


class TodoReviewRecord(Schema):
    round: int
    decision: Literal["APPROVED", "RETURNED"]
    reviewer_id: int | None
    reviewer_name: str
    decided_at: datetime | None
    reason: str


class TodoDetail(TodoOut):
    recruitment_request: dict | None = None
    onboarding_id: int | None = None
    application: ApprovalApplicationOut | None
    submitted_snapshot: dict
    review_history: list[TodoReviewRecord] = Field(default_factory=list)


class QuotationTodoDetail(TodoOut):
    quotation: QuotationOut
    submitted_snapshot: dict


class AcceptanceTodoDetail(TodoOut):
    acceptance: AcceptanceOut
    submitted_snapshot: dict


class OutputBackfillTodoDetail(TodoOut):
    output_request: OutputJobOut
    submitted_snapshot: dict


class AttendanceMonthTodoDetail(TodoOut):
    attendance_month_change: AttendanceMonthChangeOut | None
    submitted_snapshot: dict


class QuotationAmendmentTodoDetail(TodoOut):
    amendment: QuotationAmendmentOut
    submitted_snapshot: dict


class ContractRenewalTodoDetail(TodoOut):
    renewal: ContractRenewalDetail
    submitted_snapshot: dict


class ProjectTrainingTodoDetail(TodoOut):
    training: TrainingReminderDetail
    submitted_snapshot: dict


@router.get("todos", response={200: TodoPage, **ERRORS})
def todos(
    request,
    tab: Literal["PENDING", "HANDLED", "INITIATED", "TEAM_HANDLED"] = "PENDING",
    handler: str = "",
    initiator: str = "",
    result: str = "",
    date_from: date | None = None,
    date_to: date | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
    search: str = "",
    task_type: str = "",
):
    return services.todos(
        request.auth,
        tab=tab,
        offset=offset,
        limit=limit,
        search=search,
        task_type=task_type,
        handler=handler,
        initiator=initiator,
        result=result,
        date_from=date_from,
        date_to=date_to,
    )


@router.get("pending-inbox", response={200: PendingInboxPage, **ERRORS})
def pending_inbox(
    request, offset: Offset = 0, limit: Limit = 50, search: str = "", task_type: str = ""
):
    return services.pending_inbox(
        request.auth, offset=offset, limit=limit, search=search, task_type=task_type
    )


@router.get("todos/count", response={200: TodoCount, **ERRORS})
def todo_count(request):
    return services.todo_count(request.auth)


@router.get("todos/count-summary", response={200: TodoCountSummary, **ERRORS})
def todo_count_summary(request):
    return services.todo_count_summary(request.auth)


class ProjectManagerTodoOut(Schema):
    id: str
    task_id: int | None
    source: Literal["APPROVAL", "APPLICATION", "WORK_ITEM"]
    owner_basis: Literal["REVIEWER", "ORIGINAL_CREATOR", "ASSIGNEE"]
    pm_id: int
    pm_name: str
    type: str
    title: str
    created_at: datetime
    status: str
    can_review: Literal[False]
    target_url: str = ""


class ProjectManagerTodoPage(Schema):
    count: int
    items: list[ProjectManagerTodoOut]


@router.get("project-manager-todos", response={200: ProjectManagerTodoPage, **ERRORS})
def project_manager_todos(
    request, pm_id: PositiveId | None = None, offset: Offset = 0, limit: Limit = 20
):
    return services.project_manager_todos(request.auth, pm_id=pm_id, offset=offset, limit=limit)


@router.get(
    "todos/{task_id}",
    response={
        200: TodoDetail
        | QuotationTodoDetail
        | AcceptanceTodoDetail
        | OutputBackfillTodoDetail
        | AttendanceMonthTodoDetail
        | QuotationAmendmentTodoDetail
        | ContractRenewalTodoDetail
        | ProjectTrainingTodoDetail,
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
        | AttendanceMonthChangeOut
        | QuotationAmendmentOut
        | ContractRenewalDetail
        | RecruitmentRequestOut,
        **ERRORS,
    },
)
def review_todo(request, task_id: int, payload: TodoReview):
    return services.review_todo(request.auth, task_id, payload.model_dump())


from .routing_schemas import (  # noqa: E402
    RoutingAssignmentOut,
    RoutingOptionPage,
    RoutingPolicyInput,
    RoutingPolicyOut,
    RoutingPolicyPage,
    RoutingPolicySave,
    RoutingPreview,
    RoutingReassignmentSave,
    RoutingSources,
    RoutingTaskPage,
)


@router.get("project-routing", response={200: RoutingPolicyPage, **ERRORS})
def project_routing_list(request):
    return services.project_routing_list(request.auth)


@router.get("project-routing/options", response={200: RoutingOptionPage, **ERRORS})
def project_routing_options(
    request,
    kind: Literal["person", "department"] = "person",
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.project_routing_options(
        request.auth, kind=kind, search=search, offset=offset, limit=limit
    )


@router.get("project-routing-tasks", response={200: RoutingTaskPage, **ERRORS})
def reassignable_project_tasks(
    request,
    offset: Offset = 0,
    limit: Limit = 50,
    search: str = "",
    task_type: Literal[
        "", "project_initiation_request", "project_quote", "quotation_amendment"
    ] = "",
):
    return services.reassignable_project_tasks(
        request.auth, offset=offset, limit=limit, search=search, task_type=task_type
    )


@router.get("project-routing/{project_type}", response={200: RoutingPolicyOut, **ERRORS})
def project_routing_detail(request, project_type: Literal["ORDINARY", "SUBPROJECT"]):
    return services.project_routing_detail(request.auth, project_type)


@router.post("project-routing/{project_type}/preview", response={200: RoutingPreview, **ERRORS})
def preview_project_routing(
    request, project_type: Literal["ORDINARY", "SUBPROJECT"], payload: RoutingPolicyInput
):
    return services.preview_project_routing(request.auth, project_type, payload.model_dump())


@router.put("project-routing/{project_type}", response={200: RoutingPolicyOut, **ERRORS})
def save_project_routing(
    request, project_type: Literal["ORDINARY", "SUBPROJECT"], payload: RoutingPolicySave
):
    return services.save_project_routing(request.auth, project_type, payload.model_dump())


@router.post("todos/{task_id}/reassignment/preview", response={200: RoutingPreview, **ERRORS})
def preview_project_reassignment(request, task_id: int, payload: RoutingSources):
    return services.preview_project_reassignment(request.auth, task_id, payload.model_dump())


@router.post("todos/{task_id}/reassignment", response={200: RoutingAssignmentOut, **ERRORS})
def save_project_reassignment(request, task_id: int, payload: RoutingReassignmentSave):
    return services.save_project_reassignment(request.auth, task_id, payload.model_dump())


from .quotation_policy_schemas import (  # noqa: E402
    QuotationPolicyInput,
    QuotationPolicyKind,
    QuotationPolicyOut,
    QuotationPolicyPage,
    QuotationPolicySave,
)


@router.get("quotation-policies", response={200: QuotationPolicyPage, **ERRORS})
def quotation_policy_list(request):
    return services.quotation_policy_list(request.auth)


@router.get("quotation-policies/{kind}", response={200: QuotationPolicyOut, **ERRORS})
def quotation_policy_detail(request, kind: QuotationPolicyKind):
    return services.quotation_policy_detail(request.auth, kind)


@router.post("quotation-policies/{kind}/preview", response={200: RoutingPreview, **ERRORS})
def preview_quotation_policy(request, kind: QuotationPolicyKind, payload: QuotationPolicyInput):
    return services.preview_quotation_policy(request.auth, kind, payload.model_dump())


@router.put("quotation-policies/{kind}", response={200: QuotationPolicyOut, **ERRORS})
def save_quotation_policy(request, kind: QuotationPolicyKind, payload: QuotationPolicySave):
    return services.save_quotation_policy(request.auth, kind, payload.model_dump())


@router.get("progress", response={200: TodoPage, **ERRORS})
def approval_progress(
    request,
    kind: Literal[
        "PROJECT_INITIATION",
        "TRIAL_FAILURE_CONFIRM",
        "PROJECT_QUOTATION",
        "PROJECT_ACCEPTANCE",
        "PM_MONTH_ATTENDANCE",
    ],
    object_id: PositiveId,
):
    return services.approval_progress(request.auth, kind=kind, object_id=object_id)
