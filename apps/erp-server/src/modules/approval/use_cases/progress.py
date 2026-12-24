"""Freeze provenance at submission and decision. History never grants action rights."""

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.utils import timezone

from modules.audit import services as audit
from modules.hr.models import EmploymentAssignment
from modules.iam import services as iam
from modules.iam.models import User, UserPersonLink

from ..models import ApprovalTask

NODES = {
    "PROJECT_INITIATION": "立项审核",
    "TRIAL_FAILURE_CONFIRM": "外因确认",
    "PROJECT_QUOTATION": "报价审核",
    "PROJECT_QUOTATION_AMENDMENT": "改价审核",
    "PROJECT_ACCEPTANCE": "验收审核",
    "PROJECT_OUTPUT_BACKFILL": "补采审核",
    "PM_MONTH_ATTENDANCE": "月度出勤审批",
    "RECRUITMENT_REQUEST": "招聘审批",
    "HR_CONTRACT_RENEWAL": "续签确认",
    "HR_PROJECT_TRAINING": "项目培训评定",
    "HR_ONBOARDING_FOLLOWUP": "入职跟进",
}
HR_TYPES = {"RECRUITMENT_REQUEST", "HR_ONBOARDING_FOLLOWUP", "HR_PROJECT_TRAINING"}


def _departments(ids):
    today = timezone.localdate()
    return dict(
        EmploymentAssignment.objects.filter(
            person_id__in=ids, is_primary=True, status="ACTIVE", effective_from__lte=today
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=today))
        .values_list("person_id", "organization__organization_name")
    )


def _eligible(actor, task, auth, *, history=False, assigned=False):
    from modules.annotation import services as projects
    from modules.annotation.models import Project, ProjectInitiationRequest
    from modules.hr import services as hr

    instance = task.instance
    kind, pk = instance.approval_type, instance.object_id
    snapshot = task.details.get("snapshot", {})
    if kind == "PROJECT_INITIATION":
        owner = task.progress.get("owner_pm_id") or snapshot.get("pm_id")
        if history or not owner:
            owner = (
                ProjectInitiationRequest.objects.filter(pk=pk)
                .values_list("responsible_pm_id", flat=True)
                .first()
            )
        if not owner:
            return False
        if not auth["granular"]:
            scope = auth["scopes"].get("annotation.view_project")
            own = owner == auth["person_id"]
            return (history or auth["reviewer_eligible"]) and (
                scope == "all" or scope == "self" and own or scope == "all_except_self" and not own
            )

        def allowed(action):
            return iam.application_scope_allows(
                auth["application_context"],
                "annotation." + action,
                owner_person_id=owner,
                assigned=assigned,
            )

        return allowed("view_application") and (
            history
            or auth["reviewer_eligible"]
            and (allowed("approve_application") or allowed("return_application"))
        )
    if kind == "TRIAL_FAILURE_CONFIRM":
        if history:
            return projects.trial_task_scope(actor, authorization=auth).filter(pk=pk).exists()
        project = Project.objects.filter(pk=snapshot.get("project_id")).first()
        return bool(project and projects.trial_failure_review_allowed(actor, project))
    if kind == "HR_PROJECT_TRAINING":
        return hr.training_task_candidate(actor, snapshot.get("project_id"))
    if kind == "HR_ONBOARDING_FOLLOWUP":
        return hr.onboarding_followup_scope(actor, history=history).filter(pk=pk).exists()
    if kind == "RECRUITMENT_REQUEST":
        return (
            hr.recruitment_task_scope(
                actor, tab="HANDLED" if history else "PENDING", authorization=auth
            )
            .filter(pk=pk)
            .exists()
        )
    if kind == "PM_MONTH_ATTENDANCE":
        if history:
            return projects.attendance_month_history_allowed(actor, pk)
        return (
            projects.attendance_month_task_scope(
                actor,
                review=True,
                authorization_snapshot=(actor, auth["scopes"], auth["person_id"]),
            )
            .filter(pk=pk)
            .exists()
        )
    if kind == "PROJECT_OUTPUT_BACKFILL":
        return (
            projects.output_backfill_task_scope(
                actor, review=not history, history=history, authorization=auth
            )
            .filter(pk=pk)
            .exists()
        )
    queries = {
        "PROJECT_ACCEPTANCE": projects.acceptance_task_scope,
        "PROJECT_QUOTATION": projects.quotation_task_scope,
        "PROJECT_QUOTATION_AMENDMENT": projects.quotation_amendment_task_scope,
    }
    if kind not in queries:
        return False
    return queries[kind](actor, review=not history, authorization=auth).filter(pk=pk).exists()


