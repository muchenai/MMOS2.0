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

from ..models import ProjectInitiationRequest, ProjectRequirement
from ..schemas import (
    ApplicationAction,
    ApplicationReview,
    ApplicationUpdate,
    ApplicationWithdraw,
    RequirementClaim,
)
from .creation import create_project_from_application


def _active_project_person_id(actor):
    person_id = active_person_id(actor)
    if not person_id or not actor.has_perm("annotation.view_project"):
        raise PermissionDenied
    return person_id


def _pm_person(actor):
    person_id = _active_project_person_id(actor)
    return get_object_or_404(Person, pk=person_id, status="ACTIVE", person_type="INTERNAL")


def _application_query():
    return ProjectInitiationRequest.objects.filter(
        requirement__isnull=False,
        responsible_pm__isnull=False,
    ).select_related("requirement", "responsible_pm", "actor", "actor__logingrant", "project")


def _current_submitted_at(application):
    submissions = application.details.get("submissions", [])
    return submissions[-1].get("submitted_at") if submissions else None


def _application_result(application):
    return {
        "id": application.pk,
        "requirement_id": application.requirement_id,
        "requirement_name": application.requirement.name,
        "responsible_pm_id": application.responsible_pm_id,
        "responsible_pm_name": application.responsible_pm.name,
        "responsible_pm_employee_no": application.responsible_pm.employee_no,
        "applicant_display_name": (
            application.actor.logingrant.display_name if application.actor_id else ""
        ),
        "status": application.status,
        "version": application.version,
        "snapshot": application.snapshot,
        "project_id": application.project_id,
        "project_code": application.project.project_code if application.project_id else None,
        "review": application.details.get("last_review"),
        "submitted_at": _current_submitted_at(application),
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
    query = _application_query()
    if lock:
        query = query.select_for_update(of=("self",))
    person_id = None
    if not actor.has_perm("annotation.manage_all_projects"):
        person_id = _active_project_person_id(actor)
    application = get_object_or_404(query, pk=application_id)
    if person_id is not None and application.responsible_pm_id != person_id:
        raise PermissionDenied
    return application


def application_detail(actor, application_id):
    return _application_result(_application_for_actor(actor, application_id))


def applications(actor, *, status=None, search="", offset=0, limit=50):
    query = _application_query()
    if not actor.has_perm("annotation.manage_all_projects"):
        person_id = _active_project_person_id(actor)
        query = query.filter(responsible_pm_id=person_id)
    if status:
        query = query.filter(status=status)
    search = search.strip()
    if search:
        query = query.filter(
            Q(snapshot__project_name__icontains=search)
            | Q(requirement__name__icontains=search)
            | Q(responsible_pm__name__icontains=search)
            | Q(responsible_pm__employee_no__icontains=search)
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
    payload = validated(ApplicationUpdate, data)
    if application.version != payload["version"]:
        raise HttpError(409, "申请已更新，请刷新后重试")
    application.snapshot = {
        **application.snapshot,
        "project_name": payload["project_name"],
        "purpose": payload["purpose"],
    }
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
    if not application.snapshot.get("project_name") or not application.snapshot.get("purpose"):
        raise HttpError(422, "项目名称和创建用途不能为空")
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
