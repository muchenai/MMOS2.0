from django.db import transaction

from ..models import ApprovalTask


def _initiation_query(actor, tab):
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


def _todo_query(actor, tab):
    from django.db.models import Q

    from modules.annotation import services as annotation_services

    initiation = _initiation_query(actor, tab)
    quote_ids = annotation_services.quotation_task_scope(actor, review=tab != "INITIATED")
    quotes = ApprovalTask.objects.filter(
        instance__approval_type="PROJECT_QUOTATION", instance__object_id__in=quote_ids
    )
    if tab == "PENDING":
        quotes = quotes.filter(status="PENDING").exclude(initiator=actor)
    elif tab == "HANDLED":
        quotes = quotes.filter(handled_by=actor).exclude(status="PENDING")
    else:
        quotes = quotes.filter(initiator=actor)
    acceptance_ids = annotation_services.acceptance_task_scope(actor, review=tab != "INITIATED")
    acceptances = ApprovalTask.objects.filter(
        instance__approval_type="PROJECT_ACCEPTANCE", instance__object_id__in=acceptance_ids
    )
    if tab == "PENDING":
        acceptances = acceptances.filter(status="PENDING").exclude(initiator=actor)
    elif tab == "HANDLED":
        acceptances = acceptances.filter(handled_by=actor).exclude(status="PENDING")
    else:
        acceptances = acceptances.filter(initiator=actor)
    return ApprovalTask.objects.filter(
        Q(pk__in=initiation.values("pk"))
        | Q(pk__in=quotes.values("pk"))
        | Q(pk__in=acceptances.values("pk"))
    ).select_related("instance")


def _todo_result(actor, task, *, can_review=None):
    from modules.iam.services import business_permissions_enabled, project_reviewer_eligible

    if can_review is None:
        can_review = (
            _todo_query(actor, "PENDING").filter(pk=task.pk).exists()
            if business_permissions_enabled()
            or task.instance.approval_type in {"PROJECT_QUOTATION", "PROJECT_ACCEPTANCE"}
            else project_reviewer_eligible(actor)
        )
    return {
        "type": task.instance.approval_type,
        "customer_name": task.details.get("snapshot", {}).get("customer_name", ""),
        "initiator_name": task.details.get("snapshot", {}).get("initiator_name", ""),
        "initiator_department_name": task.details.get("snapshot", {}).get(
            "initiator_department", ""
        ),
        "id": task.pk,
        "application_id": task.instance.object_id,
        "quote_id": task.instance.object_id
        if task.instance.approval_type == "PROJECT_QUOTATION"
        else None,
        "acceptance_id": task.instance.object_id
        if task.instance.approval_type == "PROJECT_ACCEPTANCE"
        else None,
        "project_id": task.details.get("snapshot", {}).get("project_id"),
        "status": task.status,
        "round": task.round,
        "title": task.details.get("snapshot", {}).get("project_name", "立项申请"),
        "initiator_id": task.initiator_id,
        "created_at": task.created_at,
        "handled_at": task.handled_at,
        "can_review": task.status == "PENDING" and task.initiator_id != actor.pk and can_review,
    }


def todos(actor, *, tab="PENDING", offset=0, limit=50):
    query = _todo_query(actor, tab).order_by("-id")
    return {
        "count": query.count(),
        # The pending query already applies current reviewer eligibility, data
        # scope and self-review exclusion for both fixed business types.
        "items": [
            _todo_result(actor, row, can_review=tab == "PENDING")
            for row in query[offset : offset + limit]
        ],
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
        instance__approval_type__in=[
            "PROJECT_INITIATION",
            "PROJECT_QUOTATION",
            "PROJECT_ACCEPTANCE",
        ],
    )
    if not any(
        _todo_query(actor, tab).filter(pk=task_id).exists()
        for tab in ("PENDING", "HANDLED", "INITIATED")
    ):
        raise PermissionDenied
    if task.instance.approval_type == "PROJECT_QUOTATION":
        return {
            **_todo_result(actor, task),
            "quotation": annotation_services.quotation_detail(actor, task.instance.object_id),
            "submitted_snapshot": task.details.get("snapshot", {}),
        }
    if task.instance.approval_type == "PROJECT_ACCEPTANCE":
        return {
            **_todo_result(actor, task),
            "acceptance": annotation_services.acceptance_detail(actor, task.instance.object_id),
            "submitted_snapshot": task.details.get("snapshot", {}),
        }
    application = annotation_services.application_detail(actor, task.instance.object_id)
    snapshot = dict(task.details.get("snapshot", {}))
    if not snapshot.get("pm_name"):
        snapshot["pm_name"] = application["snapshot"].get("pm_name", "姓名未维护")
    return {
        **_todo_result(actor, task),
        "application": application,
        "submitted_snapshot": snapshot,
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
    if detail["type"] == "PROJECT_QUOTATION":
        return annotation_services.quotation_review(
            actor,
            detail["quote_id"],
            {key: data[key] for key in ("version", "decision", "reason")},
            task_id=task_id,
        )
    if detail["type"] == "PROJECT_ACCEPTANCE":
        return annotation_services.acceptance_review_v2(
            actor,
            detail["acceptance_id"],
            {
                "version": data["version"],
                "approve": data["decision"] == "APPROVE",
                "reason": data["reason"],
                "period_start": data["period_start"],
                "period_end": data["period_end"],
            },
            task_id=task_id,
        )
    return annotation_services.review_application(
        actor,
        detail["application_id"],
        {key: data[key] for key in ("version", "decision", "reason")},
        task_id=task_id,
    )