def _pool(task):
    from .todos import READ_PERMISSION_CODES

    kind = task.instance.approval_type
    if kind == "HR_CONTRACT_RENEWAL":
        manager = task.details.get("snapshot", {}).get("manager_person_id")
        links = UserPersonLink.objects.filter(person_id=manager).select_related("person")
        return [
            {"person_id": item.person_id, "user_id": item.user_id, "name": item.person.name}
            for item in links
        ]
    if kind == "HR_ONBOARDING_FOLLOWUP":
        from modules.hr.models import OnboardingAnomalyDispatch

        owner = OnboardingAnomalyDispatch.objects.filter(pk=task.instance.object_id).values(
            "recipient_user_id"
        )
        links = UserPersonLink.objects.filter(user_id__in=owner).select_related("person")
        return [
            {"person_id": item.person_id, "user_id": item.user_id, "name": item.person.name}
            for item in links
        ]
    users = list(
        User.objects.filter(
            is_active=True, userpersonlink__isnull=False, is_integration_principal=False
        )
        .exclude(pk=task.initiator_id)
        .select_related("userpersonlink__person")
    )
    granular = iam.business_permissions_enabled()
    summaries = iam.project_authorization_summaries(
        users, granular=granular, permission_codes=READ_PERMISSION_CODES
    )
    # Run per-object checks only for users with a relevant grant. Group-wide role
    # summaries come from one IAM snapshot, never one authorization graph per employee.
    required = {
        "PROJECT_QUOTATION": ("annotation.review_quotation",),
        "PROJECT_QUOTATION_AMENDMENT": ("annotation.review_quotation_amendment",),
        "PROJECT_ACCEPTANCE": ("annotation.approve_acceptance", "annotation.return_acceptance"),
        "PROJECT_OUTPUT_BACKFILL": ("annotation.review_project_output_backfill",),
        "PM_MONTH_ATTENDANCE": ("annotation.review_monthly_attendance",),
        "RECRUITMENT_REQUEST": ("hr.review_recruitment_request",),
    }.get(kind)
    candidates = []
    for user in users:
        auth = summaries[user.pk]
        if not auth["routing_subject"]["ready"]:
            continue
        person = user.userpersonlink.person
        auth.update(granular=granular, person_id=person.pk, actor=user)
        if (
            kind in {"PROJECT_INITIATION", "TRIAL_FAILURE_CONFIRM"}
            and not auth["reviewer_eligible"]
        ):
            continue
        if (
            granular
            and required
            and not any(auth["scopes"].get(code, "none") != "none" for code in required)
        ):
            continue
        try:
            if _eligible(user, task, auth):
                candidates.append({"person_id": person.pk, "user_id": user.pk, "name": person.name})
        except PermissionDenied:
            continue
    return candidates


