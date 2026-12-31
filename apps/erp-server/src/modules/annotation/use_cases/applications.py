import hashlib
import json
from functools import partial

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.approval import services as approval_services
from modules.audit.services import record_business_operation
from modules.hr.models import Person
from modules.iam.services import (
    active_person_id,
    attach_user_names,
    business_has_permission,
    business_permission_scope,
    business_permissions_enabled,
    project_direct_eligibility,
    project_has_permission,
    project_permission_scope,
    project_reviewer_candidates,
    project_reviewer_eligible,
    require_business_permission,
    user_display_names,
)
from modules.organization.services import lock_structure_mutation

from ..decisions import ActionDecision
from ..flow_revision import (
    editable_application_states,
    new_flow_revision,
    ordinary_review_required,
    unified_initiation_enabled,
)
from ..models import Customer, ProjectInitiationRequest, ProjectRequirement
from ..project_roles import MULTI_ROLES, role_ids, snapshot_projection
from ..schemas import (
    ApplicationAction,
    ApplicationReview,
    ApplicationUpdate,
    ApplicationWithdraw,
    PmoApplicationCreate,
    RequirementClaim,
)
from .application_people import eligible_people, role_snapshots
from .creation import create_project_from_application
from .pmo_initiation import pmo_initiation_allowed, require_pmo_initiator, selected_pm
from .project_group_events import capture_group_submission, emit_ordinary_group_event
from .project_names import validate_project_name
from .project_read_authorization import ProjectReadAuthorization
from .requirement_lifecycle import deadline_reached, expire_locked
from .subproject_fields import fields_complete as subproject_fields_complete
from .subproject_fields import quote_confirmed


def _read_task(application, authorization=None):
    if authorization is None:
        return approval_services.current_project_task(application.pk)
    if application.pk not in authorization.application_tasks:
        authorization.application_tasks[application.pk] = approval_services.current_project_task(
            application.pk
        )
    return authorization.application_tasks[application.pk]


def _read_candidate(actor, task, authorization=None):
    if task and task.quotation_policy_version_id:
        if authorization and task.pk in authorization.quotation_task_access:
            access = authorization.quotation_task_access[task.pk]
            return access["approve"] or access["returnable"]
        return approval_services.quotation_task_review_allowed(
            actor, task, owner_person_id=task.details.get("snapshot", {}).get("pm_id")
        ) or approval_services.quotation_task_review_allowed(
            actor,
            task,
            owner_person_id=task.details.get("snapshot", {}).get("pm_id"),
            decision="RETURN",
        )
    if not task or not task.routing_version_id:
        return False
    if authorization is None:
        return approval_services.project_task_candidate(actor, task)
    if task.pk not in authorization.application_candidates:
        authorization.application_candidates[task.pk] = approval_services.project_task_candidate(
            actor,
            task,
            subject=authorization.routing_subject,
            candidates=authorization.routing_assignments.get(task.pk),
        )
    return authorization.application_candidates[task.pk]


def application_operation(actor, application, operation, *, authorization=None):
    granular = authorization.granular if authorization else business_permissions_enabled()
    if not granular:
        return True
    from modules.iam.services import application_authorization, application_scope_allows

    context = (
        authorization.application_context if authorization else application_authorization(actor)
    )
    uses_assigned = any(
        item["scope"] == "assigned"
        for row in context["operations"].values()
        for effect in ("allows", "denies")
        for item in row.get(effect, [])
    )
    task = _read_task(application, authorization) if uses_assigned else None
    assigned = bool(
        task and task.status == "PENDING" and _read_candidate(actor, task, authorization)
    )
    if not application_scope_allows(
        context,
        "annotation.view_application",
        owner_person_id=application.responsible_pm_id,
        assigned=assigned,
    ):
        return False
    if operation in {"view_application", "approve_application", "return_application"}:
        return application_scope_allows(
            context,
            "annotation." + operation,
            owner_person_id=application.responsible_pm_id,
            assigned=assigned,
        )
    permitted = authorization.has_permission if authorization else business_has_permission
    return permitted(
        actor, "annotation." + operation, owner_person_id=application.responsible_pm_id
    )


def require_application_operation(actor, application, operation):
    if not application_operation(actor, application, operation):
        raise PermissionDenied


def application_review_decision(actor, application, operation, *, authorization=None):
    """Current review qualification, with remaining command checks left to the write path.

    Keep the existing evaluation order and request-local authorization snapshot. Approval
    services return combined booleans, so a qualification refusal cannot identify an
    expired grant, an explicit deny, or a missing frozen candidate on its own.
    """
    if ordinary_review_required(application) and application.actor_id == actor.pk:
        return ActionDecision(False, ("approval.self_review_forbidden",))
    pending_checks = (
        "business.application_state",
        "approval.task_state_and_round",
        "concurrency.application_version",
        "input.review_payload",
        "business.submission_snapshot",
    )
    if operation == "approve_application":
        pending_checks += ("business.project_construction",)
    if application.project_type == "SUBPROJECT":
        pending_checks += ("concurrency.review_idempotency",)
    task = _read_task(application, authorization)
    if task and task.quotation_policy_version_id:
        if authorization and task.pk in authorization.quotation_task_access:
            access = authorization.quotation_task_access[task.pk]
            allowed = (
                access["read"]
                and access["approve" if operation == "approve_application" else "returnable"]
            )
            return (
                ActionDecision(True, pending_checks=pending_checks)
                if allowed
                else ActionDecision(False, ("approval.quotation_composite_not_allowed",))
            )
        if not approval_services.quotation_task_review_allowed(
            actor,
            task,
            owner_person_id=application.responsible_pm_id,
            decision="APPROVE" if operation == "approve_application" else "RETURN",
        ):
            return ActionDecision(False, ("approval.quotation_composite_not_allowed",))
        if not application_operation(actor, application, operation, authorization=authorization):
            return ActionDecision(False, ("permission.application_operation_not_allowed",))
        return ActionDecision(True, pending_checks=pending_checks)
    qualification = (
        (
            _read_candidate(actor, task, authorization)
            if authorization and authorization.granular
            else approval_services.project_task_review_allowed(actor, task, operation)
        )
        if task and task.routing_version_id
        else authorization.reviewer_eligible
        if authorization
        else project_reviewer_eligible(actor)
    )
    quote_allowed = True
    if application.details.get("quotation_composite"):
        if not task:
            return ActionDecision(False, ("approval.quotation_composite_not_allowed",))
        if authorization and task.pk in authorization.quotation_task_access:
            access = authorization.quotation_task_access[task.pk]
            quote_allowed = (
                access["read"]
                and access["approve" if operation == "approve_application" else "returnable"]
            )
        else:
            quote_allowed = approval_services.quotation_task_review_allowed(
                actor,
                task,
                owner_person_id=application.responsible_pm_id,
                decision="APPROVE" if operation == "approve_application" else "RETURN",
            )
        permitted = authorization.has_permission if authorization else project_has_permission
        quote_allowed = quote_allowed and all(
            permitted(actor, "annotation." + code, owner_person_id=application.responsible_pm_id)
            for code in ("view_project", "view_quotation", "review_quotation")
        )
    if not quote_allowed:
        return ActionDecision(False, ("approval.quotation_composite_not_allowed",))
    if application.actor_id == actor.pk:
        return ActionDecision(False, ("approval.self_review_forbidden",))
    if not qualification:
        return ActionDecision(False, ("approval.review_qualification_not_met",))
    if not application_operation(actor, application, operation, authorization=authorization):
        return ActionDecision(False, ("permission.application_operation_not_allowed",))
    return ActionDecision(True, pending_checks=pending_checks)


