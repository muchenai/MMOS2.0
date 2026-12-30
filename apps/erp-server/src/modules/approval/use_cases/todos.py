from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404

from modules.iam.services import authorization_read_scope

from ..models import ApprovalTask
from . import progress
from .business_tasks import FIXED_BUSINESS_OBJECTS

_SUPERVISION_MANAGER_CHUNK = 50

_RENEWAL_SNAPSHOT_TYPES = {
    "person_id": int,
    "person_name": str,
    "employee_no": str,
    "round": int,
    "round_no": int,
    "stage": str,
    "renewal_stage": str,
    "employee_decision": str,
    "renewal_version": int,
    "manager_person_id": int,
    "manager_name": str,
    "reassigned_at": str,
    "initiator_name": str,
    "initiator_department": str,
}

OUTPUT_PERMISSION_CODES = (
    "annotation.view_project_output_configuration",
    "annotation.manage_project_output_configuration",
    "annotation.view_project_output",
    "annotation.sync_project_output",
    "annotation.review_project_output_backfill",
    "annotation.bypass_project_output_backfill",
    "annotation.view_monthly_attendance",
    "annotation.submit_monthly_attendance",
    "annotation.review_monthly_attendance",
)


READ_PERMISSION_CODES = (
    "annotation.approve_acceptance",
    "annotation.return_acceptance",
    "hr.view_recruitment_requests",
    "hr.review_recruitment_request",
    # Superset of the application detail projection delegated below.
    "annotation.assign_application_pm",
    "annotation.perform_project_quotation",
    "annotation.view_settlement_invoice",
    "approval.reassign_project_approval",
    "annotation.create_subproject",
    "annotation.view_project_output_configuration",
    "annotation.manage_project_output_configuration",
    "annotation.view_project_output",
    "annotation.sync_project_output",
    "annotation.review_project_output_backfill",
    "annotation.bypass_project_output_backfill",
    "annotation.view_monthly_attendance",
    "annotation.submit_monthly_attendance",
    "annotation.review_monthly_attendance",
)


def _has_output_scope(authorization):
    return any(
        authorization["scopes"].get(code, "none") != "none" for code in OUTPUT_PERMISSION_CODES
    ) or (
        not authorization["granular"]
        and authorization["scopes"].get("annotation.change_project", "none") != "none"
    )


def _read_authorization(actor):
    from modules.iam.services import (
        active_person_id,
        business_permissions_enabled,
        project_authorization_summary,
    )

    granular = business_permissions_enabled()
    from django.core.exceptions import PermissionDenied

    from modules.iam.services import active_user

    actor = active_user(actor, exclude_authorities=False)
    if actor is None:
        raise PermissionDenied
    return {
        **project_authorization_summary(
            actor,
            granular=granular,
            permission_codes=READ_PERMISSION_CODES,
        ),
        "granular": granular,
        "person_id": active_person_id(actor),
        "actor": actor,
    }


def _old_initiation_query(actor, tab, authorization, query):
    """Rows without a routing marker always retain the original mode's rules."""
    from django.core.exceptions import PermissionDenied
    from django.db.models import Q

    from modules.annotation.models import ProjectInitiationRequest
    from modules.iam.services import application_scope_filter

    if authorization["granular"]:
        apps = ProjectInitiationRequest.objects.filter(
            application_scope_filter(
                authorization["application_context"],
                "annotation.view_application",
                owner_field="responsible_pm_id",
            ),
            Q(project_type="ORDINARY", requirement__isnull=False)
            | Q(project_type="SUBPROJECT")
            | Q(initiation_source="DIRECT_INITIATION"),
            responsible_pm__isnull=False,
        )
        if tab == "PENDING":
            if not authorization["reviewer_eligible"]:
                return query.none()
            apps = apps.filter(
                application_scope_filter(
                    authorization["application_context"],
                    "annotation.approve_application",
                    owner_field="responsible_pm_id",
                )
                | application_scope_filter(
                    authorization["application_context"],
                    "annotation.return_application",
                    owner_field="responsible_pm_id",
                ),
                status="SUBMITTED",
                project__isnull=True,
            ).exclude(actor=actor)
            query = query.filter(status="PENDING").exclude(initiator=actor)
        elif tab == "HANDLED":
            query = query.filter(handled_by=actor).exclude(status="PENDING")
        else:
            query = query.filter(initiator=actor)
        return query.filter(instance__object_id__in=apps.values("pk"))
    if tab in {"PENDING", "HANDLED"}:
        if not authorization["reviewer_eligible"]:
            return query.none()
        return (
            query.filter(status="PENDING").exclude(initiator=actor)
            if tab == "PENDING"
            else query.filter(handled_by=actor).exclude(status="PENDING")
        )
    scope = authorization["scopes"]["annotation.view_project"]
    if scope == "none":
        if _has_output_scope(authorization) or not query.exists():
            return query.none()
        from modules.hr.services import recruitment_task_scope

        if recruitment_task_scope(actor, tab=tab, authorization=authorization).exists():
            return query.none()
        raise PermissionDenied
    apps = ProjectInitiationRequest.objects.all()
    person_id = authorization["person_id"]
    if scope == "self":
        apps = apps.filter(responsible_pm_id=person_id) if person_id else apps.none()
    elif scope == "all_except_self" and person_id:
        apps = apps.exclude(responsible_pm_id=person_id)
    return query.filter(initiator=actor, instance__object_id__in=apps.values("pk"))


def _configured_initiation_ids(actor, tab, authorization, query):
    from django.db.models import F

    from modules.annotation.models import ProjectInitiationRequest
    from modules.iam.services import application_scope_allows

    from ..models import ProjectTaskAssignment
    from .routing import routing_subject_matches

    query = query.filter(routing_version__isnull=False)
    if tab == "PENDING":
        query = query.filter(status="PENDING", round=F("instance__current_round")).exclude(
            initiator=actor
        )
    elif tab == "HANDLED":
        query = query.filter(handled_by=actor).exclude(status="PENDING")
    else:
        query = query.filter(initiator=actor)
    if tab != "INITIATED":
        subject = authorization["routing_subject"]
        if not subject["ready"]:
            return []
        query = query.filter(
            assignments__version=F("assignment_version"),
            assignments__candidates__contains=[
                {"user_id": actor.pk, "person_id": subject["person_id"]}
            ],
        )
    tasks = list(query.select_related("instance").distinct())
    if not tasks:
        return []
    assignments = {
        row.task_id: row.candidates
        for row in ProjectTaskAssignment.objects.filter(
            task_id__in=[task.pk for task in tasks], version=F("task__assignment_version")
        )
    }
    authorization.setdefault("routing_assignments", {}).update(assignments)
    apps = {
        row["pk"]: row
        for row in ProjectInitiationRequest.objects.filter(
            pk__in=[task.instance.object_id for task in tasks]
        ).values("pk", "responsible_pm_id", "status", "project_id")
    }
    result = []
    for task in tasks:
        app = apps.get(task.instance.object_id)
        if not app:
            continue
        assigned = (
            routing_subject_matches(
                authorization["routing_subject"],
                task,
                assignments.get(task.pk, []),
                handled=tab == "HANDLED",
            )
            if tab != "INITIATED"
            else False
        )
        if tab != "INITIATED" and not assigned:
            continue
        if authorization["granular"]:
            permits = {
                code: application_scope_allows(
                    authorization["application_context"],
                    "annotation." + code,
                    owner_person_id=app["responsible_pm_id"],
                    assigned=assigned,
                )
                for code in ("view_application", "approve_application", "return_application")
            }
        else:
            scope = authorization["scopes"]["annotation.view_project"]
            own = authorization["person_id"] == app["responsible_pm_id"]
            view = (
                scope == "all" or scope == "self" and own or scope == "all_except_self" and not own
            )
            permits = {
                "view_application": view,
                "approve_application": authorization["reviewer_eligible"],
                "return_application": authorization["reviewer_eligible"],
            }
        if not permits["view_application"]:
            continue
        if tab == "PENDING" and (
            app["status"] != "SUBMITTED"
            or app["project_id"]
            or not (permits["approve_application"] or permits["return_application"])
        ):
            continue
        result.append(task.pk)
    return result


