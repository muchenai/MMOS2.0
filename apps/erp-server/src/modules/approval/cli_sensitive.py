"""Session-confirmed approval review decisions and approval governance mutations."""

from datetime import date
from typing import Literal

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja import Schema
from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    IDEMPOTENCY_KEY_SCHEMA,
    derived_uuid,
    facts_digest,
    strict_input_from,
    write_spec,
)
from erp_server.command_contracts import OperationSpec, SensitivePreview
from modules.annotation import services as annotation
from modules.organization.services import lock_structure_mutation

from .models import ApprovalInstance, ApprovalTask
from .quotation_policy_schemas import QuotationPolicyKind, QuotationPolicyOut, QuotationPolicySave
from .routing_schemas import (
    RoutingAssignmentOut,
    RoutingPolicyOut,
    RoutingPolicySave,
    RoutingReassignmentSave,
)
from .use_cases.routing import require_admin, task_assignment_metadata

_PREFIX = "/api/v1/approvals/"

# Core annotation-preflighted approval kinds (kept 100% compatible with existing tests).
CORE_KINDS = {
    "application": ("PROJECT_INITIATION", "project_initiation_request"),
    "quotation": ("PROJECT_QUOTATION", "project_quote"),
    "acceptance": ("PROJECT_ACCEPTANCE", "acceptance_batch"),
}

# Extended approval kinds validated via live ApprovalTask + todo_detail preflight.
EXTENDED_KINDS = {
    "subproject": ("PROJECT_INITIATION", "project_initiation_request"),
    "output-backfill": ("PROJECT_OUTPUT_BACKFILL", "project_output_sync_job"),
    "attendance-month": ("PM_MONTH_ATTENDANCE", "attendance_month_change"),
    "quotation-amendment": ("PROJECT_QUOTATION_AMENDMENT", "quotation_amendment"),
    "contract-renewal": ("HR_CONTRACT_RENEWAL", "contract_renewal"),
    "recruitment-request": ("RECRUITMENT_REQUEST", "recruitment_request"),
}

_UUID_REQUIRED_REVIEW_KINDS = frozenset({"subproject", "attendance-month"})

KINDS = {**CORE_KINDS, **EXTENDED_KINDS}
COMMANDS = {
    f"approval.{kind}.{decision}": (kind, "APPROVE" if decision == "approve" else "RETURN")
    for kind in KINDS
    for decision in ("approve", "return")
}

GOVERNANCE_IDS = frozenset(
    {
        "approval.routing.save",
        "approval.reassignment.save",
        "approval.quotation-policy.save",
    }
)


class ReviewInput(StrictSchema):
    task_id: PositiveId
    version: PositiveId
    reason: str = Field(default="", max_length=1000)


class AcceptanceReviewInput(ReviewInput):
    period_start: date | None = None
    period_end: date | None = None


class InitiationReviewInput(ReviewInput):
    business_changes: dict | None = None
    edit_reason: str = Field(default="", max_length=1000)


def _review_input(kind):
    if kind in {"application", "subproject"}:
        return InitiationReviewInput
    return AcceptanceReviewInput if kind == "acceptance" else ReviewInput


class ReviewResult(Schema):
    task_id: int
    type: str
    status: str
    notification_status: str = "INDEPENDENT"
    effective_actions: list[str] = Field(default_factory=list)


RoutingPolicySaveCliInput = strict_input_from(
    "CliRoutingPolicySaveInput",
    RoutingPolicySave,
    extra_fields={"project_type": (Literal["ORDINARY", "SUBPROJECT"], ...)},
)
RoutingReassignmentSaveCliInput = strict_input_from(
    "CliRoutingReassignmentSaveInput",
    RoutingReassignmentSave,
    extra_fields={"task_id": (PositiveId, ...)},
)
QuotationPolicySaveCliInput = strict_input_from(
    "CliQuotationPolicySaveInput",
    QuotationPolicySave,
    extra_fields={"kind": (QuotationPolicyKind, ...)},
)


def operations():
    reviews = tuple(
        OperationSpec(
            command,
            tuple(command.split(".")),
            command.replace(".", ":"),
            _review_input(kind),
            ReviewResult,
            f"POST {_PREFIX}todos/{{task_id}}/review",
            domain="approval",
            group="approval",
            risk="write",
            idempotency_mode="required",
            idempotency_key_schema=IDEMPOTENCY_KEY_SCHEMA,
            domain_idempotency_parameter=(
                "idempotency_key" if kind in _UUID_REQUIRED_REVIEW_KINDS else None
            ),
            domain_idempotency_mapping=(
                "uuid5(command_id, actor_id, outer_key)"
                if kind in _UUID_REQUIRED_REVIEW_KINDS
                else "identity"
            ),
            confirmation_mode="session",
        )
        for command, (kind, _) in COMMANDS.items()
    )
    governance = (
        write_spec(
            "approval.routing.save",
            "approval:routing:write",
            RoutingPolicySaveCliInput,
            RoutingPolicyOut,
            f"PUT {_PREFIX}project-routing/{{project_type}}",
            domain="approval",
            group="approval",
            title_zh="保存项目审批路由策略",
            confirmation_mode="session",
        ),
        write_spec(
            "approval.reassignment.save",
            "approval:reassign",
            RoutingReassignmentSaveCliInput,
            RoutingAssignmentOut,
            f"POST {_PREFIX}todos/{{task_id}}/reassignment",
            domain="approval",
            group="approval",
            title_zh="改派审批待办候选人",
            confirmation_mode="session",
        ),
        write_spec(
            "approval.quotation-policy.save",
            "approval:quotation-policy:write",
            QuotationPolicySaveCliInput,
            QuotationPolicyOut,
            f"PUT {_PREFIX}quotation-policies/{{kind}}",
            domain="approval",
            group="approval",
            title_zh="保存报价审批策略",
            confirmation_mode="session",
        ),
    )
    return reviews + governance


