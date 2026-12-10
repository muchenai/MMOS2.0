"""Six fixed, Session-confirmed decisions over real domain approval tasks."""

from datetime import date

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from ninja import Schema
from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.command_contracts import OperationSpec, SensitivePreview
from modules.annotation import services as annotation

from .models import ApprovalInstance, ApprovalTask

KINDS = {
    "application": ("PROJECT_INITIATION", "project_initiation_request"),
    "quotation": ("PROJECT_QUOTATION", "project_quote"),
    "acceptance": ("PROJECT_ACCEPTANCE", "acceptance_batch"),
}
COMMANDS = {
    f"approval.{kind}.{decision}": (kind, "APPROVE" if decision == "approve" else "RETURN")
    for kind in KINDS
    for decision in ("approve", "return")
}


class ReviewInput(StrictSchema):
    task_id: PositiveId
    version: PositiveId
    reason: str = Field(default="", max_length=1000)


class AcceptanceReviewInput(ReviewInput):
    period_start: date | None = None
    period_end: date | None = None


class ReviewResult(Schema):
    task_id: int
    type: str
    status: str
    notification_status: str = "INDEPENDENT"
    effective_actions: list[str] = Field(default_factory=list)


def operations():
    return tuple(
        OperationSpec(
            command,
            tuple(command.split(".")),
            command.replace(".", ":"),
            AcceptanceReviewInput if kind == "acceptance" else ReviewInput,
            ReviewResult,
            "POST /api/v1/approvals/todos/{task_id}/review",
            domain="approval",
            group="approval",
            risk="write",
            idempotency_mode="required",
            confirmation_mode="session",
        )
        for command, (kind, _) in COMMANDS.items()
    )


def _task(command, task_id):
    kind, _ = COMMANDS[command]
    task = get_object_or_404(ApprovalTask.objects.select_related("instance"), pk=task_id)
    expected_type, expected_object = KINDS[kind]
    if task.instance is None:
        raise HttpError(409, "审批待办缺少业务关联")
    if (task.instance.approval_type, task.instance.object_type) != (expected_type, expected_object):
        raise HttpError(409, "审批真实类型与命令不匹配")
    return task


def _task_facts(task):
    import hashlib
    import json

    from django.core.serializers.json import DjangoJSONEncoder

    from .models import ProjectApprovalPolicy, QuotationApprovalPolicy

    def evidence_digest(value):
        return hashlib.sha256(
            json.dumps(value, sort_keys=True, cls=DjangoJSONEncoder).encode()
        ).hexdigest()

    # Hash internal policy evidence, which can contain candidate identities.
    return {
        "task_id": task.pk,
        "instance_id": task.instance_id,
        "type": task.instance.approval_type,
        "object_type": task.instance.object_type,
        "object_id": task.instance.object_id,
        "status": task.status,
        "instance_status": task.instance.status,
        "round": task.round,
        "current_round": task.instance.current_round,
        "initiator_id": task.initiator_id,
        "assignment_version": task.assignment_version,
        "routing_version_id": task.routing_version_id,
        "quotation_policy_version_id": task.quotation_policy_version_id,
        "evidence": evidence_digest(
            {
                "snapshot": task.details,
                "assignments": list(
                    task.assignments.order_by("version").values("version", "candidates", "sources")
                ),
                "project_policies": list(ProjectApprovalPolicy.objects.order_by("pk").values()),
                "quotation_policies": list(QuotationApprovalPolicy.objects.order_by("pk").values()),
            }
        ),
    }


def preview(actor, command_id, params, *, lock=False):
    from . import services

    kind, decision = COMMANDS[command_id]
    schema = AcceptanceReviewInput if kind == "acceptance" else ReviewInput
    canonical = schema.model_validate(params).model_dump(mode="json")
    task = _task(command_id, canonical["task_id"])
    if task.status != "PENDING" or task.instance.status != "PENDING":
        raise HttpError(409, "审批待办已更新")
    if task.initiator_id == actor.pk:
        raise PermissionDenied
    if task.round != task.instance.current_round:
        raise HttpError(409, "审批轮次已更新")
    # Domain preflight obtains structure -> parent -> child locks first.
    domain = annotation.cli_approval_preview(
        actor, kind, task.instance.object_id, canonical, decision=decision, lock=lock
    )
    if lock:
        ApprovalInstance.objects.select_for_update().get(pk=task.instance_id)
        ApprovalTask.objects.select_for_update().get(pk=task.pk)
    current = _task(command_id, task.pk)
    if _task_facts(current) != _task_facts(task):
        raise HttpError(409, "审批待办已更新")
    if not services.todo_detail(actor, task.pk)["can_review"]:
        raise PermissionDenied
    bindings = {
        **domain.bindings,
        "task": _task_facts(current),
        "result_reference": {"task_id": task.pk},
    }
    return SensitivePreview(
        canonical,
        bindings,
        {**domain.impact, "action": command_id, "task_id": task.pk, "decision": decision},
    )


def prepare(actor, command_id, params):
    return None


def execute(actor, command_id, params, *, key, prepared):
    from . import services
    from .schemas import TodoReview

    _, decision = COMMANDS[command_id]
    # The technical key is intentionally separate from TodoReview's optional UUID.
    data = TodoReview.model_validate(
        {key: value for key, value in params.items() if key != "task_id"} | {"decision": decision}
    )
    services.review_todo(actor, params["task_id"], data.model_dump())
    reference = {"task_id": params["task_id"]}
    return reference, result(actor, command_id, reference)


def authorize_plan(actor, command_id, canonical_params, bindings, impact):
    return result(actor, command_id, bindings["result_reference"])


def result(actor, command_id, reference):
    from . import services

    task = _task(command_id, reference["task_id"])
    # Re-evaluate live read authorization even for a completed application with no detail.
    detail = services.todo_detail(actor, task.pk)
    return {
        "task_id": task.pk,
        "type": detail["type"],
        "status": detail["status"],
        "notification_status": "INDEPENDENT",
        "effective_actions": [],
    }