def application_review_allowed(actor, application, operation, *, authorization=None):
    return application_review_decision(
        actor, application, operation, authorization=authorization
    ).allowed


def application_fields_complete(application):
    if application.project_type == "SUBPROJECT":
        quote = application.quotation or {}
        from decimal import Decimal, InvalidOperation

        try:
            positive = Decimal(str(quote.get("unit_price") or "0")) > 0
        except InvalidOperation:
            positive = False
        return bool(
            application.responsible_pm_id
            and str(application.snapshot.get("project_name") or "").strip()
            and (
                (application.flow_revision >= 7 and application.quotation is None)
                or quote.get("pricing_method")
                and positive
            )
            and subproject_fields_complete(application)
            and (
                application.flow_revision >= 7
                and application.quotation is None
                or quote_confirmed(application)
            )
        )
    return bool(application.responsible_pm_id) and all(
        application.snapshot.get(field) and str(application.snapshot[field]).strip()
        for field in ("project_name", "customer_id", "task_type", "start_date")
    )


def eligible_approvers():
    """One fresh reviewer snapshot, reused only within the calling service request."""
    return project_reviewer_candidates()


def has_approver(application, *, candidates=None, routing_configured=True):
    try:
        version, rows = (
            approval_services.routing_for_submission(application)
            if routing_configured
            else (None, [])
        )
    except HttpError:
        return False
    if version:
        return bool(rows)
    if candidates is None:
        candidates = eligible_approvers()

    def in_scope(scope, person_id):
        own = person_id is not None and person_id == application.responsible_pm_id
        return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own

    return any(
        user_id != application.actor_id
        and in_scope(view, person_id)
        and in_scope(approve, person_id)
        for user_id, person_id, view, approve in candidates
    )


def _pm_person(actor):
    person_id = active_person_id(actor)
    if business_permissions_enabled():
        require_business_permission(
            actor, "annotation.claim_requirement", owner_person_id=person_id
        )
        require_business_permission(actor, "annotation.view_application", owner_person_id=person_id)
        if not any(
            business_has_permission(actor, "annotation." + code)
            for code in ("view_available_requirements", "view_all_requirements")
        ):
            raise PermissionDenied
    elif not project_has_permission(actor, "annotation.view_project", owner_person_id=person_id):
        raise PermissionDenied
    if not person_id:
        raise PermissionDenied
    return get_object_or_404(Person, pk=person_id, status="ACTIVE", person_type="INTERNAL")


def _customer_snapshot_response(value):
    """Keep retired free-text fields in storage, omit them from normal responses."""
    if isinstance(value, dict):
        return {
            key: _customer_snapshot_response(item)
            for key, item in value.items()
            if key != "customer_manager"
        }
    if isinstance(value, list):
        return [_customer_snapshot_response(item) for item in value]
    return value


