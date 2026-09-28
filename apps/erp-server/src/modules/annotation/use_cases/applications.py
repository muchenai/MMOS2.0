import json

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
from modules.iam.services import active_person_id

from ..models import Customer, ProjectInitiationRequest, ProjectRequirement
from ..schemas import (
    ApplicationAction,
    ApplicationReview,
    ApplicationUpdate,
    ApplicationWithdraw,
    RequirementClaim,
)
from .access import manages_projects
from .creation import create_project_from_application


def _pm_person(actor):
    person_id = active_person_id(actor)
    if not person_id or not (actor.has_perm("annotation.view_project") or manages_projects(actor)):
        raise PermissionDenied
    return get_object_or_404(Person, pk=person_id, status="ACTIVE", person_type="INTERNAL")


def _application_result(application):
    return {
        "id": application.pk,
        "requirement_id": application.requirement_id,
        "responsible_pm_id": application.responsible_pm_id,
        "status": application.status,
        "version": application.version,
        "snapshot": application.snapshot,
        "project_id": application.project_id,
        "project_code": application.project.project_code if application.project_id else None,
        "project_status": application.project.status if application.project_id else None,
        "review": application.details.get("last_review"),
        "created_at": application.created_at,
        "updated_at": application.updated_at,
    }


@transaction.atomic
def claim_requirement(actor, requirement_id, data):
    person = _pm_person(actor)
    payload = validated(RequirementClaim, data)
    existing = ProjectInitiationRequest.objects.filter(
        actor=actor, idempotency_key=payload["idempotency_key"]
    ).first()
    if existing:
        if existing.requirement_id != requirement_id:
            raise HttpError(409, "幂等键已用于其他承接申请")
        return _application_result(existing)

    requirement = get_object_or_404(
        ProjectRequirement.objects.select_for_update(), pk=requirement_id, is_legacy=False
    )
    if requirement.status != "AVAILABLE":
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
        start_date=requirement.resource_start_date.isoformat()
        if requirement.resource_start_date
        else None,
        security_level=requirement.confidentiality_level,
        project_tag=requirement.business_tags,
        pm_name=person.name,
    )
    try:
        application = ProjectInitiationRequest.objects.create(
            requirement=requirement,
            responsible_pm=person,
            actor=actor,
            idempotency_key=payload["idempotency_key"],
            request_hash="",
            snapshot=snapshot,
            status="EDITING",
        )
    except IntegrityError:
        raise HttpError(409, "需求已被其他 PM 承接") from None
    requirement.status = "CLAIMED"
    requirement.version += 1
    requirement.save(update_fields=["status", "version", "updated_at"])
    record_business_operation(
        actor=actor,
        action="requirement.claimed",
        object_type="requirement",
        object_id=requirement.pk,
        after={"application_id": application.pk, "responsible_pm_id": person.pk},
    )
    return _application_result(application)


@transaction.atomic
def review_application(actor, application_id, data):
    if not actor.is_active or not actor.has_perm("annotation.manage_all_projects"):
        raise PermissionDenied
    application = get_object_or_404(
        ProjectInitiationRequest.objects.select_for_update(), pk=application_id
    )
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
        return _application_result(application)
    application.save(update_fields=["details", "updated_at"])
    project = create_project_from_application(actor, application, trial_started_at=decided_at)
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
    return _application_result(application)


def _application_for_actor(actor, application_id, *, lock=False):
    query = ProjectInitiationRequest.objects.filter(
        requirement__isnull=False, responsible_pm__isnull=False
    )
    if lock:
        query = query.select_for_update()
    application = get_object_or_404(query, pk=application_id)
    if not actor.has_perm("annotation.manage_all_projects") and application.actor_id != actor.pk:
        raise PermissionDenied
    return application


def application_detail(actor, application_id):
    return _application_result(_application_for_actor(actor, application_id))


