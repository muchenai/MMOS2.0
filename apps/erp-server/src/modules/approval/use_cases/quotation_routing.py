"""Quotation decisions freeze one candidate pool and recheck live authority at review."""

from copy import deepcopy

from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam.models import UserPersonLink
from modules.iam.services import (
    application_has_permission,
    business_permissions_enabled,
    project_has_permission,
)
from modules.organization.services import lock_structure_mutation

from ..models import (
    ApprovalTask,
    ProjectTaskAssignment,
    QuotationApprovalPolicy,
    QuotationApprovalPolicyVersion,
)
from ..routing_schemas import RoutingReassignmentSave, RoutingSources
from .quotation_policies import DEFAULT_MODE, preview_token, validate_kind, verify_preview
from .routing import (
    _assert_finishable,
    _permissions,
    _sources,
    frozen_task_candidate,
    require_admin,
    resolve_candidates,
)


def _quotation_permissions(actor, kind, owner_id, *, assigned=True):
    review = "review_quotation_amendment" if kind == "QUOTATION_AMENDMENT" else "review_quotation"
    quote_allowed = all(
        project_has_permission(actor, "annotation." + op, owner_person_id=owner_id)
        for op in ("view_project", "view_quotation", review)
    )
    if kind != "SUBPROJECT_INITIAL":
        return dict(
            view_application=quote_allowed,
            approve_application=quote_allowed,
            return_application=quote_allowed,
        )
    if business_permissions_enabled():
        app = {
            op: application_has_permission(
                actor, "annotation." + op, owner_person_id=owner_id, assigned=assigned
            )
            for op in ("view_application", "approve_application", "return_application")
        }
    else:
        app = _permissions(actor, owner_id)
    return {key: quote_allowed and allowed for key, allowed in app.items()}


def quotation_candidates(kind, sources, *, initiator_id=None, owner_id=None, assigned=True):
    return resolve_candidates(
        sources,
        initiator_id=initiator_id,
        owner_id=owner_id,
        permissions_resolver=lambda actor, owner: _quotation_permissions(
            actor, kind, owner, assigned=assigned
        ),
    )


@transaction.atomic
def quotation_policy_decision(
    actor, kind, owner_person_id, *, has_bypass=False, for_submission=False
):
    """Call inside the business write transaction so the structure lock spans the write."""
    validate_kind(kind)
    if type(owner_person_id) is not int or owner_person_id <= 0:
        raise HttpError(422, "报价审批决策必须提供业务负责人")
    if for_submission:
        lock_structure_mutation()
    policy = QuotationApprovalPolicy.objects.filter(kind=kind).first()
    version = policy.versions.get(version=policy.version) if policy else None
    mode = version.mode if version else DEFAULT_MODE
    bypass = (
        "apply_quotation_amendment" if kind == "QUOTATION_AMENDMENT" else "bypass_quotation_review"
    )
    direct = bool(
        mode == DEFAULT_MODE
        and has_bypass
        and project_has_permission(actor, "annotation." + bypass, owner_person_id=owner_person_id)
    )
    rows = []
    if version and not direct:
        rows = quotation_candidates(
            kind, version.sources, initiator_id=actor.pk, owner_id=owner_person_id
        )
        if for_submission:
            _assert_finishable(rows)
    elif for_submission and not direct:
        # Legacy authority is checked for viability only; this creates no assignment or grant.
        legacy_rows = quotation_candidates(
            kind,
            {
                "person_ids": list(UserPersonLink.objects.values_list("person_id", flat=True)),
                "departments": [],
            },
            initiator_id=actor.pk,
            owner_id=owner_person_id,
            assigned=False,
        )
        _assert_finishable(legacy_rows)
    return dict(
        kind=kind,
        mode=mode,
        direct=direct,
        policy_version_id=version.pk if version else None,
        candidates=[row for row in rows if row["eligible"]],
    )