def _application_result(
    application,
    actor,
    *,
    names=None,
    approvers=None,
    authorization=None,
    tasks=None,
    role_people=None,
):
    # Write callers acquire their locks and authorize independently before this
    # response. Only the post-mutation read shares this fresh snapshot.
    authorization = authorization or ProjectReadAuthorization(actor)
    if tasks is not None:
        authorization.application_tasks.update({application.pk: tasks.get(application.pk)})
    operation = partial(application_operation, authorization=authorization)
    review_allowed = partial(application_review_allowed, authorization=authorization)
    granular = authorization.granular
    own = application.actor_id == actor.pk
    child = application.project_type == "SUBPROJECT"
    quote_read = (
        (not child and not application.initiation_source)
        or application.flow_revision < 7
        and not application.details.get("quotation_policy_flow")
        or authorization.has_permission(
            actor, "annotation.view_quotation", owner_person_id=application.responsible_pm_id
        )
    )
    pmo_entry = application.details.get("initiation_entry") == "PMO"
    pmo_allowed = pmo_initiation_allowed(actor, authorization=authorization)
    editable = (
        own
        and not (application.status == "WITHDRAWN" and application.details.get("force_withdrawn"))
        and (
            application.status in editable_application_states(application)
            or child
            and application.status == "WITHDRAWN"
        )
    )
    if child:
        from ..subproject_queries import subproject_parent_allowed

        editable = (
            editable
            and (application.flow_revision >= 7 or pmo_allowed and pmo_entry)
            and subproject_parent_allowed(
                application.parent,
                person_id=authorization.person_id,
                pmo_entry=pmo_entry and pmo_allowed,
            )
            and all(
                authorization.has_permission(
                    actor, "annotation." + code, owner_person_id=application.responsible_pm_id
                )
                for code in (
                    ("view_project", "view_quotation", "change_quotation")
                    if application.flow_revision < 7 or application.quotation is not None
                    else ("view_project",)
                )
            )
            and authorization.has_permission(
                actor, "annotation.create_subproject", owner_person_id=application.responsible_pm_id
            )
        )
    if pmo_entry:
        editable = editable and pmo_allowed
    direct = (
        own
        and not ordinary_review_required(application)
        and (
            pmo_allowed
            or not child
            and "initiation_entry" not in application.details
            and bool(authorization.direct_eligibility)
        )
    )
    if child:
        direct = (
            direct
            and pmo_entry
            and authorization.has_permission(
                actor, "annotation.create_subproject", owner_person_id=application.responsible_pm_id
            )
        )
    task = (
        tasks.get(application.pk) if tasks is not None else _read_task(application, authorization)
    )
    reviewable = (
        application.status == "SUBMITTED"
        and not application.project_id
        and (not granular or task and task.status == "PENDING")
    )
    approve = bool(reviewable and review_allowed(actor, application, "approve_application"))
    returnable = bool(reviewable and review_allowed(actor, application, "return_application"))
    complete = (
        application_fields_complete(application)
        if child or granular or pmo_entry or ordinary_review_required(application)
        else True
    )
    # Unified submission validates the newly entered fields in the same transaction.
    # The saved draft may still be incomplete when the form opens.
    can_complete_on_submit = application.flow_revision == 7 and (
        bool(application.initiation_source) or unified_initiation_enabled()
    )
    can_submit = (
        not pmo_entry
        and (
            not pmo_allowed
            or ordinary_review_required(application)
            or child
            and application.flow_revision >= 7
        )
        and editable
        and operation(actor, application, "submit_application")
        and (complete or can_complete_on_submit)
    )
    if (granular or child or ordinary_review_required(application)) and can_submit:
        if authorization.routing_types is None:
            authorization.routing_types = approval_services.configured_project_routing_types()
        can_submit = has_approver(
            application,
            candidates=approvers,
            routing_configured=application.project_type in authorization.routing_types,
        )
    if child and application.flow_revision < 7:
        if authorization.quotation_policies is None:
            authorization.quotation_policies = approval_services.quotation_policy_projection(actor)
        policy = approval_services.quotation_policy_capability(
            authorization.quotation_policies,
            "SUBPROJECT_INITIAL",
            application.responsible_pm_id,
            has_bypass=authorization.has_permission(
                actor,
                "annotation.bypass_quotation_review",
                owner_person_id=application.responsible_pm_id,
            ),
        )
        direct = direct and policy["direct"]
        can_submit = bool(
            editable
            and complete
            and not direct
            and not policy.get("blocked_reason")
            and operation(actor, application, "submit_application")
        )
    from .unified_initiation import initiation_projection

    return {
        **initiation_projection(
            application,
            actor,
            reviewable=approve or returnable,
            quote_read=quote_read,
            listing=tasks is not None,
        ),
        "quotation_policy": {
            key: value
            for key, value in application.details["quotation_policy"].items()
            if key != "candidates"
        }
        if application.details.get("quotation_policy")
        else None,
        "submission_policy": (policy | {"direct": bool(direct)})
        if child and application.flow_revision < 7
        else None,
        **approval_services.task_assignment_metadata(
            actor,
            task,
            authorization={
                "routing_assignments": authorization.routing_assignments,
                "scopes": authorization.scopes,
                "quotation_task_access": authorization.quotation_task_access,
            },
        ),
        "can_view_parent_project": bool(
            application.parent_id
            and authorization.has_permission(
                actor, "annotation.view_project", owner_person_id=application.parent.pm_id
            )
        ),
        "can_view_project": bool(
            application.project_id
            and authorization.has_permission(
                actor, "annotation.view_project", owner_person_id=application.project.pm_id
            )
        ),
        "requires_business_fields": bool(
            child and application.details.get("ordinary_fields_required")
        ),
        "requires_quotation_confirmation": bool(child and not quote_confirmed(application)),
        "quotation_customer_id": application.details.get("quotation_customer_id")
        if child
        else None,
        "initiation_entry": "PMO" if pmo_entry else "PM",
        "initiator_id": application.actor_id,
        "initiator_name": application.snapshot.get("initiator_name")
        or (names if names is not None else user_display_names([application.actor_id])).get(
            application.actor_id, ""
        ),
        "can_assign_pm": bool(
            (pmo_entry or child and application.flow_revision < 7) and editable and pmo_allowed
        ),
        "can_edit": editable and operation(actor, application, "edit_application"),
        "can_withdraw": own
        and application.status in {"EDITING", "RETURNED", "SUBMITTED"}
        and operation(actor, application, "withdraw_application"),
        "can_force_withdraw": not own
        and application.status in {"EDITING", "RETURNED", "SUBMITTED"}
        and (
            operation(actor, application, "force_withdraw_application")
            if granular
            else authorization.has_permission(actor, "annotation.manage_all_projects")
        ),
        "can_submit": can_submit,
        "can_approve": approve,
        "can_return": returnable,
        "can_review": approve or returnable,
        "can_direct_initiate": direct
        and editable
        and (complete or can_complete_on_submit)
        and operation(actor, application, "direct_create_project"),
        "can_convert_to_direct": direct
        and not application.details.get("quotation_composite")
        and application.status == "SUBMITTED"
        and complete
        and operation(actor, application, "direct_create_project"),
        "todo_id": task.pk if task else None,
        "initiation_method": application.details.get("initiation", {}).get("method"),
        "initiation": _customer_snapshot_response(application.details.get("initiation")),
        "review_history": attach_user_names(
            [dict(row) for row in application.details.get("review_history", [])],
            id_field="reviewer_id",
            name_field="reviewer_name",
            names=names,
        ),
        "id": application.pk,
        "entry_source": application.details.get("entry_source") if child else None,
        "entry_parent_id": application.details.get("entry_parent_id") if child else None,
        "project_type": application.project_type,
        "parent_id": application.parent_id,
        "parent_name": application.parent.project_name if child and application.parent_id else None,
        "parent_version": application.parent_version,
        "inheritance_snapshot": _customer_snapshot_response(application.inheritance_snapshot)
        if own
        else {
            "snapshot": {
                key: application.inheritance_snapshot.get("snapshot", {}).get(key)
                for key in ("security_level", "risk_level", "main_project_name")
            }
        }
        if child and (approve or returnable)
        else {},
        "quotation": application.quotation if quote_read else None,
        "can_view_quotation": quote_read,
        "withdrawal_history": application.details.get("withdrawal_history", []),
        "approval_event_id": application.details.get("approval_event_id"),
        "confirmed_quote_id": application.details.get("confirmed_quote_id"),
        "flow_revision": application.flow_revision,
        "requirement_id": application.requirement_id or application.source_requirement_id,
        "responsible_pm_id": application.responsible_pm_id,
        "status": application.status,
        "version": application.version,
        "snapshot": {
            **snapshot_projection(
                {
                    key: value
                    for key, value in application.snapshot.items()
                    if key != "customer_manager"
                },
                people=role_people,
            ),
            "pm_name": application.snapshot.get("pm_name") or application.responsible_pm.name,
        },
        "project_id": application.project_id,
        "project_code": application.project.project_code if application.project_id else None,
        "project_status": application.project.status if application.project_id else None,
        "review": application.details.get("last_review"),
        "created_at": application.created_at,
        "updated_at": application.updated_at,
    }


