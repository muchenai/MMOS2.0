"""Domain-owned quotation work items for flow_revision >= 7 WAITING_QUOTE projects."""

from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from ..models import Project, ProjectQuote
from ..models.project_flow import ProjectWorkItem
from ..project_status import TERMINAL_PROJECT_STATUSES
from .project_read_authorization import ProjectReadAuthorization
from .quotation_decisions import (
    quotation_eligibility_decision,
    quotation_responsibility_decision,
)
from .quotation_queries import source_for_project
from .quotation_timing import PRICING_QUERY, deferred_completion

QUOTATION_WORK_KIND = "PROJECT_QUOTATION"
QUOTATION_WORK_TITLE = "提交项目报价"


def _owners(scope):
    return {"all": {"self", "other"}, "self": {"self"}, "all_except_self": {"other"}}.get(
        scope, set()
    )


def _quotation_scope_owners(actor, *, authorization=None):
    if not actor or not actor.is_active:
        return set(), None
    auth = (
        authorization
        if isinstance(authorization, ProjectReadAuthorization)
        else ProjectReadAuthorization(actor, snapshot=authorization)
    )
    owners = {"self", "other"}
    for code in (
        "annotation.view_project",
        "annotation.view_quotation",
        "annotation.change_quotation",
    ):
        owners &= _owners(auth.scopes.get(code, "none"))
        for denied in auth.denied_scopes.get(code, ()):
            owners -= _owners(denied)
    if not owners:
        return set(), auth
    if not quotation_responsibility_decision(actor, snapshot=auth).allowed:
        return set(), auth
    return owners, auth


def quotation_todo_projects(actor, *, authorization=None):
    owners, auth = _quotation_scope_owners(actor, authorization=authorization)
    if not owners:
        return Project.objects.none()
    rows = Project.objects.filter(
        PRICING_QUERY,
        is_legacy=False,
        flow_revision__gte=7,
    )
    if "self" not in owners and auth.person_id:
        rows = rows.exclude(pm_id=auth.person_id)
    if "other" not in owners:
        rows = rows.filter(pm_id=auth.person_id) if auth.person_id else rows.none()
    return rows


def _active_quote(project):
    return (
        ProjectQuote.objects.filter(
            project=project,
            is_legacy=False,
            status__in=["SUBMITTED", "SUCCEEDED"],
        )
        .order_by("-round", "-id")
        .first()
    )


def _quotation_pending(project, *, active_quote=None):
    if (
        project.is_legacy
        or project.flow_revision < 7
        or (project.status != "WAITING_QUOTE" and not deferred_completion(project))
    ):
        return False
    if active_quote is not None:
        return False
    if project.pm_id is None:
        return False
    return quotation_eligibility_decision(project, source_for_project(project)).allowed


def sync_project_quotation_work(project):
    if project.is_legacy:
        return None
    source_key = f"project-quotation:{project.pk}"
    item = ProjectWorkItem.objects.filter(source_key=source_key).first()
    active_quote = _active_quote(project)
    pending = _quotation_pending(project, active_quote=active_quote)
    if item is None and not pending:
        return None
    item, _ = ProjectWorkItem.objects.get_or_create(
        source_key=source_key,
        defaults={
            "project": project,
            "kind": QUOTATION_WORK_KIND,
            "audience": "PMO",
            "assignee": None,
            "title": QUOTATION_WORK_TITLE,
        },
    )
    evidence = {
        "project_type": project.project_type,
        "project_status": project.status,
    }
    was_open = item.status == "OPEN"
    if pending:
        item.is_deferred = deferred_completion(project)
        item.title = "先启动待补报价" if item.is_deferred else QUOTATION_WORK_TITLE
        evidence["trigger_stage"] = item.evidence.get("trigger_stage", project.status)
        item.status = "OPEN"
        item.completed_at = None
        item.assignee_id = None
        item.evidence = evidence
    else:
        reason = (
            "QUOTED"
            if active_quote is not None
            else "PROJECT_TERMINAL"
            if project.status in TERMINAL_PROJECT_STATUSES
            else "PROJECT_STATUS_CHANGED"
        )
        evidence["close_reason"] = reason
        if active_quote is not None:
            evidence["quote_id"] = active_quote.pk
            evidence["handled_by"] = active_quote.submitted_by_id
            evidence["trigger_stage"] = item.evidence.get("trigger_stage", project.status)
        item.status = "DONE"
        item.completed_at = item.completed_at or timezone.now()
        item.assignee_id = None
        item.evidence = evidence
    item.save(
        update_fields=["is_deferred", "title", "status", "completed_at", "assignee", "evidence"]
    )
    if was_open and not pending:
        from .project_work_items import record_shared_completion

        record_shared_completion(item, active_quote.submitted_by if active_quote else None)
    return item