def _task(command, task_id):
    kind, _ = COMMANDS[command]
    task = get_object_or_404(ApprovalTask.objects.select_related("instance"), pk=task_id)
    expected_type, expected_object = KINDS[kind]
    if task.instance is None:
        raise HttpError(409, "审批待办缺少业务关联")
    if task.instance.approval_type != expected_type:
        raise HttpError(409, "审批真实类型与命令不匹配")
    if expected_object is not None and task.instance.object_type != expected_object:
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


def _preview_governance(actor, command_id, params, *, lock=False):
    from . import services

    if command_id == "approval.routing.save":
        canonical = RoutingPolicySaveCliInput.model_validate(params).model_dump(mode="json")
        current = services.project_routing_detail(actor, canonical["project_type"])
        if current["version"] != canonical["version"]:
            raise HttpError(409, "路由策略版本已变更，请刷新")
        return SensitivePreview(
            canonical,
            {
                "project_type": canonical["project_type"],
                "version": current["version"],
                "facts_digest": facts_digest(current),
            },
            {
                "action": command_id,
                "project_type": canonical["project_type"],
                "enabled": canonical["enabled"],
                "version": current["version"],
                "reason": canonical["reason"],
            },
        )
    if command_id == "approval.reassignment.save":
        canonical = RoutingReassignmentSaveCliInput.model_validate(params).model_dump(mode="json")
        require_admin(actor, "reassign_project_approval")
        if lock:
            lock_structure_mutation()
            ApprovalTask.objects.select_for_update().filter(pk=canonical["task_id"]).first()
        task = get_object_or_404(
            ApprovalTask.objects.select_related("instance"), pk=canonical["task_id"]
        )
        meta = task_assignment_metadata(actor, task)
        if not meta.get("can_reassign"):
            raise PermissionDenied
        if task.status != "PENDING" or meta.get("assignment_version", 0) != canonical["version"]:
            raise HttpError(409, "待办改派版本已变更，请刷新")
        if not canonical["reason"].strip():
            raise HttpError(422, "转派原因不能为空")
        return SensitivePreview(
            canonical,
            {
                "task_id": canonical["task_id"],
                "version": meta.get("assignment_version", 0),
                "facts_digest": facts_digest({"task": _task_facts(task), "meta": meta}),
            },
            {
                "action": command_id,
                "task_id": canonical["task_id"],
                "version": meta.get("assignment_version", 0),
                "reason": canonical["reason"],
            },
        )
    if command_id == "approval.quotation-policy.save":
        canonical = QuotationPolicySaveCliInput.model_validate(params).model_dump(mode="json")
        current = services.quotation_policy_detail(actor, canonical["kind"])
        if current["version"] != canonical["version"]:
            raise HttpError(409, "报价审批策略版本已变更，请刷新")
        return SensitivePreview(
            canonical,
            {
                "kind": canonical["kind"],
                "version": current["version"],
                "facts_digest": facts_digest(current),
            },
            {
                "action": command_id,
                "kind": canonical["kind"],
                "mode": canonical["mode"],
                "version": current["version"],
                "reason": canonical["reason"],
            },
        )
    raise ValueError(f"Unknown governance command: {command_id}")