@transaction.atomic
def claim_requirement(actor, requirement_id, data):
    lock_structure_mutation()
    person = _pm_person(actor)
    payload = validated(RequirementClaim, data)
    return _requirement_application(actor, requirement_id, payload, person)


@transaction.atomic
def create_pmo_application(actor, data):
    from .catalog import visible_available_requirements

    lock_structure_mutation()
    require_pmo_initiator(actor)
    payload = validated(PmoApplicationCreate, data)
    if (
        new_flow_revision() >= 7
        and not unified_initiation_enabled()
        and not ProjectInitiationRequest.objects.filter(
            actor=actor, idempotency_key=payload["idempotency_key"], flow_revision__lt=7
        ).exists()
    ):
        raise PermissionDenied
    person = selected_pm(payload["pm_id"])
    # Validate source visibility even on replay; an existing draft is no longer AVAILABLE.
    visible_available_requirements(actor)
    return _requirement_application(actor, payload["requirement_id"], payload, person, pmo=True)


def _requirement_application(actor, requirement_id, payload, person, *, pmo=False):
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    existing = ProjectInitiationRequest.objects.filter(
        actor=actor, idempotency_key=payload["idempotency_key"]
    ).first()
    if existing:
        require_application_operation(
            actor, existing, "edit_application" if pmo else "claim_requirement"
        )
        if (existing.details.get("initiation_entry") == "PMO") != pmo:
            raise HttpError(409, "幂等键已用于不同立项入口")
        if existing.request_hash and existing.request_hash != fingerprint:
            raise HttpError(409, "幂等键已用于不同立项内容")
        if existing.requirement_id != requirement_id:
            raise HttpError(409, "幂等键已用于其他承接申请")
        return _application_result(existing, actor)

    requirement = get_object_or_404(
        ProjectRequirement.objects.select_for_update(), pk=requirement_id, is_legacy=False
    )
    if requirement.status != "AVAILABLE" or deadline_reached(requirement):
        raise HttpError(409, "需求当前不可承接")
    if requirement.version != payload["version"]:
        raise HttpError(409, "需求已更新，请刷新后重试")
    snapshot = {
        field: getattr(requirement, field)
        for field in (
            "id",
            "name",
            "customer_id",
            "business_type",
            "pricing_method",
            "confidentiality_level",
            "business_tags",
            "domain_knowledge",
            "languages",
            "tool_capabilities",
            "rule_document_url",
            "claim_deadline",
            "expires_at",
            "personnel_profile",
            "headcount",
            "personnel_level",
            "expected_city",
            "resource_start_date",
            "resource_end_date",
            "target_efficiency",
            "target_accuracy",
            "accepts_part_time",
            "daily_hours",
            "version",
        )
    }
    snapshot = json.loads(json.dumps(snapshot, default=str))
    snapshot.update(
        project_name=requirement.name,
        customer_name=requirement.customer.customer_name,
        customer_code=requirement.customer.customer_code,
        task_type=requirement.business_type,
        start_date=timezone.localdate().isoformat(),
        security_level=requirement.confidentiality_level,
        project_tag=requirement.business_tags,
        pm_name=person.name,
        pm_id=person.pk,
        pm_employee_no=person.employee_no,
    )
    initiator = get_object_or_404(Person, pk=active_person_id(actor)) if pmo else person
    snapshot.update(role_snapshots({"pa_ids": [], "qa_lead_ids": []}))
    snapshot.update(initiator_name=initiator.name, initiator_employee_no=initiator.employee_no)
    unified = unified_initiation_enabled()
    if unified:
        snapshot.update(
            requires_trial=True, quotation_timing="BEFORE_START", auto_create_feishu_group=True
        )
    try:
        application = ProjectInitiationRequest.objects.create(
            requirement=requirement,
            initiation_source="REQUIREMENT_CLAIM" if unified else "",
            flow_revision=new_flow_revision(),
            responsible_pm=person,
            actor=actor,
            idempotency_key=payload["idempotency_key"],
            request_hash=fingerprint,
            snapshot=snapshot,
            status="EDITING",
            details={"initiation_entry": "PMO" if pmo else "PM"},
        )
    except IntegrityError:
        raise HttpError(409, "需求已被其他 PM 承接") from None
    requirement.status = "CLAIMING"
    requirement.version += 1
    requirement.save(update_fields=["status", "version", "updated_at"])
    if unified:
        from .unified_initiation import _source_snapshot

        application.details.update(
            source_snapshot=_source_snapshot(requirement),
            source_requirement_version=requirement.version,
        )
        application.save(update_fields=["details", "updated_at"])
    record_business_operation(
        actor=actor,
        action="application.pmo_created" if pmo else "requirement.claimed",
        object_type="requirement",
        object_id=requirement.pk,
        after={"application_id": application.pk, "responsible_pm_id": person.pk},
    )
    return _application_result(application, actor)