def freeze(task):
    from modules.annotation.models import Project, ProjectInitiationRequest

    kind = task.instance.approval_type
    snapshot = task.details.get("snapshot", {})
    pm_id = snapshot.get("pm_id") or snapshot.get("owner_pm_id")
    project_id = snapshot.get("project_id")
    if kind == "PROJECT_INITIATION":
        pm_id = (
            ProjectInitiationRequest.objects.filter(pk=task.instance.object_id)
            .values_list("responsible_pm_id", flat=True)
            .first()
        )
    elif project_id and not pm_id:
        pm_id = Project.objects.filter(pk=project_id).values_list("pm_id", flat=True).first()
    progress = {"current_node_name": NODES[kind], "owner_pm_id": pm_id}
    if (
        kind
        in {
            "PROJECT_ACCEPTANCE",
            "PM_MONTH_ATTENDANCE",
            "PROJECT_OUTPUT_BACKFILL",
            "RECRUITMENT_REQUEST",
            "TRIAL_FAILURE_CONFIRM",
        }
        and task.initiator_id
        and pm_id
    ):
        person_id = (
            UserPersonLink.objects.filter(user_id=task.initiator_id)
            .values_list("person_id", flat=True)
            .first()
        )
        from modules.annotation.models import ProjectRoleAssignment

        if (
            person_id
            and person_id != pm_id
            and (
                kind == "PM_MONTH_ATTENDANCE"
                or ProjectRoleAssignment.objects.filter(
                    project_id=project_id, person_id=person_id, role="PA"
                ).exists()
            )
        ):
            progress["submitted_by_name"] = snapshot.get("initiator_name")
            progress["represented_pm_id"] = pm_id
    task.progress = progress
    if task.assignment_version:
        assignment = task.assignments.get(version=task.assignment_version)
        rows = assignment.candidates
        mode = "DEPARTMENT_POOL" if assignment.sources.get("departments") else "PERSON"
    else:
        mode = (
            "PERSON" if kind in {"HR_CONTRACT_RENEWAL", "HR_ONBOARDING_FOLLOWUP"} else "ROLE_POOL"
        )
        rows = _pool(task)
    departments = _departments([r["person_id"] for r in rows])
    progress.update(
        assignee_scope_mode=mode,
        pending_departments=sorted(set(departments.values())),
        pending_candidates=[{k: r[k] for k in ("user_id", "person_id", "name")} for r in rows],
    )
    task.save(update_fields=["progress"])
    return task


def finish(task, actor_id, status, at):
    actor = User.objects.get(pk=actor_id) if actor_id else None
    person, name = audit.actor_snapshot(actor)
    channel = audit.request_fields().get("channel", "WEB") if actor else "SYSTEM_JOB"
    task.status, task.handled_by_id, task.handled_at = status, actor_id, at
    task.progress = {
        **task.progress,
        "handled_by_name": name,
        "handled_by_department": _departments([person]).get(person, "") if person else "",
        "handled_channel": channel,
    }
    task.save(update_fields=["status", "handled_by", "handled_at", "progress", "updated_at"])
    instance = task.instance
    if (
        actor
        and status not in {"WITHDRAWN", "WITHDRAW", "CANCELLED"}
        and instance.approval_type not in {"HR_CONTRACT_RENEWAL", "PROJECT_INITIATION"}
    ):
        audit.record_business_operation(
            actor=actor,
            action="approval.decided",
            object_type="approval_task",
            object_id=task.pk,
            after={
                "approval_type": instance.approval_type,
                "object_id": instance.object_id,
                "round": task.round,
                "status": status,
                "project_id": task.details.get("snapshot", {}).get("project_id"),
                "application_id": instance.object_id
                if instance.approval_type == "PROJECT_INITIATION"
                else None,
            },
            attribution={
                "on_behalf_of_person_id": task.progress.get("owner_pm_id"),
                "delegation_basis": {
                    "task_id": task.pk,
                    "round": task.round,
                    "assignment_version": task.assignment_version,
                },
            },
        )


def display(task):
    fields = task.progress
    return {
        "current_node_name": fields.get("current_node_name", "历史未记录"),
        "assignee_scope_mode": fields.get("assignee_scope_mode", ""),
        "pending_departments": fields.get("pending_departments", []),
        "pending_candidates": [r["name"] for r in fields.get("pending_candidates", [])],
        "handled_by": task.handled_by_id,
        "handled_by_name": fields.get("handled_by_name", ""),
        "handled_by_department": fields.get("handled_by_department", ""),
        "handled_channel": fields.get("handled_channel", ""),
        "submitted_by_name": fields.get("submitted_by_name", ""),
    }