def preview(actor, command_id, params, *, lock=False):
    from . import services

    if command_id in GOVERNANCE_IDS:
        return _preview_governance(actor, command_id, params, lock=lock)

    kind, decision = COMMANDS[command_id]
    schema = _review_input(kind)
    canonical = schema.model_validate(params).model_dump(mode="json")
    task = _task(command_id, canonical["task_id"])
    if task.status != "PENDING" or task.instance.status != "PENDING":
        raise HttpError(409, "审批待办已更新")
    if task.initiator_id == actor.pk:
        raise PermissionDenied
    if task.round != task.instance.current_round:
        raise HttpError(409, "审批轮次已更新")

    if (
        kind in CORE_KINDS
        or kind == "subproject"
        and (canonical.get("business_changes") or canonical.get("edit_reason"))
    ):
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
        if not services.todo_detail(actor, task.pk, for_cli=True)["can_review"]:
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

    # Extended approval types validate via live todo_detail and structure -> task lock order.
    if decision == "RETURN" and not canonical["reason"].strip():
        raise HttpError(422, "退回原因不能为空")
    if lock:
        lock_structure_mutation()
        ApprovalInstance.objects.select_for_update().get(pk=task.instance_id)
        ApprovalTask.objects.select_for_update().get(pk=task.pk)
    current = _task(command_id, task.pk)
    if _task_facts(current) != _task_facts(task):
        raise HttpError(409, "审批待办已更新")
    detail = services.todo_detail(actor, task.pk, for_cli=True)
    if not detail["can_review"]:
        raise PermissionDenied
    if kind == "subproject":
        app_info = detail.get("application") or {}
        if app_info.get("project_type") != "SUBPROJECT":
            raise HttpError(409, "仅支持子项目立项审批")
    detail_version = _extended_detail_version(kind, detail)
    if detail_version is not None and detail_version != canonical["version"]:
        raise HttpError(409, "业务对象版本已变更，请刷新")
    bindings = {
        "task": _task_facts(current),
        "detail_digest": facts_digest(detail),
        "result_reference": {"task_id": task.pk},
    }
    return SensitivePreview(
        canonical,
        bindings,
        {
            "action": command_id,
            "task_id": task.pk,
            "decision": decision,
            "version": canonical["version"],
            "reason": canonical["reason"],
            "name": detail.get("title", ""),
        },
    )


def _extended_detail_version(kind: str, detail: dict):
    container_key = {
        "subproject": "application",
        "output-backfill": "output_backfill",
        "attendance-month": "attendance_month",
        "quotation-amendment": "quotation_amendment",
        "contract-renewal": "renewal",
        "recruitment-request": "recruitment_request",
    }.get(kind)
    if not container_key:
        return None
    obj = detail.get(container_key)
    if isinstance(obj, dict) and isinstance(obj.get("version"), int):
        return obj["version"]
    return None


def prepare(actor, command_id, params):
    return None


@transaction.atomic
def execute(actor, command_id, params, *, key, prepared):
    from . import services
    from .schemas import TodoReview

    if command_id == "approval.routing.save":
        data = RoutingPolicySaveCliInput.model_validate(params).model_dump(mode="json")
        project_type = data.pop("project_type")
        out = services.save_project_routing(actor, project_type, data)
        return {"project_type": project_type}, out
    if command_id == "approval.reassignment.save":
        data = RoutingReassignmentSaveCliInput.model_validate(params).model_dump(mode="json")
        task_id = data.pop("task_id")
        out = services.save_project_reassignment(actor, task_id, data)
        return {"task_id": task_id}, out
    if command_id == "approval.quotation-policy.save":
        data = QuotationPolicySaveCliInput.model_validate(params).model_dump(mode="json")
        kind = data.pop("kind")
        out = services.save_quotation_policy(actor, kind, data)
        return {"kind": kind}, out

    kind, decision = COMMANDS[command_id]
    payload = {k: value for k, value in params.items() if k != "task_id"} | {"decision": decision}
    if kind in _UUID_REQUIRED_REVIEW_KINDS:
        payload["idempotency_key"] = str(derived_uuid(command_id, actor.pk, key))
    data = TodoReview.model_validate(payload)
    services.review_todo(actor, params["task_id"], data.model_dump())
    reference = {"task_id": params["task_id"]}
    return reference, result(actor, command_id, reference)


def authorize_plan(actor, command_id, canonical_params, bindings, impact):
    from . import services

    if command_id == "approval.routing.save":
        return services.project_routing_detail(actor, canonical_params["project_type"])
    if command_id == "approval.reassignment.save":
        require_admin(actor, "reassign_project_approval")
        task = get_object_or_404(
            ApprovalTask.objects.select_related("instance"), pk=canonical_params["task_id"]
        )
        return task_assignment_metadata(actor, task)
    if command_id == "approval.quotation-policy.save":
        return services.quotation_policy_detail(actor, canonical_params["kind"])
    return result(actor, command_id, bindings["result_reference"])


def result(actor, command_id, reference):
    from . import services

    if command_id == "approval.routing.save":
        return services.project_routing_detail(actor, reference["project_type"])
    if command_id == "approval.reassignment.save":
        require_admin(actor, "reassign_project_approval")
        task = get_object_or_404(
            ApprovalTask.objects.select_related("instance"), pk=reference["task_id"]
        )
        return task_assignment_metadata(actor, task)
    if command_id == "approval.quotation-policy.save":
        return services.quotation_policy_detail(actor, reference["kind"])

    task = _task(command_id, reference["task_id"])
    # Re-evaluate live read authorization even for a completed application with no detail.
    detail = services.todo_detail(actor, task.pk, for_cli=True)
    return {
        "task_id": task.pk,
        "type": detail["type"],
        "status": detail["status"],
        "notification_status": "INDEPENDENT",
        "effective_actions": [],
    }