def validate_application_review(actor, application, data, *, task_id=None):
    if application.project_type == "SUBPROJECT":
        raise HttpError(409, "子项目须使用专用审核入口")
    payload = validated(ApplicationReview, data)
    if payload["business_changes"] or payload["edit_reason"]:
        raise HttpError(422, "旧版申请须退回原申请人修改")
    if not application_review_allowed(
        actor,
        application,
        "approve_application" if payload["decision"] == "APPROVE" else "return_application",
    ):
        raise PermissionDenied
    if business_permissions_enabled():
        current_task = approval_services.current_project_task(application.pk)
        if not current_task or current_task.status != "PENDING":
            raise HttpError(409, "待办已更新，请刷新后重试")
    if task_id is not None:
        current_task = approval_services.current_project_task(application.pk)
        if not current_task or current_task.pk != task_id or current_task.status != "PENDING":
            raise HttpError(409, "待办已更新，请刷新后重试")
    if application.actor_id == actor.pk:
        raise PermissionDenied
    payload = validated(ApplicationReview, data)
    if application.status != "SUBMITTED" or application.project_id:
        raise HttpError(409, "当前申请不可审核")
    if application.version != payload["version"]:
        raise HttpError(409, "申请已更新，请刷新后重试")
    if payload["decision"] == "RETURN" and not payload["reason"].strip():
        raise HttpError(422, "退回必须填写原因")
    round_number = len(application.details.get("submissions", []))
    if round_number < 1:
        raise HttpError(409, "申请缺少有效提交快照")
    return payload, round_number


@transaction.atomic
def review_application(actor, application_id, data, *, task_id=None):
    lock_structure_mutation()
    application = get_object_or_404(
        ProjectInitiationRequest.objects.select_for_update(), pk=application_id
    )
    if application.initiation_source:
        from .unified_initiation import review_unified

        return review_unified(actor, application, data, task_id=task_id)
    payload, round_number = validate_application_review(actor, application, data, task_id=task_id)
    decision = "APPROVED" if payload["decision"] == "APPROVE" else "RETURNED"
    decided_at = timezone.now()
    review = {
        "decision": decision,
        "reason": payload["reason"].strip(),
        "reviewer_id": actor.pk,
        "round": round_number,
        "decided_at": decided_at.isoformat(),
    }
    approval_services.record_project_review(
        application_id=application.pk,
        actor_id=actor.pk,
        decision=decision,
        reason=review["reason"],
        version=application.version,
        round=round_number,
        decided_at=decided_at,
    )
    application.details = {
        **application.details,
        "last_review": review,
        "review_history": [*application.details.get("review_history", []), review],
    }
    if payload["decision"] == "RETURN":
        application.status = "RETURNED"
        application.version += 1
        application.save(update_fields=["details", "status", "version", "updated_at"])
        record_business_operation(
            actor=actor,
            action="application.returned",
            object_type="project_initiation_request",
            object_id=application.pk,
            after=review,
            reason=review["reason"],
        )
        approval_services.finish_project_task(
            application_id=application.pk, actor_id=actor.pk, status=decision, at=decided_at
        )
        return _application_result(application, actor)
    application.save(update_fields=["details", "updated_at"])
    application.details["initiation"] = {
        "method": "REVIEW",
        "actor_id": actor.pk,
        "at": decided_at.isoformat(),
        "snapshot": application.snapshot.copy(),
    }
    project = create_project_from_application(actor, application, trial_started_at=decided_at)
    approval_services.finish_project_task(
        application_id=application.pk, actor_id=actor.pk, status=decision, at=decided_at
    )
    review["project_id"] = project.pk
    application.details["last_review"] = review
    application.save(update_fields=["details", "updated_at"])
    record_business_operation(
        actor=actor,
        action="application.approved",
        object_type="project_initiation_request",
        object_id=application.pk,
        after=review,
    )
    emit_ordinary_group_event(application, project, actor)
    return _application_result(application, actor)


def _application_for_actor(
    actor, application_id, *, lock=False, authorization=None, allow_subproject=False
):
    query = ProjectInitiationRequest.objects.filter(responsible_pm__isnull=False).filter(
        Q(project_type="ORDINARY", requirement__isnull=False)
        | Q(project_type="SUBPROJECT")
        | Q(initiation_source="DIRECT_INITIATION")
    )
    if lock:
        if not allow_subproject:
            query = query.filter(project_type="ORDINARY")
        # Mutation paths evaluate their permissions after the structure lock.
        authorization = None
        query = query.select_for_update()
    elif authorization:
        query = query.select_related("project", "responsible_pm", "parent")
    application = get_object_or_404(query, pk=application_id)
    granular = authorization.granular if authorization else business_permissions_enabled()
    permitted = (
        authorization.has_permission
        if authorization
        else business_has_permission
        if granular
        else project_has_permission
    )
    allowed = (
        application_operation(actor, application, "view_application", authorization=authorization)
        if granular
        else permitted(
            actor, "annotation.view_project", owner_person_id=application.responsible_pm_id
        )
    )
    if not allowed:
        raise PermissionDenied
    return application


def application_detail(actor, application_id, *, authorization=None):
    from .catalog import _visible_requirements

    authorization = ProjectReadAuthorization(actor, snapshot=authorization)
    application = _application_for_actor(actor, application_id, authorization=authorization)
    result = _application_result(application, actor, authorization=authorization)
    # Older ordinary applications have no source snapshot. Viewing the application
    # alone does not grant access to the requirement.
    if application.requirement_id and not application.initiation_source:
        try:
            sources = _visible_requirements(actor, authorization=authorization)
        except PermissionDenied:
            return result
        code = (
            sources.filter(pk=application.requirement_id)
            .values_list("requirement_code", flat=True)
            .first()
        )
        if code:
            result["requirement_code"] = code
    return result