def team_history(actor, authorization, *, task_id=None):
    rows = ApprovalTask.objects.exclude(status="PENDING").filter(
        progress__assignee_scope_mode__in=["ROLE_POOL", "DEPARTMENT_POOL"],
        instance__approval_type__in=set(NODES) - {"HR_CONTRACT_RENEWAL"},
    )
    if task_id is not None:
        rows = rows.filter(pk=task_id)
    if not authorization["routing_subject"]["ready"]:
        return rows.none()
    scope = Q(
        progress__pending_candidates__contains=[
            {"user_id": actor.pk, "person_id": authorization["person_id"]}
        ]
    )

    def has_history(code):
        return (
            iam.business_has_permission(actor, code)
            if authorization["granular"]
            else actor.has_perm(code)
        )

    if has_history("approval.view_project_team_history"):
        scope |= ~Q(instance__approval_type__in=HR_TYPES)
    if has_history("approval.view_hr_team_history"):
        scope |= Q(instance__approval_type__in=HR_TYPES)
    ids = []
    for task in rows.filter(scope).select_related("instance"):
        assigned = any(
            r["user_id"] == actor.pk and r["person_id"] == authorization["person_id"]
            for r in task.progress["pending_candidates"]
        )
        try:
            if _eligible(actor, task, authorization, history=True, assigned=assigned):
                ids.append(task.pk)
        except PermissionDenied:
            continue
    return rows.filter(pk__in=ids).select_related("instance", "quotation_policy_version__policy")


def trial_tasks(actor, tab, auth):
    from modules.annotation import services as projects
    from modules.annotation.models import Project

    rows = ApprovalTask.objects.filter(instance__approval_type="TRIAL_FAILURE_CONFIRM")
    if tab == "INITIATED":
        if not auth["person_id"]:
            return rows.none()
        rows = rows.filter(Q(initiator=actor) | Q(progress__represented_pm_id=auth["person_id"]))
        if not rows.exists():
            return rows.none()
        try:
            visible = projects.trial_task_scope(actor, authorization=auth)
        except PermissionDenied:
            return rows.none()
        return rows.filter(instance__object_id__in=visible)
    if tab == "HANDLED":
        rows = rows.filter(handled_by=actor).exclude(status="PENDING")
    else:
        rows = rows.filter(status="PENDING").exclude(initiator=actor)
    if not auth["reviewer_eligible"]:
        return rows.none()
    ids = {r["project_id"] for r in rows.values_list("details__snapshot", flat=True)}
    allowed = [
        p.pk
        for p in Project.objects.filter(pk__in=ids)
        if projects.trial_failure_review_allowed(actor, p)
    ]
    return rows.filter(details__snapshot__project_id__in=allowed)


WORK_NAMES = {"PROJECT_QUOTATION": "待报价", "PROJECT_SIGNING": "签单", "INVOICE_PENDING": "待开票"}
SYSTEM_WORK_INITIATOR_NAME = "系统自动发起"
RESULT_STATUS_ALIASES = {
    "APPROVED": ("APPROVED", "APPROVE"),
    "APPROVE": ("APPROVED", "APPROVE"),
    "RETURNED": ("RETURNED", "RETURN"),
    "RETURN": ("RETURNED", "RETURN"),
    "REJECTED": ("REJECTED", "REJECT"),
    "REJECT": ("REJECTED", "REJECT"),
    "WITHDRAWN": ("WITHDRAWN", "WITHDRAW"),
    "WITHDRAW": ("WITHDRAWN", "WITHDRAW"),
    "CANCELLED": ("CANCELLED", "CANCELED", "WITHDRAWN", "WITHDRAW"),
    "CANCELED": ("CANCELLED", "CANCELED", "WITHDRAWN", "WITHDRAW"),
    "DONE": ("DONE", "COMPLETED"),
    "COMPLETED": ("COMPLETED", "DONE"),
}


def result_status_aliases(result: str) -> tuple[str, ...]:
    return RESULT_STATUS_ALIASES.get(result, (result,))


