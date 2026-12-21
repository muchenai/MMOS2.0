"""Explicit safe projections for all approval task variants and governance reads."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    EmptyInput,
    OffsetPageInput,
    SearchPageInput,
    paged_output,
    read_spec,
    strict_input_from,
    with_pagination,
)
from erp_server.command_contracts import OperationSpec
from modules.annotation.types import CliAcceptanceOut, CliApplicationOut, CliQuotationOut

from .api import PendingInboxPage, ProjectManagerTodoPage, TodoCountSummary
from .quotation_policy_schemas import (
    QuotationPolicyInput,
    QuotationPolicyKind,
    QuotationPolicyOut,
    QuotationPolicyPage,
)
from .routing_schemas import (
    RoutingOptionPage,
    RoutingPolicyInput,
    RoutingPolicyOut,
    RoutingPolicyPage,
    RoutingPreview,
    RoutingSources,
    RoutingTaskPage,
)

_PREFIX = "/api/v1/approvals/"


class TodoListInput(StrictSchema):
    tab: Literal["PENDING", "HANDLED", "INITIATED", "TEAM_HANDLED"] = "PENDING"
    search: str = Field(default="", max_length=200)
    task_type: str = Field(default="", max_length=64)
    handler: str = Field(default="", max_length=100)
    initiator: str = Field(default="", max_length=100)
    result: str = Field(default="", max_length=32)
    date_from: date | None = None
    date_to: date | None = None
    offset: Annotated[int, Field(ge=0, le=100000)] = 0
    limit: Annotated[int, Field(ge=1, le=100)] = 50


class ProgressInput(StrictSchema):
    kind: Literal[
        "PROJECT_INITIATION",
        "TRIAL_FAILURE_CONFIRM",
        "PROJECT_QUOTATION",
        "PROJECT_ACCEPTANCE",
        "PM_MONTH_ATTENDANCE",
    ]
    object_id: PositiveId


class TodoGetInput(StrictSchema):
    id: PositiveId


class PmTodosInput(OffsetPageInput):
    pm_id: PositiveId | None = None


class RoutingOptionsInput(SearchPageInput):
    kind: Literal["person", "department"] = "person"


class RoutingTasksInput(SearchPageInput):
    task_type: Literal["", "project_initiation_request", "project_quote", "quotation_amendment"] = (
        ""
    )


class RoutingProjectTypeInput(StrictSchema):
    project_type: Literal["ORDINARY", "SUBPROJECT"]


class QuotationPolicyKindInput(StrictSchema):
    kind: QuotationPolicyKind


RoutingPolicyPreviewCliInput = strict_input_from(
    "CliRoutingPolicyPreviewInput",
    RoutingPolicyInput,
    extra_fields={"project_type": (Literal["ORDINARY", "SUBPROJECT"], ...)},
)
RoutingReassignmentPreviewCliInput = strict_input_from(
    "CliRoutingReassignmentPreviewInput",
    RoutingSources,
    extra_fields={"task_id": (PositiveId, ...)},
)
QuotationPolicyPreviewCliInput = strict_input_from(
    "CliQuotationPolicyPreviewInput",
    QuotationPolicyInput,
    extra_fields={"kind": (QuotationPolicyKind, ...)},
)


class CliTodo(Schema):
    assignee_scope_mode: str = ""
    current_node_name: str = ""
    handled_by_name: str = ""
    handled_by_department: str = ""
    handled_channel: str = ""
    pending_departments: list[str] = Field(default_factory=list)
    pending_candidates: list[str] = Field(default_factory=list)
    submitted_by_name: str = ""
    history_only: bool = False
    work_item_id: int | None = None
    decision_reason: str = ""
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
    attendance_month_change_id: int | None = None
    renewal_id: int | None = None
    recruitment_request_id: int | None = None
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


class CliProgressPage(Schema):
    count: int
    items: list[CliTodo]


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
    attendance_month_change: CliAttendanceMonth | None = None
    output_request: CliOutputJob | None = None
    amendment: CliAmendment | None = None
    renewal: dict | None = None
    recruitment_request: dict | None = None
    training: dict | None = None


def cli_operations():
    from .cli_sensitive import operations

    return (
        *operations(),
        read_spec(
            "approval.progress",
            "approval:read",
            ProgressInput,
            CliProgressPage,
            f"GET {_PREFIX}progress",
            domain="approval",
            group="approval",
            title_zh="查看审批进度",
        ),
        OperationSpec(
            "approval.list",
            ("approval", "list"),
            "approval:read",
            TodoListInput,
            CliTodoPage,
            f"GET {_PREFIX}todos",
            domain="approval",
            group="approval",
            pagination_mode="offset",
        ),
        OperationSpec(
            "approval.count",
            ("approval", "count"),
            "approval:read",
            EmptyInput,
            CliTodoCount,
            f"GET {_PREFIX}todos/count",
            domain="approval",
            group="approval",
        ),
        OperationSpec(
            "approval.get",
            ("approval", "get"),
            "approval:read",
            TodoGetInput,
            CliTodoDetail,
            f"GET {_PREFIX}todos/{{task_id}}",
            domain="approval",
            group="approval",
        ),
        read_spec(
            "approval.pending-inbox",
            "approval:read",
            OffsetPageInput,
            paged_output(PendingInboxPage),
            f"GET {_PREFIX}pending-inbox",
            domain="approval",
            group="approval",
            title_zh="待处理审批与工作项收件箱",
        ),
        read_spec(
            "approval.count-summary",
            "approval:read",
            EmptyInput,
            TodoCountSummary,
            f"GET {_PREFIX}todos/count-summary",
            domain="approval",
            group="approval",
            title_zh="待办分类数量汇总",
        ),
        read_spec(
            "approval.pm-todos",
            "approval:read",
            PmTodosInput,
            paged_output(ProjectManagerTodoPage),
            f"GET {_PREFIX}project-manager-todos",
            domain="approval",
            group="approval",
            title_zh="项目经理视角待办列表",
        ),
        read_spec(
            "approval.routing.list",
            "approval:routing:read",
            EmptyInput,
            RoutingPolicyPage,
            f"GET {_PREFIX}project-routing",
            domain="approval",
            group="approval",
            title_zh="项目审批路由策略列表",
        ),
        read_spec(
            "approval.routing.options",
            "approval:routing:read",
            RoutingOptionsInput,
            paged_output(RoutingOptionPage),
            f"GET {_PREFIX}project-routing/options",
            domain="approval",
            group="approval",
            title_zh="审批路由人员与部门选项",
        ),
        read_spec(
            "approval.routing.tasks",
            "approval:routing:read",
            RoutingTasksInput,
            paged_output(RoutingTaskPage),
            f"GET {_PREFIX}project-routing-tasks",
            domain="approval",
            group="approval",
            title_zh="可改派审批任务列表",
        ),
        read_spec(
            "approval.routing.get",
            "approval:routing:read",
            RoutingProjectTypeInput,
            RoutingPolicyOut,
            f"GET {_PREFIX}project-routing/{{project_type}}",
            domain="approval",
            group="approval",
            title_zh="项目审批路由策略详情",
        ),
        read_spec(
            "approval.routing.preview",
            "approval:routing:read",
            RoutingPolicyPreviewCliInput,
            RoutingPreview,
            f"POST {_PREFIX}project-routing/{{project_type}}/preview",
            domain="approval",
            group="approval",
            title_zh="预览项目审批路由候选人",
        ),
        read_spec(
            "approval.reassignment.preview",
            "approval:routing:read",
            RoutingReassignmentPreviewCliInput,
            RoutingPreview,
            f"POST {_PREFIX}todos/{{task_id}}/reassignment/preview",
            domain="approval",
            group="approval",
            title_zh="预览审批待办改派候选人",
        ),
        read_spec(
            "approval.quotation-policy.list",
            "approval:quotation-policy:read",
            EmptyInput,
            QuotationPolicyPage,
            f"GET {_PREFIX}quotation-policies",
            domain="approval",
            group="approval",
            title_zh="报价审批策略列表",
        ),
        read_spec(
            "approval.quotation-policy.get",
            "approval:quotation-policy:read",
            QuotationPolicyKindInput,
            QuotationPolicyOut,
            f"GET {_PREFIX}quotation-policies/{{kind}}",
            domain="approval",
            group="approval",
            title_zh="报价审批策略详情",
        ),
        read_spec(
            "approval.quotation-policy.preview",
            "approval:quotation-policy:read",
            QuotationPolicyPreviewCliInput,
            RoutingPreview,
            f"POST {_PREFIX}quotation-policies/{{kind}}/preview",
            domain="approval",
            group="approval",
            title_zh="预览报价审批策略候选人",
        ),
    )


def cli_read(actor, command_id, params):
    from . import services

    if command_id == "approval.progress":
        return services.approval_progress(actor, **params)
    if command_id == "approval.count":
        return services.todo_count(actor)
    if command_id == "approval.count-summary":
        return services.todo_count_summary(actor)
    if command_id == "approval.pending-inbox":
        return with_pagination(services.pending_inbox(actor, **params), params)
    if command_id == "approval.pm-todos":
        return with_pagination(services.project_manager_todos(actor, **params), params)
    if command_id == "approval.get":
        data = services.todo_detail(actor, params["id"], for_cli=True)
        if data["type"] == "PROJECT_SUBPROJECT":
            summary = CliTodo.model_validate(data).model_dump()
            if data["can_review"] and data.get("application") is not None:
                summary["application"] = CliApplicationOut.model_validate(
                    data["application"]
                ).model_dump()
            return summary
        known = {
            "PROJECT_INITIATION",
            "PROJECT_QUOTATION",
            "PROJECT_ACCEPTANCE",
            "PROJECT_QUOTATION_AMENDMENT",
            "PROJECT_OUTPUT_BACKFILL",
            "PM_MONTH_ATTENDANCE",
            "HR_CONTRACT_RENEWAL",
            "RECRUITMENT_REQUEST",
            "HR_PROJECT_TRAINING",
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
    if command_id == "approval.routing.list":
        return services.project_routing_list(actor)
    if command_id == "approval.routing.options":
        return with_pagination(services.project_routing_options(actor, **params), params)
    if command_id == "approval.routing.tasks":
        return with_pagination(services.reassignable_project_tasks(actor, **params), params)
    if command_id == "approval.routing.get":
        return services.project_routing_detail(actor, params["project_type"])
    if command_id == "approval.routing.preview":
        body = {k: v for k, v in params.items() if k != "project_type"}
        return services.preview_project_routing(actor, params["project_type"], body)
    if command_id == "approval.reassignment.preview":
        body = {k: v for k, v in params.items() if k != "task_id"}
        return services.preview_project_reassignment(actor, params["task_id"], body)
    if command_id == "approval.quotation-policy.list":
        return services.quotation_policy_list(actor)
    if command_id == "approval.quotation-policy.get":
        return services.quotation_policy_detail(actor, params["kind"])
    if command_id == "approval.quotation-policy.preview":
        body = {k: v for k, v in params.items() if k != "kind"}
        return services.preview_quotation_policy(actor, params["kind"], body)
    raise ValueError("Unknown CLI approval operation")
