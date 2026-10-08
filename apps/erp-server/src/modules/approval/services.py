from django.db import transaction

from modules.approval.models import ApprovalAction, ApprovalInstance, ApprovalTask
from modules.approval.types import NormalizedApproval

from .dispatcher import process_approval

__all__ = [
    "record_approval_instance",
    "record_project_review",
    "process_approval",
    "open_project_task",
    "current_project_task",
    "finish_project_task",
    "todos",
    "todo_count",
    "todo_detail",
    "review_todo",
]


@transaction.atomic
def record_approval_instance(approval: NormalizedApproval) -> ApprovalInstance:
    instance, _ = ApprovalInstance.objects.update_or_create(
        details__instance_code=approval.instance_code,
        defaults={
            "status": approval.status,
            "approval_type": approval.approval_type,
            "details": {
                **approval.payload,
                "instance_code": approval.instance_code,
                "approval_type": approval.approval_type,
                "employee_no": approval.employee_no,
                "tenant_key": approval.tenant_key,
            },
        },
    )
    return instance


@transaction.atomic
def record_project_review(
    *,
    application_id: int,
    actor_id: int,
    decision: str,
    reason: str,
    version: int,
    round: int,
    decided_at,
) -> ApprovalInstance:
    """Record one fixed single-node project review and its immutable action."""
    instance = (
        ApprovalInstance.objects.select_for_update()
        .filter(
            approval_type="PROJECT_INITIATION",
            object_type="project_initiation_request",
            object_id=application_id,
        )
        .first()
    )
    details = {
        "approval_type": "PROJECT_INITIATION",
        "application_id": application_id,
        "decision": decision,
        "reviewer_id": actor_id,
        "reason": reason,
        "version": version,
        "round": round,
    }
    if instance is None:
        instance = ApprovalInstance.objects.create(
            status=decision,
            details=details,
            approval_type="PROJECT_INITIATION",
            object_type="project_initiation_request",
            object_id=application_id,
            current_round=round,
            decided_at=decided_at,
        )
    else:
        instance.status = decision
        instance.details = details
        instance.current_round = round
        instance.decided_at = decided_at
        instance.save(
            update_fields=["status", "details", "current_round", "decided_at", "updated_at"]
        )
    ApprovalAction.objects.create(
        status=decision,
        details=details,
        instance=instance,
        actor_id=actor_id,
        decision=decision,
        reason=reason,
        round=round,
        application_version=version,
        decided_at=decided_at,
    )
    return instance


@transaction.atomic
def open_project_task(*, application_id, initiator_id, round, snapshot):
    instance, _ = ApprovalInstance.objects.update_or_create(
        approval_type="PROJECT_INITIATION",
        object_type="project_initiation_request",
        object_id=application_id,
        defaults={"status": "PENDING", "current_round": round, "decided_at": None},
    )
    from django.db.models import Q
    from django.utils import timezone

    from modules.hr.models import EmploymentAssignment, Person
    from modules.iam.models import User
    from modules.iam.services import active_person_id

    user = User.objects.get(pk=initiator_id)
    person = Person.objects.filter(pk=active_person_id(user)).first()
    today = timezone.localdate()
    assignment = (
        EmploymentAssignment.objects.filter(
            person=person, status="ACTIVE", is_primary=True, effective_from__lte=today
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=today))
        .select_related("organization")
        .first()
        if person
        else None
    )
    snapshot = {
        **snapshot,
        "initiator_name": person.name if person else user.get_username(),
        "initiator_department": assignment.organization.organization_name if assignment else "",
    }
    return ApprovalTask.objects.create(
        instance=instance,
        initiator_id=initiator_id,
        round=round,
        status="PENDING",
        details={"snapshot": snapshot},
    )


def current_project_task(application_id):
    return (
        ApprovalTask.objects.filter(
            instance__approval_type="PROJECT_INITIATION", instance__object_id=application_id
        )
        .order_by("-round")
        .first()
    )


@transaction.atomic
def finish_project_task(*, application_id, actor_id, status, at):
    task = (
        ApprovalTask.objects.select_for_update()
        .filter(
            instance__approval_type="PROJECT_INITIATION",
            instance__object_id=application_id,
            status="PENDING",
        )
        .first()
    )
    if task:
        task.status = status
        task.handled_by_id = actor_id
        task.handled_at = at
        task.save(update_fields=["status", "handled_by", "handled_at", "updated_at"])
        ApprovalInstance.objects.filter(pk=task.instance_id).update(status=status, decided_at=at)
    return task