def _initiation_query(actor, tab, authorization, *, task_id=None):
    from django.core.exceptions import PermissionDenied
    from django.db.models import Q

    if not actor.is_active:
        raise PermissionDenied
    query = ApprovalTask.objects.filter(instance__approval_type="PROJECT_INITIATION")
    if task_id is not None:
        query = query.filter(pk=task_id)
    old = _old_initiation_query(
        actor,
        tab,
        authorization,
        query.filter(
            Q(details__snapshot__quotation_composite__isnull=True)
            | Q(details__snapshot__quotation_composite=None)
            | Q(details__snapshot__quotation_composite=False),
            routing_version__isnull=True,
            quotation_policy_version__isnull=True,
        ),
    )
    configured = _configured_initiation_ids(actor, tab, authorization, query)
    quotation_ids = _quotation_policy_task_ids(actor, tab, authorization, query)
    return query.filter(Q(pk__in=old.values("pk")) | Q(pk__in=configured) | Q(pk__in=quotation_ids))


def _quotation_policy_task_ids(actor, tab, authorization, query):
    from django.db.models import Q

    from .quotation_routing import quotation_task_access_projection

    rows = query.filter(
        Q(quotation_policy_version__isnull=False)
        | Q(details__snapshot__quotation_composite=True)
        | (
            Q(details__snapshot__quotation_policy__isnull=False)
            & ~Q(details__snapshot__quotation_policy=None)
        )
    )
    if tab == "PENDING":
        rows = rows.filter(status="PENDING").exclude(initiator=actor)
    elif tab == "HANDLED":
        rows = rows.filter(handled_by=actor).exclude(status="PENDING")
    else:
        rows = rows.filter(initiator=actor)
    if "_quotation_access" in authorization:
        allowed = [
            pk
            for pk, item in authorization["_quotation_access"].items()
            if item["read"] and (tab != "PENDING" or item["approve"] or item["returnable"])
        ]
        return rows.filter(pk__in=allowed).values("pk")
    tasks = list(rows.select_related("instance", "quotation_policy_version__policy"))
    access = quotation_task_access_projection(actor, tasks, authorization=authorization)
    return [
        task.pk
        for task in tasks
        if access[task.pk]["read"]
        and (tab != "PENDING" or access[task.pk]["approve"] or access[task.pk]["returnable"])
    ]