def applications(actor, *, offset=0, limit=50, search="", stage=None):
    query = ProjectInitiationRequest.objects.filter(
        requirement__isnull=False, responsible_pm__isnull=False
    ).select_related("project")
    if not actor.has_perm("annotation.manage_all_projects"):
        person_id = active_person_id(actor)
        if not person_id or not actor.has_perm("annotation.view_project"):
            raise PermissionDenied
        query = query.filter(responsible_pm_id=person_id)
    if stage == "ACTIONABLE":
        query = query.filter(actor=actor, status__in=("EDITING", "RETURNED"))
    elif stage == "PENDING":
        query = query.filter(status="SUBMITTED")
    elif stage == "APPROVED":
        query = query.filter(status="APPROVED")
    if search:
        query = query.filter(
            Q(snapshot__project_name__icontains=search)
            | Q(requirement__name__icontains=search)
            | Q(snapshot__customer_name__icontains=search)
            | Q(snapshot__pm_name__icontains=search)
            | Q(project__project_code__icontains=search)
        )
    query = query.order_by("-id")
    return {
        "count": query.count(),
        "items": [_application_result(row) for row in query[offset : offset + limit]],
    }


@transaction.atomic
def save_application(actor, application_id, data):
    application = _application_for_actor(actor, application_id, lock=True)
    if application.status not in {"EDITING", "RETURNED"}:
        raise HttpError(409, "当前申请不可编辑")
    provided = set(data) - {"version"}
    payload = validated(ApplicationUpdate, data)
    if application.version != payload["version"]:
        raise HttpError(409, "申请已更新，请刷新后重试")
    changes = {field: payload[field] for field in provided}
    if "customer_id" in changes and changes["customer_id"] is not None:
        customer = get_object_or_404(Customer, pk=changes["customer_id"])
        if customer.status != "ACTIVE" or not customer.project_prefix:
            raise HttpError(422, "客户须有效且已配置项目编号前缀")
        changes.update(customer_name=customer.customer_name, customer_code=customer.customer_code)
    elif "customer_id" in changes:
        changes.update(customer_name="", customer_code="")
    if "start_date" in changes:
        changes["start_date"] = changes["start_date"].isoformat() if changes["start_date"] else None
    application.snapshot = {**application.snapshot, **changes}
    application.version += 1
    application.save(update_fields=["snapshot", "version", "updated_at"])
    return _application_result(application)


@transaction.atomic
def submit_application(actor, application_id, data):
    application = _application_for_actor(actor, application_id, lock=True)
    payload = validated(ApplicationAction, data)
    if application.status not in {"EDITING", "RETURNED"}:
        raise HttpError(409, "当前申请不可提交")
    if application.version != payload["version"]:
        raise HttpError(409, "申请已更新，请刷新后重试")
    required = {
        "project_name": "项目名称",
        "customer_id": "客户",
        "task_type": "任务类型",
        "start_date": "起始日期",
    }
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
            },
        ],
    }
    application.status = "SUBMITTED"
    application.version += 1
    application.save(update_fields=["details", "status", "version", "updated_at"])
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
    return _application_result(application)


@transaction.atomic
def withdraw_application(actor, application_id, data):
    application = _application_for_actor(actor, application_id, lock=True)
    return _withdraw_locked(actor, application, data)


@transaction.atomic
def force_withdraw_application(actor, application_id, data):
    if not actor.has_perm("annotation.manage_all_projects"):
        raise PermissionDenied
    application = _application_for_actor(actor, application_id, lock=True)
    return _withdraw_locked(actor, application, data)


def _withdraw_locked(actor, application, data):
    payload = validated(ApplicationWithdraw, data)
    if application.status not in {"EDITING", "RETURNED", "SUBMITTED"}:
        raise HttpError(409, "当前申请不可撤回")
    if application.version != payload["version"]:
        raise HttpError(409, "申请已更新，请刷新后重试")
    requirement = ProjectRequirement.objects.select_for_update().get(pk=application.requirement_id)
    application.status = "WITHDRAWN"
    application.version += 1
    application.save(update_fields=["status", "version", "updated_at"])
    if requirement.status == "CLAIMED":
        requirement.status = "AVAILABLE"
        requirement.version += 1
        requirement.save(update_fields=["status", "version", "updated_at"])
    record_business_operation(
        actor=actor,
        action="requirement.withdrawn",
        object_type="requirement",
        object_id=requirement.pk,
        before={"status": "CLAIMED"},
        after={"status": requirement.status, "application_id": application.pk},
        reason=payload["reason"],
    )
    return _application_result(application)