@transaction.atomic
def freeze_quotation_routing(task, decision):
    """Persist exactly the earlier decision; never look up the current policy version."""
    validate_kind(decision["kind"])
    if decision["direct"]:
        raise HttpError(409, "免审决策不能创建人工审批任务")
    if not decision["policy_version_id"]:
        return task
    if task.routing_version_id or task.quotation_policy_version_id or task.assignment_version:
        raise HttpError(409, "任务已冻结审批分派")
    version = QuotationApprovalPolicyVersion.objects.select_related("policy").get(
        pk=decision["policy_version_id"]
    )
    if version.policy.kind != decision["kind"] or version.mode != decision["mode"]:
        raise HttpError(409, "报价审批决策与策略版本不符")
    _assert_finishable(decision["candidates"])
    task.quotation_policy_version = version
    task.assignment_version = 1
    task.save(update_fields=["quotation_policy_version", "assignment_version"])
    ProjectTaskAssignment.objects.create(
        task=task,
        version=1,
        candidates=deepcopy(decision["candidates"]),
        sources=deepcopy(version.sources),
        actor_id=task.initiator_id,
        reason="提交时冻结报价审批候选名单",
    )
    return task


def quotation_task_review_allowed(actor, task, *, owner_person_id, decision="APPROVE"):
    if not task or not task.quotation_policy_version_id:
        return True
    if type(owner_person_id) is not int or owner_person_id <= 0:
        return False
    if decision not in ("APPROVE", "APPROVED", "RETURN", "RETURNED"):
        return False
    if not frozen_task_candidate(actor, task):
        return False
    kind = task.quotation_policy_version.policy.kind
    permissions = _quotation_permissions(actor, kind, owner_person_id)
    operation = (
        "approve_application" if decision in ("APPROVE", "APPROVED") else "return_application"
    )
    return permissions["view_application"] and permissions[operation]


def quotation_task_assignment_metadata(actor, task):
    from django.core.exceptions import PermissionDenied

    if not task or not task.quotation_policy_version_id:
        return dict(routing_mode="LEGACY", assignment_version=0, candidates=[], can_reassign=False)
    assignment = task.assignments.filter(version=task.assignment_version).first()
    try:
        require_admin(actor, "reassign_project_approval")
        can_reassign = (
            task.status == "PENDING" and quotation_task_queue_projection(actor, task) is not None
        )
    except PermissionDenied:
        can_reassign = False
    return dict(
        routing_mode="QUOTATION_POLICY",
        assignment_version=task.assignment_version,
        candidates=assignment.candidates if assignment else [],
        can_reassign=can_reassign,
        quotation_policy_kind=task.quotation_policy_version.policy.kind,
        quotation_policy_mode=task.quotation_policy_version.mode,
    )


def _task_owner(task):
    """Only explicit read-only domain model queries; no application internals or writes."""
    from modules.annotation.models import ProjectInitiationRequest, ProjectQuote, QuotationAmendment

    instance = task.instance
    kind = task.quotation_policy_version.policy.kind
    if kind == "ORDINARY_QUOTATION" and (instance.approval_type, instance.object_type) == (
        "PROJECT_QUOTATION",
        "project_quote",
    ):
        quote = get_object_or_404(
            ProjectQuote.objects.values("project_id", "project__pm_id", "source"),
            pk=instance.object_id,
        )
        if not quote["project_id"] or quote["source"] != "ORDINARY":
            raise HttpError(409, "任务报价对象与策略类型不符")
        return quote["project__pm_id"]
    if kind == "SUBPROJECT_INITIAL" and (instance.approval_type, instance.object_type) == (
        "PROJECT_INITIATION",
        "project_initiation_request",
    ):
        app = get_object_or_404(
            ProjectInitiationRequest.objects.values("responsible_pm_id"),
            pk=instance.object_id,
            project_type="SUBPROJECT",
        )
        return app["responsible_pm_id"]
    if kind == "QUOTATION_AMENDMENT" and (instance.approval_type, instance.object_type) == (
        "PROJECT_QUOTATION_AMENDMENT",
        "quotation_amendment",
    ):
        amendment = get_object_or_404(
            QuotationAmendment.objects.values("project__pm_id"), pk=instance.object_id
        )
        return amendment["project__pm_id"]
    raise HttpError(409, "任务对象与报价策略类型不符")


