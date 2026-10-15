from django.db import transaction

from ..models import ApprovalTask


def _read_authorization(actor):
    from modules.iam.services import (
        active_person_id,
        business_permissions_enabled,
        project_authorization_summary,
    )

    granular = business_permissions_enabled()
    return {
        **project_authorization_summary(actor, granular=granular),
        "granular": granular,
        "person_id": active_person_id(actor),
    }


def _initiation_query(actor, tab, authorization):
    from django.core.exceptions import PermissionDenied

    from modules.annotation.models import ProjectInitiationRequest

    if not actor.is_active:
        raise PermissionDenied
    query = ApprovalTask.objects.filter(
        instance__approval_type="PROJECT_INITIATION"
    ).select_related("instance")
    if authorization["granular"]:
        from django.db.models import Q

        person_id = authorization["person_id"]

        def scope_filter(code):
            scope = authorization["scopes"].get(code, "none")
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
            if not authorization["reviewer_eligible"]:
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
        if not authorization["reviewer_eligible"]:
            return query.none()
        return query.filter(status="PENDING").exclude(initiator=actor)
    if tab == "HANDLED":
        if not authorization["reviewer_eligible"]:
            return query.none()
        return query.filter(handled_by=actor).exclude(status="PENDING")
    scope = authorization["scopes"]["annotation.view_project"]
    if scope == "none":
        raise PermissionDenied
    applications = ProjectInitiationRequest.objects.all()
    person_id = authorization["person_id"]
    if scope == "self":
        applications = (
            applications.filter(responsible_pm_id=person_id) if person_id else applications.none()
        )
    elif scope == "all_except_self" and person_id:
        applications = applications.exclude(responsible_pm_id=person_id)
    return query.filter(initiator=actor, instance__object_id__in=applications.values("pk"))


def _todo_query(actor, tab, authorization):
    from django.db.models import Q

    from modules.annotation import services as annotation_services

    initiation = _initiation_query(actor, tab, authorization)
    quote_ids = annotation_services.quotation_task_scope(
        actor, review=tab != "INITIATED", authorization=authorization
    )
    quotes = ApprovalTask.objects.filter(
        instance__approval_type="PROJECT_QUOTATION", instance__object_id__in=quote_ids
    )
    if tab == "PENDING":
        quotes = quotes.filter(status="PENDING").exclude(initiator=actor)
    elif tab == "HANDLED":
        quotes = quotes.filter(handled_by=actor).exclude(status="PENDING")
    else:
        quotes = quotes.filter(initiator=actor)
    acceptance_ids = annotation_services.acceptance_task_scope(
        actor, review=tab != "INITIATED", authorization=authorization
    )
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
        | Q(pk__in=_amendment_tasks(actor, tab, authorization).values("pk"))
    ).select_related("instance")


def _amendment_tasks(actor, tab, authorization):
    from modules.annotation import services as annotation_services

    ids = annotation_services.quotation_amendment_task_scope(
        actor, review=tab != "INITIATED", authorization=authorization
    )
    rows = ApprovalTask.objects.filter(
        instance__approval_type="PROJECT_QUOTATION_AMENDMENT", instance__object_id__in=ids
    )
    if tab == "PENDING":
        return rows.filter(status="PENDING").exclude(initiator=actor)
    if tab == "HANDLED":
        return rows.filter(handled_by=actor).exclude(status="PENDING")
    return rows.filter(initiator=actor)


def _todo_result(actor, task, *, can_review):
    return {
        "type": task.instance.approval_type,
        "customer_name": task.details.get("snapshot", {}).get("customer_name", ""),
        "initiator_name": task.details.get("snapshot", {}).get("initiator_name", ""),
        "initiator_department_name": task.details.get("snapshot", {}).get(
            "initiator_department", ""
        ),
        "id": task.pk,
        "application_id": task.instance.object_id,
        "amendment_id": task.instance.object_id
        if task.instance.approval_type == "PROJECT_QUOTATION_AMENDMENT"
        else None,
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
    authorization = _read_authorization(actor)
    query = _todo_query(actor, tab, authorization).order_by("-id")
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
    authorization = _read_authorization(actor)
    return {"count": _todo_query(actor, "PENDING", authorization).count()}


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
            "PROJECT_QUOTATION_AMENDMENT",
            "PROJECT_ACCEPTANCE",
        ],
    )
    authorization = _read_authorization(actor)
    pending = _todo_query(actor, "PENDING", authorization).filter(pk=task_id).exists()
    if not pending and not any(
        _todo_query(actor, tab, authorization).filter(pk=task_id).exists()
        for tab in ("HANDLED", "INITIATED")
    ):
        raise PermissionDenied
    can_review = (
        pending
        if authorization["granular"]
        or task.instance.approval_type
        in {"PROJECT_QUOTATION", "PROJECT_ACCEPTANCE", "PROJECT_QUOTATION_AMENDMENT"}
        else authorization["reviewer_eligible"]
    )
    if task.instance.approval_type == "PROJECT_QUOTATION":
        return {
            **_todo_result(actor, task, can_review=can_review),
            "quotation": annotation_services.quotation_detail(
                actor, task.instance.object_id, authorization=authorization
            ),
            "submitted_snapshot": task.details.get("snapshot", {}),
        }
    if task.instance.approval_type == "PROJECT_QUOTATION_AMENDMENT":
        amendment = annotation_services.quotation_amendment_detail(actor, task.instance.object_id)
        return {
            **_todo_result(actor, task, can_review=can_review),
            "amendment": amendment,
            "submitted_snapshot": {
                **task.details.get("snapshot", {}),
                "history": amendment["history"],
            },
        }
    if task.instance.approval_type == "PROJECT_ACCEPTANCE":
        return {
            **_todo_result(actor, task, can_review=can_review),
            "acceptance": annotation_services.acceptance_detail(
                actor, task.instance.object_id, authorization=authorization
            ),
            "submitted_snapshot": task.details.get("snapshot", {}),
        }
    application = annotation_services.application_detail(actor, task.instance.object_id)
    snapshot = dict(task.details.get("snapshot", {}))
    if not snapshot.get("pm_name"):
        snapshot["pm_name"] = application["snapshot"].get("pm_name", "姓名未维护")
    return {
        **_todo_result(actor, task, can_review=can_review),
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
    if detail["type"] == "PROJECT_QUOTATION_AMENDMENT":
        return annotation_services.quotation_amendment_review(
            actor,
            detail["amendment_id"],
            {key: data[key] for key in ("version", "decision", "reason")},
            task_id=task_id,
        )
    if detail["type"] == "PROJECT_QUOTATION":
        return annotation_services.quotation_review(
            actor,
            detail["quote_id"],
            {
                key: data[key]
                for key in (
                    "version",
                    "decision",
                    "reason",
                    "aidp_project_id",
                    "aidp_subproject_id",
                    "signing_confirmation_result",
                    "signing_confirmed_at",
                    "signing_file_id",
                )
                if key in data
            },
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