def _todo_query(
    actor, tab, authorization, *, task_id=None, include_initiation=True, task_types=None
):
    from django.db.models import Q

    from modules.annotation import services as annotation_services
    from modules.hr import services as hr_services

    initiation = (
        _initiation_query(actor, tab, authorization, task_id=task_id)
        if include_initiation
        else ApprovalTask.objects.none()
    )
    quote_ids = annotation_services.quotation_task_scope(
        actor, review=tab != "INITIATED", authorization=authorization
    )
    quotes = ApprovalTask.objects.filter(
        Q(details__snapshot__quotation_policy__isnull=True)
        | Q(details__snapshot__quotation_policy=None),
        instance__approval_type="PROJECT_QUOTATION",
        instance__object_id__in=quote_ids,
        quotation_policy_version__isnull=True,
    )
    if tab == "PENDING":
        quotes = quotes.filter(status="PENDING").exclude(initiator=actor)
    elif tab == "HANDLED":
        quotes = quotes.filter(handled_by=actor).exclude(status="PENDING")
    else:
        quotes = quotes.filter(initiator=actor)
    if (
        authorization["scopes"].get("annotation.view_project", "none") == "none"
        and not authorization["granular"]
        and _has_output_scope(authorization)
    ):
        acceptance_ids = []
    else:
        acceptance_ids = annotation_services.acceptance_task_scope(
            actor, review=tab != "INITIATED", pending=tab == "PENDING", authorization=authorization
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
    output_ids = annotation_services.output_backfill_task_scope(
        actor, review=tab != "INITIATED", authorization=authorization
    )
    outputs = ApprovalTask.objects.filter(
        instance__approval_type="PROJECT_OUTPUT_BACKFILL", instance__object_id__in=output_ids
    )
    if tab == "PENDING":
        outputs = outputs.filter(status="PENDING").exclude(initiator=actor)
    elif tab == "HANDLED":
        outputs = outputs.filter(handled_by=actor).exclude(status="PENDING")
    else:
        outputs = outputs.filter(initiator=actor)
    amendments = _amendment_tasks(actor, tab, authorization)
    month_ids = annotation_services.attendance_month_task_scope(
        actor,
        review=tab != "INITIATED",
        authorization_snapshot=(
            authorization["actor"],
            authorization["scopes"],
            authorization["person_id"],
        ),
    )
    month_attendance = ApprovalTask.objects.filter(
        instance__approval_type="PM_MONTH_ATTENDANCE", instance__object_id__in=month_ids
    )
    if tab == "PENDING":
        month_attendance = month_attendance.filter(status="PENDING").exclude(initiator=actor)
    elif tab == "HANDLED":
        month_attendance = month_attendance.filter(handled_by=actor).exclude(status="PENDING")
    else:
        month_attendance = month_attendance.filter(initiator=actor)
    configured_query = ApprovalTask.objects.filter(
        Q(instance__approval_type="PROJECT_QUOTATION", instance__object_id__in=quote_ids)
        | Q(pk__in=amendments.values("pk"))
    )
    if task_id is not None:
        configured_query = configured_query.filter(pk=task_id)
    quotation_ids = _quotation_policy_task_ids(actor, tab, authorization, configured_query)
    if task_types is None or "RECRUITMENT_REQUEST" in task_types:
        recruitment = ApprovalTask.objects.filter(
            instance__approval_type="RECRUITMENT_REQUEST",
            instance__object_id__in=hr_services.recruitment_task_scope(
                actor, tab=tab, authorization=authorization
            ),
        )
        if tab == "PENDING":
            recruitment = recruitment.filter(status="PENDING")
        elif tab == "HANDLED":
            recruitment = recruitment.filter(handled_by=actor).exclude(status="PENDING")
        else:
            recruitment = recruitment.filter(initiator=actor)
    else:
        recruitment = ApprovalTask.objects.none()
    renewals = (
        _renewal_tasks(actor, tab, authorization)
        if task_types is None or "HR_CONTRACT_RENEWAL" in task_types
        else ApprovalTask.objects.none()
    )
    training = (
        hr_services.training_task_ids(actor, tab=tab)
        if task_types is None or "HR_PROJECT_TRAINING" in task_types
        else []
    )
    onboarding = ApprovalTask.objects.none()
    if tab == "PENDING" and (task_types is None or "HR_ONBOARDING_FOLLOWUP" in task_types):
        onboarding = ApprovalTask.objects.filter(
            instance__approval_type="HR_ONBOARDING_FOLLOWUP",
            instance__object_id__in=hr_services.onboarding_followup_scope(actor),
            status="PENDING",
        )
    if tab == "HANDLED" and (task_types is None or "HR_ONBOARDING_FOLLOWUP" in task_types):
        completed = ApprovalTask.objects.filter(
            instance__approval_type="HR_ONBOARDING_FOLLOWUP", handled_by=actor
        ).exclude(status="PENDING")
        if completed.exists():
            onboarding = completed.filter(
                instance__object_id__in=hr_services.onboarding_followup_scope(actor, history=True)
            )
    trials = ApprovalTask.objects.none()
    if tab in {"INITIATED", "HANDLED"}:
        trials = progress.trial_history(actor, tab, authorization)
    if task_id is not None:
        renewals = renewals.filter(pk=task_id)
    return ApprovalTask.objects.filter(
        Q(pk__in=recruitment.values("pk"))
        | Q(pk__in=initiation.values("pk"))
        | Q(pk__in=quotes.values("pk"))
        | Q(pk__in=acceptances.values("pk"))
        | Q(pk__in=outputs.values("pk"))
        | Q(pk__in=month_attendance.values("pk"))
        | Q(
            pk__in=amendments.filter(
                Q(details__snapshot__quotation_policy__isnull=True)
                | Q(details__snapshot__quotation_policy=None),
                quotation_policy_version__isnull=True,
            ).values("pk")
        )
        | Q(pk__in=quotation_ids)
        | Q(pk__in=renewals.values("pk"))
        | Q(instance__approval_type="HR_PROJECT_TRAINING", pk__in=training)
        | Q(pk__in=onboarding.values("pk"))
        | Q(pk__in=trials.values("pk"))
    ).select_related("instance", "quotation_policy_version__policy")


def _amendment_tasks(actor, tab, authorization):
    from modules.annotation import services as annotation_services

    ids = annotation_services.quotation_amendment_task_scope(
        actor, review=tab != "INITIATED", authorization=authorization
    )
    rows = ApprovalTask.objects.filter(
        instance__approval_type="PROJECT_QUOTATION_AMENDMENT",
        instance__object_id__in=ids,
    )
    if tab == "PENDING":
        return rows.filter(status="PENDING").exclude(initiator=actor)
    if tab == "HANDLED":
        return rows.filter(handled_by=actor).exclude(status="PENDING")
    return rows.filter(initiator=actor)


def _renewal_tasks(actor, tab, authorization):
    """Return renewal confirmation tasks for the current employee/PM identity."""
    from modules.hr.models import ContractRenewal, Person
    from modules.hr.services import renewal_confirmer_id, renewal_person_id

    person_id = authorization.get("person_id")
    if not person_id:
        return ApprovalTask.objects.none()
    rows = ApprovalTask.objects.filter(instance__approval_type="HR_CONTRACT_RENEWAL")
    if tab == "HANDLED":
        return rows.filter(handled_by=actor).exclude(status="PENDING")
    if tab != "PENDING":
        return rows.filter(initiator=actor)

    pending = rows.filter(status="PENDING").exclude(initiator=actor)
    renewals = ContractRenewal.objects.filter(
        pk__in=pending.values("instance__object_id"), status="ACTIVE", details__stage="待PM确认"
    ).only("details")
    by_employee = {}
    for renewal in renewals:
        details = renewal.details
        round_no = (
            details.get("round_no") or details.get("round") or details.get("current_round") or 1
        )
        employee_decision = details.get("employee_decision") or details.get("employee_opinion")
        discovery = details.get("discovery") or {}
        if (
            employee_decision != "同意续签"
            or details.get("employee_decision_round", round_no) != round_no
            or not isinstance(discovery, dict)
            or discovery.get("state") not in (None, "eligible")
            or discovery.get("issues")
            or not isinstance(details.get("assigned_confirmer") or {}, dict)
        ):
            continue
        try:
            employee_id = renewal_person_id(details)
            task_round = int(round_no)
        except (TypeError, ValueError, OverflowError):
            continue
        if employee_id is not None:
            by_employee.setdefault(employee_id, []).append((renewal, task_round))

    by_round = {}
    employees = Person.objects.only("manager_id").in_bulk(by_employee)
    for employee_id, employee in employees.items():
        for renewal, task_round in by_employee[employee_id]:
            if renewal_confirmer_id(renewal, employee) == person_id:
                by_round.setdefault(task_round, []).append(renewal.pk)

    eligible = Q(pk__in=[])
    for task_round, renewal_ids in by_round.items():
        eligible |= Q(round=task_round, instance__object_id__in=renewal_ids)
    return pending.filter(eligible)


def _pending_approval_count(actor, authorization):
    from django.conf import settings

    # Legacy visibility may reject the reader even when no pending task exists.
    if not authorization["granular"] or not actor.is_active:
        return _todo_query(actor, "PENDING", authorization).count()

    task_types = set(
        ApprovalTask.objects.filter(
            status="PENDING", instance__approval_type__in=FIXED_BUSINESS_OBJECTS
        )
        .order_by()
        .values_list("instance__approval_type", flat=True)
        .distinct()
    )
    # Enabled training validates the actor and routes via the reminder's task FK.
    if settings.HR_ONBOARDING_ENABLED:
        task_types.add("HR_PROJECT_TRAINING")
    if not task_types:
        return 0
    return _todo_query(
        actor,
        "PENDING",
        authorization,
        include_initiation="PROJECT_INITIATION" in task_types,
        task_types=task_types,
    ).count()


def _todo_snapshot(approval_type, details, *, granular):
    snapshot = details.get("snapshot", {}) if isinstance(details, dict) else {}
    if approval_type != "HR_CONTRACT_RENEWAL" or not granular:
        return snapshot
    if not isinstance(snapshot, dict):
        return {}
    return {
        key: value
        for key, value in snapshot.items()
        if type(value) is _RENEWAL_SNAPSHOT_TYPES.get(key)
    }


def _hydrate_onboarding_meta(tasks):
    from modules.hr import services as hr_services

    ids = [
        task.instance.object_id
        for task in tasks
        if task.instance.approval_type == "HR_ONBOARDING_FOLLOWUP" and task.instance.object_id
    ]
    return hr_services.onboarding_followup_metadata(ids) if ids else {}


def _apply_approval_filters(query, *, actor=None, search="", task_type=""):
    from modules.hr import services as hr_services

    kind = task_type.strip()
    if kind == "PROJECT_SUBPROJECT":
        query = query.filter(
            instance__approval_type="PROJECT_INITIATION",
            details__snapshot__project_type="SUBPROJECT",
        )
    elif kind == "PROJECT_INITIATION":
        # A missing JSON key is SQL NULL; negating equality alone drops ordinary snapshots.
        query = query.filter(instance__approval_type="PROJECT_INITIATION").exclude(
            details__snapshot__project_type__isnull=False,
            details__snapshot__project_type="SUBPROJECT",
        )
    elif kind:
        query = query.filter(instance__approval_type=kind)
    term = search.strip()
    if term:
        match = (
            Q(details__snapshot__project_name__icontains=term)
            | Q(details__snapshot__project_code__icontains=term)
            | Q(details__snapshot__customer_name__icontains=term)
            | Q(details__snapshot__initiator_name__icontains=term)
            | Q(details__snapshot__person_name__icontains=term)
            | Q(details__snapshot__employee_no__icontains=term)
            | Q(details__snapshot__title__icontains=term)
        )
        if (
            actor is not None
            and query.filter(instance__approval_type="HR_ONBOARDING_FOLLOWUP").exists()
        ):
            onboarding_ids = hr_services.onboarding_followup_search_ids(actor, term)
            if onboarding_ids:
                match |= Q(
                    instance__approval_type="HR_ONBOARDING_FOLLOWUP",
                    instance__object_id__in=onboarding_ids,
                )
        query = query.filter(match)
    return query


def _todo_result(actor, task, *, can_review, authorization, onboarding_meta=None):
    from datetime import datetime, time
    from zoneinfo import ZoneInfo

    from django.utils import timezone

    from .routing import task_assignment_metadata

    snapshot = dict(
        _todo_snapshot(
            task.instance.approval_type, task.details, granular=authorization["granular"]
        )
    )
    is_renewal = task.instance.approval_type == "HR_CONTRACT_RENEWAL"
    is_training = task.instance.approval_type == "HR_PROJECT_TRAINING"
    is_onboarding = task.instance.approval_type == "HR_ONBOARDING_FOLLOWUP"
    if is_onboarding:
        meta = (
            onboarding_meta.get(task.instance.object_id)
            if onboarding_meta is not None
            else _hydrate_onboarding_meta([task]).get(task.instance.object_id)
        )
        if meta:
            for key in (
                "title",
                "person_name",
                "employee_no",
                "initiator_name",
                "initiator_department",
            ):
                if meta.get(key):
                    snapshot[key] = meta[key]
    deadline = (
        datetime.combine(
            datetime.strptime(snapshot["deadline_on"], "%Y-%m-%d").date(),
            time(18),
            ZoneInfo("Asia/Shanghai"),
        )
        if is_training
        else None
    )
    return {
        **task_assignment_metadata(actor, task, authorization=authorization),
        **progress.display(task),
        "type": (
            "PROJECT_SUBPROJECT"
            if task.instance.approval_type == "PROJECT_INITIATION"
            and snapshot.get("project_type") == "SUBPROJECT"
            else task.instance.approval_type
        ),
        "overdue": bool(deadline and task.status == "PENDING" and timezone.now() > deadline),
        "remaining_count": snapshot.get("remaining_count") if is_training else None,
        "customer_name": snapshot.get("customer_name", ""),
        "initiator_name": snapshot.get("initiator_name", ""),
        "initiator_department_name": snapshot.get("initiator_department", ""),
        "id": task.pk,
        "recruitment_request_id": task.instance.object_id
        if task.instance.approval_type == "RECRUITMENT_REQUEST"
        else None,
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
        "project_id": snapshot.get("project_id"),
        "attendance_month_change_id": task.instance.object_id
        if task.instance.approval_type == "PM_MONTH_ATTENDANCE"
        else None,
        "output_request_id": task.instance.object_id
        if task.instance.approval_type == "PROJECT_OUTPUT_BACKFILL"
        else None,
        "renewal_id": task.instance.object_id if is_renewal else None,
        "status": task.status,
        "round": task.round,
        "title": (
            f"续签确认：{snapshot.get('person_name', '待核对人员')}"
            if is_renewal
            else snapshot.get("title", "入职跟进")
            if is_onboarding
            else snapshot.get("project_name", "立项申请")
        ),
        "initiator_id": task.initiator_id,
        "created_at": task.created_at,
        "handled_at": task.handled_at,
        "history_only": task.instance.approval_type == "TRIAL_FAILURE_CONFIRM",
        "can_review": task.status == "PENDING"
        and not is_onboarding
        and (task.instance.approval_type == "RECRUITMENT_REQUEST" or task.initiator_id != actor.pk)
        and can_review,
    }


def todos(
    actor,
    *,
    tab="PENDING",
    offset=0,
    limit=50,
    search="",
    task_type="",
    handler="",
    result="",
    initiator="",
    date_from=None,
    date_to=None,
):
    from ninja.errors import HttpError

    authorization = _read_authorization(actor)
    if date_from and date_to and date_from > date_to:
        raise HttpError(422, "起始日期不能晚于结束日期")
    if tab == "TEAM_HANDLED":
        rows = progress.team_history(actor, authorization)
    else:
        rows = _todo_query(actor, tab, authorization)
    if tab == "INITIATED":
        delegated = progress.represented_tasks(actor, authorization)
        rows = ApprovalTask.objects.filter(
            Q(pk__in=rows.values("pk")) | Q(pk__in=delegated.values("pk"))
        ).select_related("instance", "quotation_policy_version__policy")
    if handler:
        rows = rows.filter(progress__handled_by_name__icontains=handler)
    if result:
        rows = rows.filter(status__in=progress.result_status_aliases(result))
    if initiator:
        rows = rows.filter(details__snapshot__initiator_name__icontains=initiator)
    when = "handled_at" if tab in ("TEAM_HANDLED", "HANDLED") else "created_at"
    if date_from:
        rows = rows.filter(**{f"{when}__date__gte": date_from})
    if date_to:
        rows = rows.filter(**{f"{when}__date__lte": date_to})
    query = _apply_approval_filters(
        rows,
        actor=actor,
        search=search,
        task_type=task_type,
    ).order_by("-id")
    extras = {}
    if tab in {"HANDLED", "TEAM_HANDLED"}:
        count, page, extras = progress.combined_history(
            actor,
            query,
            tab=tab,
            offset=offset,
            limit=limit,
            search=search,
            task_type=task_type,
            handler=handler,
            initiator=initiator,
            result=result,
            date_from=date_from,
            date_to=date_to,
        )
    else:
        count = query.count()
        page = list(query[offset : offset + limit])
    onboarding_meta = _hydrate_onboarding_meta(page)
    result_page = {
        "count": count,
        # The pending query already applies current reviewer eligibility, data
        # scope and self-review exclusion for both fixed business types.
        "items": [
            _todo_result(
                actor,
                row,
                can_review=tab == "PENDING",
                authorization=authorization,
                onboarding_meta=onboarding_meta,
            )
            for row in page
        ],
    }
    for index, work in extras.items():
        result_page["items"].insert(index, work)
    return result_page


_EXTRA_INBOX_TYPES = {
    "PERSONNEL_CONFIRM": "PERSONNEL_CONFIRM",
    "PERSONNEL_BACKFILL": "PERSONNEL_BACKFILL",
    "PERSONNEL_RETURN": "PERSONNEL_RETURN",
    "PENDING_QUOTATION": "PROJECT_QUOTATION",
}


@authorization_read_scope
def pending_inbox(actor, *, offset=0, limit=50, search="", task_type=""):
    from datetime import UTC, datetime

    from modules.annotation.services import (
        quotation_pending_inbox_items,
        scheduling_pending_inbox_items,
    )

    authorization = _read_authorization(actor)
    kind = task_type.strip()
    term = search.strip()
    if kind in _EXTRA_INBOX_TYPES:
        approvals = ApprovalTask.objects.none()
        extra_kind = _EXTRA_INBOX_TYPES[kind]
    else:
        approvals = _apply_approval_filters(
            _todo_query(actor, "PENDING", authorization),
            actor=actor,
            search=term,
            task_type=kind,
        ).order_by("-created_at", "-pk")
        extra_kind = None
    if kind and extra_kind is None:
        raw_extras = ()
    else:
        raw_extras = (
            *scheduling_pending_inbox_items(actor),
            *quotation_pending_inbox_items(actor, authorization=authorization),
        )
    needle = term.casefold()
    extras = {}
    for item in raw_extras:
        if extra_kind and item["kind"] != extra_kind:
            continue
        if needle:
            haystack = " ".join(
                str(item.get(field) or "")
                for field in ("title", "project_name", "person_name", "reason_label")
            ).casefold()
            if needle not in haystack:
                continue
        extras[item["key"]] = item
    count = approvals.count() + len(extras)
    if offset >= count:
        return {"count": count, "items": []}

    # Even if all extra items rank first, these approvals precede the requested page.
    skip = max(0, offset - len(extras))
    ranked = [
        (created, pk, f"APPROVAL:{pk}")
        for pk, created in approvals.values_list("pk", "created_at")[skip : offset + limit]
    ]
    earliest = datetime.min.replace(tzinfo=UTC)
    ranked.extend((item["created_at"] or earliest, 0, key) for key, item in extras.items())
    ranked.sort(reverse=True)
    page = ranked[offset - skip : offset - skip + limit]
    tasks = approvals.in_bulk([pk for _, pk, _ in page if pk])
    onboarding_meta = _hydrate_onboarding_meta(tasks.values())
    items = []
    for _, pk, key in page:
        if not pk:
            items.append({**extras[key], "approval": None})
        elif pk in tasks:
            # Hydrate through the same visible PENDING query if an item changed mid-read.
            approval = _todo_result(
                actor,
                tasks[pk],
                can_review=True,
                authorization=authorization,
                onboarding_meta=onboarding_meta,
            )
            items.append(
                {
                    "key": key,
                    "kind": "APPROVAL",
                    "title": approval["title"],
                    "created_at": approval["created_at"],
                    "target_url": f"/todos/{pk}",
                    "approval": approval,
                    "project_name": "",
                    "person_name": "",
                    "period_summary": "",
                    "hours_summary": "",
                    "reason_label": "",
                }
            )
    return {"count": count, "items": items}


@authorization_read_scope
def todo_count_summary(actor):
    from modules.annotation.services import (
        invoice_todo_count,
        operating_issue_count,
        pending_startup_count,
        personnel_schedule_todo_counts,
        quotation_todo_count,
        signing_todo_count,
    )

    authorization = _read_authorization(actor)
    approvals = _pending_approval_count(actor, authorization)
    invoice = invoice_todo_count(actor, authorization=authorization)
    operating = operating_issue_count(actor, authorization=authorization)
    startup = pending_startup_count(actor, authorization=authorization)
    personnel = personnel_schedule_todo_counts(actor, authorization=authorization)
    signing = signing_todo_count(actor, authorization=authorization)
    quotation = quotation_todo_count(actor, authorization=authorization)
    personnel_inbox = personnel["confirm"] + personnel["backfill"] + personnel["returns"]
    total = (
        approvals + invoice + operating + startup + sum(personnel.values()) + signing + quotation
    )
    return {
        "count": total,
        "approval": approvals + personnel_inbox + quotation,
        "invoice": invoice,
        "operating": operating,
        "project_work": startup + personnel["coordination"],
        "signing": signing,
        "quotation": quotation,
        "personnel_confirm": personnel["confirm"],
        "personnel_backfill": personnel["backfill"],
        "personnel_return": personnel["returns"],
        "personnel_coordination": personnel["coordination"],
    }


@authorization_read_scope
def todo_count(actor):
    return {"count": todo_count_summary(actor)["count"]}


def project_manager_todos(actor, *, pm_id=None, offset=0, limit=20):
    """Explicit PMO supervision evaluates real PM queues, without changing action authority."""
    from ninja.errors import HttpError

    from modules.annotation.services import (
        operating_supervision_business_todos,
        operating_supervision_managers,
    )
    from modules.iam.models import UserPersonLink

    if offset < 0 or not 1 <= limit <= 200:
        raise HttpError(422, "分页范围不合法")
    managers = operating_supervision_managers(actor, pm_id=pm_id)
    names = {row["pm_id"]: row["pm__name"] for row in managers}
    links = list(
        UserPersonLink.objects.filter(
            person_id__in=names,
            user__is_active=True,
            user__is_integration_principal=False,
            user__integration_authorities__isnull=True,
        ).select_related("user")
    )
    business = operating_supervision_business_todos(actor, pm_id=pm_id, managers=managers)
    approval_count, approvals = _supervision_approval_rows(links, names, limit=offset + limit)
    rows = sorted([*approvals, *business], key=lambda row: (row["created_at"], row["id"]))
    return {"count": approval_count + len(business), "items": rows[offset : offset + limit]}


def _supervision_approval_rows(links, names, *, limit):
    """Batch each real PM's authority, then page the union of their scoped queues."""
    from django.core.exceptions import PermissionDenied
    from django.db.models import BigIntegerField, CharField, Q, Value
    from django.db.models.functions import Cast, Concat

    from modules.iam.services import (
        active_person_ids,
        business_permissions_enabled,
        project_authorization_summaries,
    )

    from .quotation_routing import _quotation_task_facts, quotation_task_access_projection

    queue = ApprovalTask.objects.filter(
        status="PENDING", instance__approval_type__in=FIXED_BUSINESS_OBJECTS
    ).exclude(instance__approval_type="PROJECT_INITIATION")
    types = set(queue.values_list("instance__approval_type", flat=True).distinct())
    if not types or not links:
        return 0, []
    pending = list(
        queue.filter(
            Q(quotation_policy_version__isnull=False)
            | Q(details__snapshot__quotation_composite=True)
            | (
                Q(details__snapshot__quotation_policy__isnull=False)
                & ~Q(details__snapshot__quotation_policy=None)
            ),
            instance__approval_type__in=["PROJECT_QUOTATION", "PROJECT_QUOTATION_AMENDMENT"],
        ).select_related("instance", "quotation_policy_version__policy")
    )
    granular = business_permissions_enabled()
    actors = [link.user for link in links]
    summaries = project_authorization_summaries(
        actors, granular=granular, permission_codes=READ_PERMISSION_CODES
    )
    people = active_person_ids(actors)
    facts = _quotation_task_facts(pending)
    recruitment = {}
    if "RECRUITMENT_REQUEST" in types:
        from modules.hr.services import recruitment_manager_eligibilities

        recruitment = recruitment_manager_eligibilities(actors)
    parts = []
    count = 0
    page = []

    def collect():
        nonlocal count, page
        union = parts[0].union(*parts[1:], all=True)
        count += union.count()
        page = sorted(
            [*page, *union.order_by("created_at", "supervision_id")[:limit]],
            key=lambda row: (row["created_at"], row["supervision_id"]),
        )[:limit]
        parts.clear()

    for link in links:
        auth = {
            **summaries[link.user_id],
            "granular": granular,
            "person_id": people.get(link.user_id),
            "actor": link.user,
            "recruitment_manager_eligible": recruitment.get(link.user_id, False),
        }
        auth["_quotation_access"] = quotation_task_access_projection(
            link.user, pending, authorization=auth, facts=facts
        )
        try:
            scoped_tasks = _todo_query(
                link.user, "PENDING", auth, include_initiation=False, task_types=types
            )
        except PermissionDenied:
            continue
        tasks = (
            scoped_tasks.filter(
                status="PENDING",
                instance__approval_type__in=types,
            )
            .annotate(
                supervision_id=Concat(Value(f"{link.person_id}:"), Cast("pk", CharField())),
                supervision_pm=Value(link.person_id, output_field=BigIntegerField()),
            )
            .order_by()
            .values(
                "supervision_id",
                "supervision_pm",
                "pk",
                "instance__approval_type",
                "instance__object_id",
                "details",
                "created_at",
                "status",
            )
        )
        parts.append(tasks)
        if len(parts) == _SUPERVISION_MANAGER_CHUNK:
            collect()
    if parts:
        collect()
    from modules.hr import services as hr_services

    onboarding_ids = [
        task["instance__object_id"]
        for task in page
        if task["instance__approval_type"] == "HR_ONBOARDING_FOLLOWUP"
        and task["instance__object_id"]
    ]
    onboarding_meta = (
        hr_services.onboarding_followup_metadata(onboarding_ids) if onboarding_ids else {}
    )
    rows = []
    for task in page:
        pm = task["supervision_pm"]
        approval_type = task["instance__approval_type"]
        snapshot = _todo_snapshot(approval_type, task["details"], granular=granular)
        row_type = (
            "PROJECT_SUBPROJECT"
            if approval_type == "PROJECT_INITIATION"
            and snapshot.get("project_type") == "SUBPROJECT"
            else approval_type
        )
        if approval_type == "HR_CONTRACT_RENEWAL":
            title = f"续签确认：{snapshot.get('person_name', '待核对人员')}"
        elif approval_type == "HR_ONBOARDING_FOLLOWUP":
            meta = onboarding_meta.get(task["instance__object_id"]) or {}
            title = meta.get("title") or snapshot.get("title") or "入职跟进"
        elif approval_type == "HR_PROJECT_TRAINING":
            title = snapshot.get("project_name") or "项目培训评定"
        elif approval_type == "RECRUITMENT_REQUEST":
            title = snapshot.get("project_name") or snapshot.get("title") or "招聘提报审批"
        else:
            title = snapshot.get("project_name", "待审核事项")
        rows.append(
            {
                "id": task["supervision_id"],
                "task_id": task["pk"],
                "source": "APPROVAL",
                "owner_basis": "REVIEWER",
                "pm_id": pm,
                "pm_name": names[pm],
                "type": row_type,
                "title": title,
                "created_at": task["created_at"],
                "status": task["status"],
                "can_review": False,
                "target_url": f"/todos/{task['pk']}",
            }
        )
    return count, rows


def _task_review_history(task):
    """Project immutable decisions only for the task already authorized by todo_detail."""
    from modules.iam.services import attach_user_names

    from ..models import ApprovalAction

    rows = [
        {
            "round": action.round,
            "decision": action.decision,
            "reviewer_id": action.actor_id,
            "decided_at": action.decided_at,
            "reason": action.reason,
        }
        for action in ApprovalAction.objects.filter(
            instance_id=task.instance_id,
            round=task.round,
            decision__in=("APPROVED", "RETURNED"),
        ).order_by("decided_at", "pk")
    ]
    return attach_user_names(rows, id_field="reviewer_id", name_field="reviewer_name")


def _readonly_progress(actor, task, authorization):
    from ..models import ApprovalAction

    action = ApprovalAction.objects.filter(instance=task.instance, round=task.round).first()
    result = _todo_result(actor, task, can_review=False, authorization=authorization)
    return {
        **result,
        "application": None,
        "history_only": True,
        "submitted_snapshot": {},
        "candidates": [],
        "can_reassign": False,
        "decision_reason": action.reason if action else "",
    }


def _get_todo_task(task_id):
    return get_object_or_404(
        ApprovalTask.objects.select_related("instance"),
        Q(instance__approval_type__in=FIXED_BUSINESS_OBJECTS)
        | (Q(instance__approval_type="TRIAL_FAILURE_CONFIRM") & ~Q(status="PENDING")),
        pk=task_id,
    )


def _can_read_trial_history(actor, task, auth):
    """Apply the same current grants to a retired task and its progress entry."""
    if task.initiator_id == actor.pk or (
        auth["person_id"] and task.progress.get("represented_pm_id") == auth["person_id"]
    ):
        tab = "INITIATED"
    elif task.handled_by_id == actor.pk:
        tab = "HANDLED"
    else:
        return progress.team_history(actor, auth, task_id=task.pk).exists()
    return progress.trial_history(actor, tab, auth).filter(pk=task.pk).exists()


def todo_detail(actor, task_id, *, for_cli=False):
    from django.core.exceptions import PermissionDenied

    from modules.annotation import services as annotation_services

    task = _get_todo_task(task_id)
    authorization = _read_authorization(actor)
    if task.instance.approval_type == "TRIAL_FAILURE_CONFIRM":
        if not _can_read_trial_history(actor, task, authorization):
            raise PermissionDenied
        return _readonly_progress(actor, task, authorization)
    if (
        authorization["person_id"]
        and task.progress.get("represented_pm_id") == authorization["person_id"]
        and progress.represented_tasks(actor, authorization).filter(pk=task.pk).exists()
    ):
        return _readonly_progress(actor, task, authorization)
    if task.status != "PENDING" and task.instance.approval_type != "HR_CONTRACT_RENEWAL":
        handled_followup = (
            task.instance.approval_type == "HR_ONBOARDING_FOLLOWUP"
            and task.handled_by_id == actor.pk
        )
        if handled_followup or (task.initiator_id != actor.pk and task.handled_by_id != actor.pk):
            history = progress.team_history(actor, authorization, task_id=task_id).exists()
            if handled_followup:
                from modules.hr import services as hr_services

                history = (
                    hr_services.onboarding_followup_scope(actor, history=True)
                    .filter(pk=task.instance.object_id)
                    .exists()
                )
            if history:
                return _readonly_progress(actor, task, authorization)
    if task.instance.approval_type == "HR_ONBOARDING_FOLLOWUP":
        from modules.hr import services as hr_services

        if task.status != "PENDING":
            raise PermissionDenied
        return {
            **_todo_result(actor, task, can_review=False, authorization=authorization),
            "onboarding_id": hr_services.onboarding_followup_detail(actor, task.instance.object_id),
            "application": None,
            "submitted_snapshot": task.details.get("snapshot", {}),
        }
    if task.instance.approval_type == "HR_CONTRACT_RENEWAL":
        from modules.hr import services as hr_services

        pending = _renewal_tasks(actor, "PENDING", authorization).filter(pk=task_id).exists()
        handled = _renewal_tasks(actor, "HANDLED", authorization).filter(pk=task_id).exists()
        initiated = _renewal_tasks(actor, "INITIATED", authorization).filter(pk=task_id).exists()
        if not pending and not handled and not initiated:
            raise PermissionDenied
        renewal = hr_services.contract_renewal_todo_detail(actor, task.instance.object_id)
        return {
            **_todo_result(actor, task, can_review=pending, authorization=authorization),
            "renewal": hr_services.restricted_renewal_detail(renewal) if for_cli else renewal,
            "submitted_snapshot": _todo_snapshot(
                task.instance.approval_type,
                task.details,
                granular=for_cli or authorization["granular"],
            ),
        }
    if task.instance.approval_type == "HR_PROJECT_TRAINING":
        from modules.hr import services as hr_services

        detail = hr_services.training_reminder_detail(
            actor, task.instance.object_id, task_id=task.pk
        )
        return {
            **_todo_result(
                actor,
                task,
                can_review=task.status == "PENDING" and bool(detail["items"]),
                authorization=authorization,
            ),
            "training": detail,
            "remaining_count": detail["remaining_count"],
            "submitted_snapshot": task.details.get("snapshot", {}),
        }
    if task.instance.approval_type == "RECRUITMENT_REQUEST":
        from modules.hr import services as hr_services

        if for_cli:
            detail = hr_services.read_recruitment_request_detail(actor, task.instance.object_id)
        else:
            detail = hr_services.recruitment_request_detail(actor, task.instance.object_id)
            task.refresh_from_db()
        return {
            **_todo_result(
                actor,
                task,
                can_review=detail["capabilities"]["can_review"] and task.round == detail["version"],
                authorization=authorization,
            ),
            "application": None,
            "submitted_snapshot": task.details.get("snapshot", {}),
            "recruitment_request": detail,
        }
    detail_query = (
        _initiation_query if task.instance.approval_type == "PROJECT_INITIATION" else _todo_query
    )
    pending = (
        detail_query(actor, "PENDING", authorization, task_id=task_id).filter(pk=task_id).exists()
    )
    if not pending and not any(
        detail_query(actor, tab, authorization, task_id=task_id).filter(pk=task_id).exists()
        for tab in ("HANDLED", "INITIATED")
    ):
        raise PermissionDenied
    if not pending and task.progress.get("represented_pm_id") and task.handled_by_id != actor.pk:
        return _readonly_progress(actor, task, authorization)
    can_review = (
        pending
        if authorization["granular"]
        or task.instance.approval_type
        in {"PROJECT_QUOTATION", "PROJECT_ACCEPTANCE", "PROJECT_QUOTATION_AMENDMENT"}
        else authorization["reviewer_eligible"]
    )
    if task.instance.approval_type == "PM_MONTH_ATTENDANCE":
        return {
            **_todo_result(actor, task, can_review=pending, authorization=authorization),
            "attendance_month_change": annotation_services.attendance_month_review_request_detail(
                actor, task.instance.object_id
            ),
            "submitted_snapshot": task.details.get("snapshot", {}),
        }
    if task.instance.approval_type == "PROJECT_OUTPUT_BACKFILL":
        return {
            **_todo_result(actor, task, can_review=pending, authorization=authorization),
            "output_request": annotation_services.output_backfill_request_detail(
                actor, task.instance.object_id
            ),
            "submitted_snapshot": task.details.get("snapshot", {}),
        }
    if task.instance.approval_type == "PROJECT_QUOTATION":
        return {
            **_todo_result(actor, task, can_review=can_review, authorization=authorization),
            "quotation": annotation_services.quotation_detail(
                actor, task.instance.object_id, authorization=authorization
            ),
            "submitted_snapshot": task.details.get("snapshot", {}),
        }
    if task.instance.approval_type == "PROJECT_QUOTATION_AMENDMENT":
        amendment = annotation_services.quotation_amendment_detail(actor, task.instance.object_id)
        return {
            **_todo_result(actor, task, can_review=can_review, authorization=authorization),
            "amendment": amendment,
            "submitted_snapshot": {
                **task.details.get("snapshot", {}),
                "history": amendment["history"],
            },
        }
    if task.instance.approval_type == "PROJECT_ACCEPTANCE":
        return {
            **_todo_result(actor, task, can_review=can_review, authorization=authorization),
            "acceptance": annotation_services.acceptance_detail(
                actor, task.instance.object_id, authorization=authorization
            ),
            "submitted_snapshot": task.details.get("snapshot", {}),
        }
    if task.instance.approval_type != "PROJECT_INITIATION":
        raise Http404
    if (
        task.routing_version_id
        or task.quotation_policy_version_id
        or task.details.get("snapshot", {}).get("quotation_composite")
    ) and task.status != "PENDING":
        return {
            **_todo_result(actor, task, can_review=False, authorization=authorization),
            "application": None,
            "review_history": _task_review_history(task),
            "submitted_snapshot": task.details.get("snapshot", {}),
        }
    application = annotation_services.application_detail(
        actor, task.instance.object_id, authorization=authorization
    )
    snapshot = dict(task.details.get("snapshot", {}))
    if not snapshot.get("pm_name"):
        snapshot["pm_name"] = application["snapshot"].get("pm_name", "姓名未维护")
    return {
        **_todo_result(actor, task, can_review=can_review, authorization=authorization),
        "application": application,
        "submitted_snapshot": snapshot,
    }


@transaction.atomic
def review_todo(actor, task_id, data):
    from django.core.exceptions import PermissionDenied

    task = _get_todo_task(task_id)
    if task.instance.approval_type != "PROJECT_INITIATION" and (
        data.get("business_changes") is not None or data.get("edit_reason")
    ):
        from ninja.errors import HttpError

        raise HttpError(422, "仅立项审核可修改申请资料")
    if task.instance.approval_type == "RECRUITMENT_REQUEST":
        from modules.hr import services as hr_services

        return hr_services.review_recruitment_request(
            actor,
            task.instance.object_id,
            {
                "version": data["version"],
                "decision": "APPROVED" if data["decision"] == "APPROVE" else "REJECTED",
                "reason": data.get("reason", ""),
                "idempotency_key": str(
                    data.get("idempotency_key") or f"todo-{task_id}-{data['version']}"
                ),
            },
            task_id=task_id,
        )
    if task.instance.approval_type == "HR_CONTRACT_RENEWAL":
        from modules.hr import services as hr_services

        detail = todo_detail(actor, task_id)
        if not detail["can_review"]:
            raise PermissionDenied
        return hr_services.record_contract_renewal_pm_decision(
            actor,
            task.instance.object_id,
            decision="approve" if data["decision"] == "APPROVE" else "not_renewed",
            expected_round=task.round,
            expected_version=data["version"],
            reason=data.get("reason", ""),
        )
    from modules.annotation import services as annotation_services
    from modules.organization.services import lock_structure_mutation

    if task.instance.approval_type == "PM_MONTH_ATTENDANCE":
        from ninja.errors import HttpError

        if data.get("period_start") is not None or data.get("period_end") is not None:
            raise HttpError(422, "出勤审批不能修改月份或时限")
        return annotation_services.review_attendance_month_change(
            actor,
            task.instance.object_id,
            {key: data.get(key) for key in ("version", "decision", "reason", "idempotency_key")},
            task_id=task_id,
        )
    lock_structure_mutation()
    if task.instance.approval_type == "PROJECT_INITIATION":
        from modules.annotation.models import ProjectInitiationRequest

        if ProjectInitiationRequest.objects.filter(
            pk=task.instance.object_id, project_type="SUBPROJECT"
        ).exists():
            from ninja.errors import HttpError

            if data.get("period_start") is not None or data.get("period_end") is not None:
                raise HttpError(422, "子项目审核不能修改日期")
            return annotation_services.review_subproject_application(
                actor,
                task.instance.object_id,
                {
                    key: data[key]
                    for key in (
                        "version",
                        "decision",
                        "reason",
                        "idempotency_key",
                        "business_changes",
                        "edit_reason",
                    )
                    if key in data and data[key] is not None
                },
                task_id=task_id,
            )
    detail = todo_detail(actor, task_id)
    if not detail["can_review"]:
        raise PermissionDenied
    if detail["type"] == "HR_PROJECT_TRAINING":
        from ninja.errors import HttpError

        raise HttpError(422, "请逐人完成项目培训评定")
    if detail["type"] == "PROJECT_OUTPUT_BACKFILL":
        if data.get("period_start") is not None or data.get("period_end") is not None:
            from ninja.errors import HttpError

            raise HttpError(422, "补采审核不能修改日期")
        return annotation_services.review_output_sync(
            actor,
            detail["output_request_id"],
            {key: data[key] for key in ("version", "decision", "reason")},
            task_id=task_id,
        )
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
                "tax_basis": data.get("tax_basis"),
                "tax_amount": data.get("tax_amount"),
            },
            task_id=task_id,
        )
    if detail["type"] != "PROJECT_INITIATION":
        raise Http404
    return annotation_services.review_application(
        actor,
        detail["application_id"],
        {
            key: data[key]
            for key in (
                "version",
                "decision",
                "reason",
                "idempotency_key",
                "business_changes",
                "edit_reason",
            )
            if key in data and data[key] is not None
        },
        task_id=task_id,
    )