def visible_applications(actor, *, search="", stage=None, pm_id=None, authorization=None):
    query = (
        ProjectInitiationRequest.objects.filter(responsible_pm__isnull=False)
        .filter(
            Q(project_type="ORDINARY", requirement__isnull=False)
            | Q(project_type="SUBPROJECT")
            | Q(initiation_source="DIRECT_INITIATION")
        )
        .select_related("project", "responsible_pm", "parent")
    )
    granular = authorization.granular if authorization else business_permissions_enabled()
    code = "annotation.view_application" if granular else "annotation.view_project"
    scope = (
        authorization.scopes.get(code, "none")
        if authorization
        else (
            business_permission_scope
            if business_permissions_enabled()
            else project_permission_scope
        )(actor, code)
    )
    person_id = authorization.person_id if authorization else active_person_id(actor)
    if granular:
        from modules.iam.services import application_authorization, application_scope_filter

        context = (
            authorization.application_context if authorization else application_authorization(actor)
        )
        row = context["operations"].get(code, {})
        if not row.get("allows"):
            raise PermissionDenied
        uses_assigned = any(
            item["scope"] == "assigned"
            for effect in ("allows", "denies")
            for item in row.get(effect, [])
        )
        ids = approval_services.assigned_project_application_ids(actor) if uses_assigned else []
        query = query.filter(
            application_scope_filter(
                context, code, owner_field="responsible_pm_id", assigned_ids=ids
            )
        )
    elif scope == "none":
        raise PermissionDenied
    if not granular and scope == "self":
        query = query.filter(responsible_pm_id=person_id) if person_id else query.none()
    elif not granular and scope == "all_except_self" and person_id:
        query = query.exclude(responsible_pm_id=person_id)
    if pm_id is not None:
        query = query.filter(responsible_pm_id=pm_id)
    if stage == "ACTIONABLE":
        query = query.filter(
            Q(status__in=("EDITING", "RETURNED"))
            | Q(project_type="SUBPROJECT", status="WITHDRAWN")
            | Q(
                initiation_source__in=["DIRECT_INITIATION", "REQUIREMENT_CLAIM"], status="WITHDRAWN"
            ),
            actor=actor,
        )
    elif stage == "PENDING":
        query = query.filter(status="SUBMITTED")
    elif stage == "APPROVED":
        query = query.filter(status="APPROVED")
    search = search.strip()
    if search:
        query = query.filter(
            Q(snapshot__project_name__icontains=search)
            | Q(requirement__name__icontains=search)
            | Q(snapshot__customer_name__icontains=search)
            | Q(snapshot__pm_name__icontains=search)
            | Q(project__project_code__icontains=search)
        )
    return query


def applications(actor, *, offset=0, limit=50, search="", stage=None, pm_id=None):
    authorization = ProjectReadAuthorization(actor)
    query = visible_applications(
        actor, search=search, stage=stage, pm_id=pm_id, authorization=authorization
    ).order_by("-id")
    count = query.count()
    page = list(query[offset : offset + limit])
    approvers = ()
    if any(
        row.actor_id == actor.pk
        and (
            row.status in editable_application_states(row)
            or row.project_type == "SUBPROJECT"
            and row.status == "WITHDRAWN"
        )
        and application_fields_complete(row)
        and application_operation(actor, row, "submit_application", authorization=authorization)
        for row in page
    ):
        approvers = eligible_approvers()
    names = user_display_names(
        [
            *[row.actor_id for row in page if not row.snapshot.get("initiator_name")],
            *[
                review.get("reviewer_id")
                for row in page
                for review in row.details.get("review_history", [])
            ],
        ]
    )
    tasks = approval_services.current_project_tasks(row.pk for row in page)
    authorization.quotation_task_access = approval_services.quotation_task_access_projection(
        actor,
        tasks.values(),
        authorization={
            "scopes": authorization.scopes,
            "person_id": authorization.person_id,
            "granular": authorization.granular,
            "routing_subject": authorization.routing_subject,
            "application_context": authorization.application_context,
            "reviewer_eligible": authorization.reviewer_eligible,
            "routing_assignments": authorization.routing_assignments,
        },
    )
    person_ids = {pk for row in page for role in MULTI_ROLES for pk in role_ids(row.snapshot, role)}
    role_people = {person.pk: person for person in Person.objects.filter(pk__in=person_ids)}
    return {
        "count": count,
        "items": [
            _application_result(
                row,
                actor,
                names=names,
                approvers=approvers,
                authorization=authorization,
                tasks=tasks,
                role_people=role_people,
            )
            for row in page
        ],
    }


def application_people_options(actor, application_id, *, search="", offset=0, limit=20):
    application = _application_for_actor(actor, application_id)
    if application.initiation_source and application.status == "SUBMITTED":
        if not any(
            application_review_allowed(actor, application, op)
            for op in ("approve_application", "return_application")
        ):
            raise PermissionDenied
    elif application.project_type == "SUBPROJECT" and not application.initiation_source:
        raise HttpError(409, "子项目人员资料继承自主项目")
    elif application.actor_id != actor.pk:
        raise PermissionDenied
    elif application.status not in editable_application_states(application):
        raise HttpError(409, "当前申请不可编辑")
    query = (
        eligible_people()
        .filter(Q(name__icontains=search) | Q(employee_no__icontains=search))
        .order_by("person_id")
    )
    return {
        "count": query.count(),
        "items": [
            {"id": person.pk, "label": f"{person.name} · {person.employee_no}"}
            for person in query[offset : offset + limit]
        ],
    }