def _todo_query(actor, tab):
    from django.core.exceptions import PermissionDenied

    from modules.annotation.models import ProjectInitiationRequest
    from modules.iam.services import (
        active_person_id,
        business_permission_scope,
        business_permissions_enabled,
        project_has_permission,
        project_permission_scope,
        project_reviewer_eligible,
    )

    if not actor.is_active:
        raise PermissionDenied
    query = ApprovalTask.objects.filter(
        instance__approval_type="PROJECT_INITIATION"
    ).select_related("instance")
    if business_permissions_enabled():
        from django.db.models import Q

        person_id = active_person_id(actor)

        def scope_filter(code):
            scope = business_permission_scope(actor, code)
            if scope == "all":
                return Q(pk__isnull=False)
            if scope == "self" and person_id:
                return Q(responsible_pm_id=person_id)
            if scope == "all_except_self":
                return ~Q(responsible_pm_id=person_id) if person_id else Q(pk__isnull=False)
            return Q(pk__in=[])

        applications = ProjectInitiationRequest.objects.filter(
            scope_filter("annotation.view_application"),
            requirement__isnull=False,
            responsible_pm__isnull=False,
        )
        if tab == "PENDING":
            if not project_reviewer_eligible(actor):
                return query.none()
            applications = applications.filter(
                scope_filter("annotation.approve_application")
                | scope_filter("annotation.return_application"),
                status="SUBMITTED",
                project__isnull=True,
            ).exclude(actor=actor)
            query = query.filter(status="PENDING").exclude(initiator=actor)
        elif tab == "HANDLED":
            query = query.filter(handled_by=actor).exclude(status="PENDING")
        else:
            query = query.filter(initiator=actor)
        return query.filter(instance__object_id__in=applications.values("pk"))
    if tab == "PENDING":
        if not project_reviewer_eligible(actor):
            return query.none()
        return query.filter(status="PENDING").exclude(initiator=actor)
    if tab == "HANDLED":
        if not project_reviewer_eligible(actor):
            return query.none()
        return query.filter(handled_by=actor).exclude(status="PENDING")
    if not project_has_permission(actor, "annotation.view_project"):
        raise PermissionDenied
    scope = project_permission_scope(actor, "annotation.view_project")
    applications = ProjectInitiationRequest.objects.all()
    person_id = active_person_id(actor)
    if scope == "self":
        applications = (
            applications.filter(responsible_pm_id=person_id) if person_id else applications.none()
        )
    elif scope == "all_except_self" and person_id:
        applications = applications.exclude(responsible_pm_id=person_id)
    return query.filter(initiator=actor, instance__object_id__in=applications.values("pk"))


def _todo_result(actor, task):
    from modules.iam.services import business_permissions_enabled, project_reviewer_eligible

    can_review = (
        task.status == "PENDING"
        and task.initiator_id != actor.pk
        and project_reviewer_eligible(actor)
    )
    if business_permissions_enabled():
        can_review = _todo_query(actor, "PENDING").filter(pk=task.pk).exists()

    return {
        "type": "PROJECT_INITIATION",
        "customer_name": task.details.get("snapshot", {}).get("customer_name", ""),
        "initiator_name": task.details.get("snapshot", {}).get("initiator_name", ""),
        "initiator_department_name": task.details.get("snapshot", {}).get(
            "initiator_department", ""
        ),
        "id": task.pk,
        "application_id": task.instance.object_id,
        "status": task.status,
        "round": task.round,
        "title": task.details.get("snapshot", {}).get("project_name", "立项申请"),
        "initiator_id": task.initiator_id,
        "created_at": task.created_at,
        "handled_at": task.handled_at,
        "can_review": can_review,
    }


def todos(actor, *, tab="PENDING", offset=0, limit=50):
    query = _todo_query(actor, tab).order_by("-id")
    return {
        "count": query.count(),
        "items": [_todo_result(actor, row) for row in query[offset : offset + limit]],
    }


def todo_count(actor):
    return {"count": _todo_query(actor, "PENDING").count()}


def todo_detail(actor, task_id):
    from django.core.exceptions import PermissionDenied
    from django.shortcuts import get_object_or_404

    from modules.annotation import services as annotation_services

    task = get_object_or_404(
        ApprovalTask.objects.select_related("instance"),
        pk=task_id,
        instance__approval_type="PROJECT_INITIATION",
    )
    if not any(
        _todo_query(actor, tab).filter(pk=task_id).exists()
        for tab in ("PENDING", "HANDLED", "INITIATED")
    ):
        raise PermissionDenied
    return {
        **_todo_result(actor, task),
        "application": annotation_services.application_detail(actor, task.instance.object_id),
        "submitted_snapshot": task.details.get("snapshot", {}),
    }


@transaction.atomic
def review_todo(actor, task_id, data):
    from django.core.exceptions import PermissionDenied

    from modules.annotation import services as annotation_services
    from modules.organization.services import lock_structure_mutation

    lock_structure_mutation()
    detail = todo_detail(actor, task_id)
    if not detail["can_review"]:
        raise PermissionDenied
    return annotation_services.review_application(
        actor, detail["application_id"], data, task_id=task_id
    )