@authorization_read_scope
def approval_progress(actor, *, kind, object_id):
    """Object pages share the same live task checks as notification links."""
    from django.core.exceptions import PermissionDenied

    from modules.annotation import services as projects
    from modules.annotation.models import ProjectTrial

    auth = _read_authorization(actor)
    rows = (
        ApprovalTask.objects.filter(instance__approval_type=kind, instance__object_id=object_id)
        .select_related("instance", "quotation_policy_version__policy")
        .order_by("-round")
    )
    if kind == "TRIAL_FAILURE_CONFIRM":
        rows = rows.exclude(status="PENDING")
    if not rows.exists():
        return {"count": 0, "items": []}
    if kind == "TRIAL_FAILURE_CONFIRM":
        project_id = get_object_or_404(ProjectTrial, pk=object_id).project_id
        projects.trial_detail(actor, project_id)
        items = [
            _readonly_progress(actor, task, auth)
            for task in rows
            if _can_read_trial_history(actor, task, auth)
        ]
        return {"count": len(items), "items": items}
    checks = {
        "PROJECT_INITIATION": projects.application_detail,
        "PROJECT_QUOTATION": projects.quotation_detail,
        "PROJECT_ACCEPTANCE": projects.acceptance_detail,
        "PM_MONTH_ATTENDANCE": projects.attendance_month_change_detail,
    }
    if kind not in checks:
        raise PermissionDenied
    checks[kind](actor, object_id)
    items = []
    for task in rows:
        if (
            task.initiator_id != actor.pk
            and task.handled_by_id != actor.pk
            and not (
                auth["person_id"]
                and auth["person_id"]
                in {task.progress.get("owner_pm_id"), task.progress.get("represented_pm_id")}
            )
        ):
            if task.status == "PENDING":
                permitted = _todo_query(actor, "PENDING", auth, task_id=task.pk)
                if not permitted.filter(pk=task.pk).exists():
                    continue
            elif not progress.team_history(actor, auth, task_id=task.pk).exists():
                continue
        items.append(_readonly_progress(actor, task, auth))
    return {"count": len(items), "items": items}