def quotation_todo_rows(actor, *, authorization=None):
    owners, auth = _quotation_scope_owners(actor, authorization=authorization)
    if not owners:
        return ProjectWorkItem.objects.none()
    projects = Project.objects.filter(
        PRICING_QUERY,
        is_legacy=False,
        flow_revision__gte=7,
    )
    if "self" not in owners and auth.person_id:
        projects = projects.exclude(pm_id=auth.person_id)
    if "other" not in owners:
        projects = projects.filter(pm_id=auth.person_id) if auth.person_id else projects.none()
    active_quotes = ProjectQuote.objects.filter(
        project_id=OuterRef("project_id"),
        is_legacy=False,
        status__in=["SUBMITTED", "SUCCEEDED"],
    )
    return (
        ProjectWorkItem.objects.filter(
            project__in=projects,
            kind=QUOTATION_WORK_KIND,
            audience="PMO",
            status="OPEN",
        )
        .annotate(_has_active_quote=Exists(active_quotes))
        .filter(_has_active_quote=False)
    )


def quotation_todo_count(actor, *, authorization=None):
    return quotation_todo_rows(actor, authorization=authorization).count()


def quotation_pending_inbox_items(actor, *, authorization=None):
    rows = (
        quotation_todo_rows(actor, authorization=authorization)
        .select_related("project__customer", "project__pm")
        .order_by("-created_at", "-id")
    )
    return [
        {
            "key": f"{QUOTATION_WORK_KIND}:{row.project_id}",
            "kind": QUOTATION_WORK_KIND,
            "title": row.project.project_name,
            "created_at": row.created_at,
            "target_url": f"/quotations/{row.project_id}",
            "project_name": f"{row.project.project_code} · {row.project.customer.customer_name}",
            "person_name": row.project.pm.name if row.project.pm else "",
            "period_summary": "",
            "hours_summary": "",
            "reason_label": (
                "先启动待补报价"
                if row.is_deferred
                else "立项待报价"
                if row.project.requires_trial is False
                else "子项目立项待报价"
                if row.project.project_type == "SUBPROJECT"
                else "试标通过待报价"
            ),
        }
        for row in rows
    ]


@transaction.atomic
def reconcile_quotation_work_items(*, apply=False):
    """Explicit maintenance only: preview by default, never mutate project status."""
    from modules.organization.services import lock_structure_mutation

    if apply:
        lock_structure_mutation()
    report = {"open": [], "close": [], "applied": apply}
    open_project_ids = set(
        ProjectWorkItem.objects.filter(kind=QUOTATION_WORK_KIND, status="OPEN").values_list(
            "project_id", flat=True
        )
    )
    candidate_ids = sorted(
        set(
            Project.objects.filter(
                PRICING_QUERY, is_legacy=False, flow_revision__gte=7
            ).values_list("pk", flat=True)
        )
        | open_project_ids
    )
    projects = Project.objects.filter(pk__in=candidate_ids).select_related("customer", "pm")
    if apply:
        projects = projects.select_for_update(of=("self",))
    for project in projects.order_by("pk"):
        active_quote = _active_quote(project)
        pending = _quotation_pending(project, active_quote=active_quote)
        has_open = project.pk in open_project_ids
        if pending and not has_open:
            report["open"].append(project.pk)
            if apply:
                sync_project_quotation_work(project)
        elif not pending and has_open:
            report["close"].append(project.pk)
            if apply:
                sync_project_quotation_work(project)
    return report