def combined_history(
    actor,
    query,
    *,
    tab,
    offset,
    limit,
    search,
    task_type,
    handler,
    initiator,
    result,
    date_from,
    date_to,
):
    """A work item is never an approval. Join only typed keys for the shared pagination."""
    from django.db.models import CharField, DateTimeField, F, OuterRef, Subquery, Value
    from django.db.models.functions import Coalesce
    from django.utils.dateparse import parse_datetime

    from modules.annotation import services as projects
    from modules.annotation.models import ProjectWorkItem
    from modules.audit.models import BusinessOperation

    work = BusinessOperation.objects.filter(
        object_type="project_work_item", action="approval.work_completed"
    )
    if tab == "HANDLED":
        work = work.filter(actor=actor)
    if (initiator and initiator not in SYSTEM_WORK_INITIATOR_NAME) or (
        task_type and task_type not in {"PENDING_QUOTATION", "PROJECT_SIGNING", "INVOICE_PENDING"}
    ):
        work = work.none()
    elif task_type == "INVOICE_PENDING":
        work = work.exclude(after__kind__in=["PROJECT_QUOTATION", "PROJECT_SIGNING"])
    elif task_type:
        work = work.filter(
            after__kind="PROJECT_QUOTATION" if task_type == "PENDING_QUOTATION" else task_type
        )
    if handler:
        work = work.filter(actor_name_snapshot__icontains=handler)
    if result:
        work = work.filter(after__status__in=result_status_aliases(result))
    if not work.exists():
        return query.count(), list(query[offset : offset + limit]), {}
    visible_work = projects.visible_shared_work(actor, team=tab == "TEAM_HANDLED")
    if date_from:
        visible_work = visible_work.filter(completed_at__date__gte=date_from)
    if date_to:
        visible_work = visible_work.filter(completed_at__date__lte=date_to)
    work = work.filter(object_id__in=visible_work.values("pk"))
    if search:
        matched = projects.visible_shared_work(actor, team=tab == "TEAM_HANDLED", search=search)
        work = work.filter(
            Q(object_label_snapshot__icontains=search) | Q(object_id__in=matched.values("pk"))
        )
    if not work.exists():
        return query.count(), list(query[offset : offset + limit]), {}
    keys = (
        query.order_by()
        .annotate(when_at=F("handled_at"), origin=Value("task", output_field=CharField()))
        .values_list("pk", "when_at", "origin")
    )
    completed_subquery = Subquery(
        ProjectWorkItem.objects.filter(pk=OuterRef("object_id")).values("completed_at")[:1],
        output_field=DateTimeField(),
    )
    work_keys = (
        work.order_by()
        .annotate(
            when_at=Coalesce(completed_subquery, F("created_at")),
            origin=Value("work", output_field=CharField()),
        )
        .values_list("pk", "when_at", "origin")
    )
    union = keys.union(work_keys, all=True).order_by("-when_at", "origin", "-pk")
    page = list(union[offset : offset + limit])
    tasks = query.in_bulk([pk for pk, _, source in page if source == "task"])
    events = work.in_bulk([pk for pk, _, source in page if source == "work"])
    customers = {
        row.pk: (
            row.project.customer.customer_name if row.project_id and row.project.customer_id else ""
        )
        for row in ProjectWorkItem.objects.filter(
            pk__in=[event.object_id for event in events.values()]
        ).select_related("project__customer")
    }
    extras = {}
    for i, (pk, _, source) in enumerate(page):
        if source == "task":
            continue
        event = events[pk]
        kind = event.after["kind"]
        node = WORK_NAMES.get(kind, "待开票")
        extras[i] = dict(
            id=event.pk,
            work_item_id=event.object_id,
            work_source=event.after["source_key"],
            type="PENDING_QUOTATION"
            if kind == "PROJECT_QUOTATION"
            else kind
            if kind in WORK_NAMES
            else "INVOICE_PENDING",
            title=f"{event.object_label_snapshot} · {node}",
            project_id=event.project_id,
            application_id=event.object_id,
            round=0,
            customer_name=customers.get(event.object_id, ""),
            initiator_name=SYSTEM_WORK_INITIATOR_NAME,
            initiator_department_name="",
            initiator_id=None,
            created_at=event.created_at,
            handled_at=parse_datetime(event.after["completed_at"]),
            handled_by=event.actor_id,
            handled_by_name=event.actor_name_snapshot,
            handled_channel=event.channel,
            current_node_name=node,
            status=event.after["status"],
            can_review=False,
            history_only=True,
            decision_reason=event.after.get("reason", ""),
        )
    return union.count(), [tasks[pk] for pk, _, source in page if source == "task"], extras