@transaction.atomic
def save_application(actor, application_id, data):
    lock_structure_mutation()
    application = _application_for_actor(actor, application_id, lock=True)
    if application.initiation_source:
        raise HttpError(409, "请从统一立项表单保存")
    require_application_operation(actor, application, "edit_application")
    if application.status not in editable_application_states(application):
        raise HttpError(409, "当前申请不可编辑")
    provided = set(data) - {"version"}
    if application.actor_id != actor.pk:
        raise PermissionDenied
    pmo_entry = application.details.get("initiation_entry") == "PMO"
    if pmo_entry:
        require_pmo_initiator(actor)
    if "pm_id" in provided and not pmo_entry:
        raise PermissionDenied
    payload = validated(ApplicationUpdate, data)
    if application.version != payload["version"]:
        raise HttpError(409, "申请已更新，请刷新后重试")
    changes = {field: payload[field] for field in provided}
    previous_pm = application.responsible_pm_id
    if "pm_id" in changes:
        person = selected_pm(changes["pm_id"])
        application.responsible_pm = person
        changes.update(pm_name=person.name, pm_employee_no=person.employee_no)
    changes.update(role_snapshots(changes, existing=application.snapshot))
    if "customer_id" in changes and changes["customer_id"] is not None:
        customer = get_object_or_404(Customer, pk=changes["customer_id"])
        if not customer.project_prefix:
            raise HttpError(422, "客户须已配置项目编号前缀")
        changes.update(customer_name=customer.customer_name, customer_code=customer.customer_code)
    elif "customer_id" in changes:
        changes.update(customer_name="", customer_code="")
    if "start_date" in changes:
        changes["start_date"] = changes["start_date"].isoformat() if changes["start_date"] else None
    application.snapshot = {**application.snapshot, **changes}
    from .customer_contacts import (
        sync_application_customer_references,
        validate_application_customer_fields,
    )

    application.snapshot.update(
        validate_application_customer_fields(
            actor, application.snapshot.get("customer_id"), application.snapshot
        )
    )
    sync_application_customer_references(application, application.snapshot)
    application.version += 1
    application.save(update_fields=["responsible_pm", "snapshot", "version", "updated_at"])
    if previous_pm != application.responsible_pm_id:
        record_business_operation(
            actor=actor,
            action="application.pm_assigned",
            object_type="project_initiation_request",
            object_id=application.pk,
            before={"pm_id": previous_pm},
            after={"pm_id": application.responsible_pm_id, "version": application.version},
        )
    return _application_result(application, actor)


@transaction.atomic
def submit_application(actor, application_id, data):
    lock_structure_mutation()
    application = _application_for_actor(actor, application_id, lock=True)
    if application.initiation_source:
        raise HttpError(409, "请从统一立项表单提交")
    if not ordinary_review_required(application) and (
        application.details.get("initiation_entry") == "PMO"
        or (
            application.project_type != "SUBPROJECT"
            and application.actor_id == actor.pk
            and pmo_initiation_allowed(actor)
        )
    ):
        raise HttpError(409, "PMO发起的项目请使用确认立项")
    if (
        not ordinary_review_required(application)
        and "initiation_entry" not in application.details
        and not business_permissions_enabled()
        and project_direct_eligibility(actor)
    ):
        return direct_initiate_application(actor, application_id, data)
    require_application_operation(actor, application, "submit_application")
    if application.actor_id != actor.pk:
        raise PermissionDenied
    payload = validated(ApplicationAction, data)
    if application.status not in editable_application_states(application):
        raise HttpError(409, "当前申请不可提交")
    if application.version != payload["version"]:
        raise HttpError(409, "申请已更新，请刷新后重试")
    required = {
        "project_name": "项目名称",
        "customer_id": "客户",
        "task_type": "任务类型",
        "start_date": "起始日期",
    }
    validated(
        ApplicationUpdate,
        {"version": application.version, "start_date": application.snapshot.get("start_date")},
    )
    role_snapshots(application.snapshot, existing=application.snapshot)
    from .customer_contacts import validate_application_customer_fields

    validate_application_customer_fields(
        actor, application.snapshot.get("customer_id"), application.snapshot
    )
    missing = [
        label
        for field, label in required.items()
        if not application.snapshot.get(field)
        or (
            isinstance(application.snapshot[field], str) and not application.snapshot[field].strip()
        )
    ]
    if missing or not application.responsible_pm_id:
        raise HttpError(
            422,
            "请补充必填字段："
            + "、".join([*missing, *(["PM"] if not application.responsible_pm_id else [])]),
        )
    validate_project_name(application.snapshot["project_name"])
    routing_version, _ = approval_services.routing_for_submission(application)
    if not routing_version and not has_approver(application):
        raise HttpError(409, "没有可用的 PMO 审核人")
    submissions = application.details.get("submissions", [])
    round_number = len(submissions) + 1
    application.details = {
        **application.details,
        "submissions": [
            *submissions,
            {
                "round": round_number,
                "submitted_at": timezone.now().isoformat(),
                "version": application.version,
                "snapshot": json.loads(json.dumps(application.snapshot)),
                "group_audience": capture_group_submission(application, actor),
            },
        ],
    }
    application.status = "SUBMITTED"
    application.version += 1
    application.save(update_fields=["details", "status", "version", "updated_at"])
    approval_services.open_project_task(
        application_id=application.pk,
        initiator_id=actor.pk,
        round=round_number,
        snapshot=application.snapshot,
    )
    record_business_operation(
        actor=actor,
        action="application.submitted",
        object_type="project_initiation_request",
        object_id=application.pk,
        after={
            "status": application.status,
            "version": application.version,
            "round": round_number,
        },
    )
    return _application_result(application, actor)


@transaction.atomic
def withdraw_application(actor, application_id, data):
    lock_structure_mutation()
    application = _application_for_actor(actor, application_id, lock=True, allow_subproject=True)
    if application.project_type == "SUBPROJECT" and not application.initiation_source:
        raise HttpError(409, "请通过子项目申请撤回")
    require_application_operation(actor, application, "withdraw_application")
    if application.actor_id != actor.pk:
        raise PermissionDenied
    return _withdraw_locked(actor, application, data, force=False)