def quotation_task_read_allowed(actor, task, owner_person_id):
    if owner_person_id is None or not all(
        project_has_permission(actor, "annotation." + op, owner_person_id=owner_person_id)
        for op in ("view_project", "view_quotation")
    ):
        return False
    if task.quotation_policy_version.policy.kind != "SUBPROJECT_INITIAL":
        return True
    if business_permissions_enabled():
        return application_has_permission(
            actor,
            "annotation.view_application",
            owner_person_id=owner_person_id,
            assigned=frozen_task_candidate(actor, task),
        )
    return _permissions(actor, owner_person_id)["view_application"]


def quotation_task_queue_projection(actor, task):
    from django.http import Http404

    if not task.instance or task.round != task.instance.current_round:
        return None
    try:
        owner = _task_owner(task)
    except (Http404, HttpError):
        return None
    if not quotation_task_read_allowed(actor, task, owner):
        return None
    return {"owner_person_id": owner}


def _reassignment(actor, task_id, data):
    require_admin(actor, "reassign_project_approval")
    task = get_object_or_404(
        ApprovalTask.objects.select_related("instance", "quotation_policy_version__policy"),
        pk=task_id,
    )
    if (
        not task.quotation_policy_version_id
        or not task.instance_id
        or task.round != task.instance.current_round
        or task.status != "PENDING"
        or task.assignment_version != data["version"]
    ):
        raise HttpError(409, "任务已处理或转派版本已更新")
    owner = _task_owner(task)
    if owner is None:
        raise HttpError(409, "任务缺少有效业务负责人")
    from django.core.exceptions import PermissionDenied

    if not quotation_task_read_allowed(actor, task, owner):
        raise PermissionDenied
    sources = _sources(data)
    rows = quotation_candidates(
        task.quotation_policy_version.policy.kind,
        sources,
        initiator_id=task.initiator_id,
        owner_id=owner,
    )
    _assert_finishable(rows)
    if not data["reason"].strip():
        raise HttpError(422, "转派原因必须为1至1000字")
    return task, dict(
        task_id=task_id,
        version=data["version"],
        sources=sources,
        candidates=rows,
        kind=task.quotation_policy_version.policy.kind,
        owner_person_id=owner,
        reason=data["reason"].strip(),
    )


def preview_quotation_reassignment(actor, task_id, data):
    data = RoutingSources.model_validate(data).model_dump()
    _, payload = _reassignment(actor, task_id, data)
    return {"candidates": payload["candidates"], "preview_token": preview_token(payload)}


@transaction.atomic
def save_quotation_reassignment(actor, task_id, data):
    lock_structure_mutation()
    data = RoutingReassignmentSave.model_validate(data).model_dump()
    task, payload = _reassignment(actor, task_id, data)
    # Serialize against the domain's review transaction as well as authorization changes.
    task = ApprovalTask.objects.select_for_update().get(pk=task.pk)
    if (
        task.status != "PENDING"
        or task.assignment_version != data["version"]
        or not task.instance_id
        or task.round != task.instance.current_round
    ):
        raise HttpError(409, "任务已处理或转派版本已更新")
    verify_preview(data["preview_token"], payload)
    before = task.assignments.get(version=task.assignment_version).candidates
    task.assignment_version += 1
    task.save(update_fields=["assignment_version"])
    ProjectTaskAssignment.objects.create(
        task=task,
        version=task.assignment_version,
        actor=actor,
        reason=payload["reason"],
        sources=payload["sources"],
        candidates=[row for row in payload["candidates"] if row["eligible"]],
    )
    record_business_operation(
        actor=actor,
        action="approval.task_reassigned",
        object_type="approval_task",
        object_id=task.pk,
        before={"candidates": before},
        after={"candidates": payload["candidates"], "version": task.assignment_version},
        reason=payload["reason"],
    )
    return quotation_task_assignment_metadata(actor, task)