def represented_tasks(actor, auth):
    """A PA's delegated submission belongs to the PM, subject to current object access."""
    from contextlib import suppress

    from modules.annotation import services as projects
    from modules.hr import services as hr_services

    person_id = auth["person_id"]
    if not person_id:
        return ApprovalTask.objects.none()
    # Trial receipts already require trial-level read access in trial_tasks.
    rows = ApprovalTask.objects.filter(progress__represented_pm_id=person_id).exclude(
        instance__approval_type="TRIAL_FAILURE_CONFIRM"
    )
    if not rows.exists():
        return ApprovalTask.objects.none()
    scope = Q(pk__in=[])
    if auth["scopes"].get("annotation.view_monthly_attendance") in ("self", "all"):
        scope |= Q(instance__approval_type="PM_MONTH_ATTENDANCE", progress__owner_pm_id=person_id)
    for kind, check in (
        (
            "PROJECT_ACCEPTANCE",
            lambda: projects.acceptance_task_scope(actor, review=False, authorization=auth),
        ),
        (
            "PROJECT_OUTPUT_BACKFILL",
            lambda: projects.output_backfill_task_scope(actor, review=False, authorization=auth),
        ),
        (
            "RECRUITMENT_REQUEST",
            lambda: hr_services.recruitment_task_scope(actor, tab="INITIATED", authorization=auth),
        ),
    ):
        if rows.filter(instance__approval_type=kind).exists():
            with suppress(PermissionDenied):
                scope |= Q(instance__approval_type=kind, instance__object_id__in=check())
    return rows.filter(scope)


def reconcile_approval_progress(*, apply=False):
    """Only the immutable assignment for this task and version can supply historical names."""
    from django.db.models import F, Prefetch

    from ..models import ProjectTaskAssignment

    assignments = ProjectTaskAssignment.objects.filter(version=F("task__assignment_version"))
    tasks = ApprovalTask.objects.filter(
        progress={}, instance__approval_type__in=NODES
    ).prefetch_related(Prefetch("assignments", queryset=assignments, to_attr="frozen"))
    report = {"eligible": 0, "unverified": 0, "updated": 0}
    for task in tasks.iterator(chunk_size=200):
        assignment = task.frozen[0] if task.frozen else None
        if (
            not assignment
            or not assignment.candidates
            or not all(
                row.get("user_id") and row.get("person_id") and row.get("name")
                for row in assignment.candidates
            )
        ):
            report["unverified"] += 1
            continue
        candidates = [
            {k: row[k] for k in ("user_id", "person_id", "name")} for row in assignment.candidates
        ]
        departments = sorted(
            {
                source["name"]
                for row in assignment.candidates
                for source in row.get("sources", [])
                if source.get("kind") == "department" and source.get("name")
            }
        )
        facts = {
            "assignee_scope_mode": "DEPARTMENT_POOL"
            if assignment.sources.get("departments")
            else "PERSON",
            "pending_candidates": candidates,
            "pending_departments": departments,
        }
        report["eligible"] += 1
        if apply:
            # A concurrent decision or reassignment owns the new snapshot.
            report["updated"] += ApprovalTask.objects.filter(
                pk=task.pk, progress={}, assignment_version=assignment.version, status=task.status
            ).update(progress=facts)
    return report