@transaction.atomic
def force_withdraw_application(actor, application_id, data):
    lock_structure_mutation()
    if not business_permissions_enabled() and not project_has_permission(
        actor, "annotation.manage_all_projects"
    ):
        raise PermissionDenied
    application = _application_for_actor(actor, application_id, lock=True, allow_subproject=True)
    require_application_operation(actor, application, "force_withdraw_application")
    return _withdraw_locked(actor, application, data, force=True)


def _withdraw_locked(actor, application, data, *, force=False):
    payload = validated(ApplicationWithdraw, data)
    if application.status not in {"EDITING", "RETURNED", "SUBMITTED"}:
        raise HttpError(409, "当前申请不可撤回")
    if application.version != payload["version"]:
        raise HttpError(409, "申请已更新，请刷新后重试")
    approval_services.finish_project_task(
        application_id=application.pk, actor_id=actor.pk, status="CANCELLED", at=timezone.now()
    )
    if (
        not force
        and unified_initiation_enabled()
        and application.flow_revision == 7
        and not application.initiation_source
        and application.details.get("submissions")
    ):
        application.initiation_source = (
            "REQUIREMENT_CLAIM" if application.requirement_id else "DIRECT_INITIATION"
        )
    release_pool_claim = bool(
        application.requirement_id
        and application.project_type != "SUBPROJECT"
        and (
            not application.initiation_source
            or (force and application.initiation_source == "REQUIREMENT_CLAIM")
        )
    )
    if not release_pool_claim:
        application.status = "WITHDRAWN"
        if force:
            application.details["force_withdrawn"] = True
        application.details.setdefault("withdrawal_history", []).append(
            {
                "reason": payload["reason"],
                "actor_id": actor.pk,
                "at": timezone.now().isoformat(),
                "round": len(application.details.get("submissions", [])),
            }
        )
        application.version += 1
        application.save(
            update_fields=["status", "initiation_source", "details", "version", "updated_at"]
        )
        record_business_operation(
            actor=actor,
            action="subproject.withdrawn"
            if application.project_type == "SUBPROJECT" and not application.initiation_source
            else "application.withdrawn",
            object_type="project_initiation_request",
            object_id=application.pk,
            after={"pm_id": application.responsible_pm_id, "version": application.version},
            reason=payload["reason"],
        )
        return _application_result(application, actor)
    requirement = ProjectRequirement.objects.select_for_update().get(pk=application.requirement_id)
    application.status = "WITHDRAWN"
    if force:
        application.details = {**application.details, "force_withdrawn": True}
    if ordinary_review_required(application):
        application.details = {
            **application.details,
            "withdrawal_history": [
                *application.details.get("withdrawal_history", []),
                {
                    "reason": payload["reason"],
                    "actor_id": actor.pk,
                    "at": timezone.now().isoformat(),
                    "round": len(application.details.get("submissions", [])),
                },
            ],
        }
    application.version += 1
    application.save(update_fields=["status", "details", "version", "updated_at"])
    before_status = requirement.status
    if requirement.status == "CLAIMING":
        requirement.status = "AVAILABLE"
        requirement.version += 1
        requirement.save(update_fields=["status", "version", "updated_at"])
        expire_locked(requirement)
    record_business_operation(
        actor=actor,
        action="requirement.withdrawn",
        object_type="requirement",
        object_id=requirement.pk,
        before={"status": before_status},
        after={"status": requirement.status, "application_id": application.pk},
        reason=payload["reason"],
    )
    return _application_result(application, actor)


def validate_direct_initiation(actor, application, data, *, lock=True):
    if application.initiation_source:
        raise HttpError(409, "请从统一立项表单确认")
    if ordinary_review_required(application):
        raise PermissionDenied
    if application.details.get("initiation_entry") == "PM" and not pmo_initiation_allowed(actor):
        raise PermissionDenied
    if application.details.get("initiation_entry") == "PMO":
        require_pmo_initiator(actor)
        selected_pm(application.responsible_pm_id, lock=lock)
    require_application_operation(actor, application, "direct_create_project")
    basis = project_direct_eligibility(actor)
    if application.actor_id != actor.pk or not basis:
        raise PermissionDenied
    payload = validated(ApplicationAction, data)
    if application.version != payload["version"] or application.status not in {
        "EDITING",
        "RETURNED",
        "SUBMITTED",
    }:
        raise HttpError(409, "申请已更新或当前不可直接立项")
    role_snapshots(application.snapshot, existing=application.snapshot, lock=lock)
    from .customer_contacts import validate_application_customer_fields

    validate_application_customer_fields(
        actor, application.snapshot.get("customer_id"), application.snapshot
    )
    if any(
        (not application.snapshot.get(field) or not str(application.snapshot.get(field)).strip())
        for field in ("project_name", "customer_id", "task_type", "start_date")
    ):
        raise HttpError(422, "请补充项目名称、客户、任务类型和起始日期")
    validated(
        ApplicationUpdate,
        {"version": application.version, "start_date": application.snapshot.get("start_date")},
    )
    return basis


@transaction.atomic
def direct_initiate_application(actor, application_id, data):
    lock_structure_mutation()
    application = _application_for_actor(actor, application_id, lock=True)
    basis = validate_direct_initiation(actor, application, data)
    at = timezone.now()
    approval_services.finish_project_task(
        application_id=application.pk, actor_id=actor.pk, status="CANCELLED", at=at
    )
    application.details = {
        **application.details,
        "initiation": {
            "method": "DIRECT",
            "actor_id": actor.pk,
            "basis": basis,
            "snapshot": application.snapshot.copy(),
            "at": at.isoformat(),
        },
    }
    application.status = "SUBMITTED"
    application.save(update_fields=["status", "details", "updated_at"])
    create_project_from_application(actor, application, trial_started_at=at, direct=True)
    record_business_operation(
        actor=actor,
        action="application.direct_initiated",
        object_type="project_initiation_request",
        object_id=application.pk,
        after={
            key: value
            for key, value in application.details["initiation"].items()
            if key != "snapshot"
        },
    )
    return _application_result(application, actor)
