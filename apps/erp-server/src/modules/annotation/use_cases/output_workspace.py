"""Batch projections for the output collection workspace."""

from collections import defaultdict
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db.models import F, OuterRef, Q, Subquery
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.project_roles import is_project_operator, operator_filter
from modules.iam.services import user_display_names

from ..models import Project, ProjectOutputConfiguration, ProjectOutputFact, ProjectOutputSyncJob
from .member_permissions import member_project_ids
from .output_access import BYPASS, SYNC, VIEW, output_authorization, output_scope
from .output_queries import job_result, pagination, summarize_output_rows
from .output_sources import MANAGE, _scope, source_scope_allows, source_scope_filter
from .output_sources import VIEW as SOURCE_VIEW
from .output_trial_scope import trial_output_filter


def scoped(scope, person, *, pa_project_ids=None):
    own = operator_filter(person, pa_project_ids=pa_project_ids if scope == "self" else None)
    return {"all": Q(), "self": own, "all_except_self": ~own}.get(scope, Q(pk__in=[]))


def permits(scope, person, project, *, pa_project_ids=None):
    own = is_project_operator(
        project, person, pa_project_ids=pa_project_ids if scope == "self" else None
    )
    return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own


def output_workspace(actor, query):
    offset, limit = pagination(query)
    auth = output_authorization(actor, permission_codes=(VIEW, SYNC, BYPASS, SOURCE_VIEW, MANAGE))
    scopes, person = auth["scopes"], auth["person_id"]
    source_scope = _scope(actor, authorization=scopes, granular=auth["granular"])
    edit_scope = _scope(actor, write=True, authorization=scopes, granular=auth["granular"])
    view_scope = output_scope(actor, authorization=auth)[0]
    sync_scope = output_scope(actor, sync=True, authorization=auth)[0]
    member_ids = member_project_ids(actor, "output_config") if auth["granular"] else set()
    if not member_ids and all(s == "none" for s in (source_scope, view_scope, sync_scope)):
        raise PermissionDenied
    today = timezone.now().astimezone(ZoneInfo("Asia/Shanghai")).date()
    start, end = query.get("date_from") or today, query.get("date_to") or today
    if start > end:
        raise HttpError(422, "日期范围无效")
    visible = (
        Q()
        if "all" in (source_scope, view_scope, sync_scope)
        else source_scope_filter(source_scope, person, member_ids, granular=auth["granular"])
        | scoped(view_scope, person, pa_project_ids=auth.get("pa_read_projects"))
        | scoped(sync_scope, person)
    )
    rows = Project.objects.filter(visible)
    if query.get("project_id"):
        rows = rows.filter(pk=query["project_id"])
    if query.get("search"):
        search = query["search"]
        rows = rows.filter(
            Q(project_code__icontains=search)
            | Q(project_name__icontains=search)
            | Q(customer__customer_name__icontains=search)
            | Q(pm__name__icontains=search)
        )
    state = query.get("source_status", "")
    if state not in {"", "UNCONFIGURED", "CONFIGURED", "DISABLED", "NEEDS_VALIDATION"}:
        raise HttpError(422, "来源状态无效")
    if state == "UNCONFIGURED":
        rows = rows.filter(
            Q(projectoutputconfiguration__isnull=True)
            | Q(projectoutputconfiguration__source_status=state)
        )
    elif state:
        rows = rows.filter(projectoutputconfiguration__source_status=state)
    latest = ProjectOutputSyncJob.objects.filter(
        project_id=OuterRef("pk"),
        logical_source_id=OuterRef("projectoutputconfiguration__logical_source_id"),
    ).order_by("-requested_at", "-pk")
    rows = rows.annotate(latest_status=Subquery(latest.values("status")[:1]))
    status = query.get("sync_status", "")
    if status:
        if status not in {
            "NOT_CONNECTED",
            "QUEUED",
            "PENDING_APPROVAL",
            "RUNNING",
            "SUCCEEDED",
            "PARTIAL",
            "FAILED",
            "REJECTED",
            "CANCELED",
        }:
            raise HttpError(422, "同步状态无效")
        rows = (
            rows.filter(latest_status__isnull=True)
            if status == "NOT_CONNECTED"
            else rows.filter(latest_status=status)
        )
    count = rows.count()
    selected = list(
        rows.select_related("pm", "customer")
        .prefetch_related("role_assignments")
        .order_by("-created_at", "-project_id")[offset : offset + limit]
    )
    configs = {
        r.project_id: r for r in ProjectOutputConfiguration.objects.filter(project__in=selected)
    }
    readable = [
        p.pk
        for p in selected
        if permits(view_scope, person, p, pa_project_ids=auth.get("pa_read_projects"))
    ]
    facts = defaultdict(list)
    for fact in ProjectOutputFact.objects.filter(
        trial_output_filter(),
        project_id__in=readable,
        logical_source_id=F("project__projectoutputconfiguration__logical_source_id"),
        work_date__gte=start,
        work_date__lte=end,
    ):
        facts[fact.project_id].append(fact)
    from .output_effective_quantity import OutputAcceptanceScope

    acceptance_scope = OutputAcceptanceScope(readable)
    jobs = ProjectOutputSyncJob.objects.filter(
        project__in=selected,
        logical_source_id=F("project__projectoutputconfiguration__logical_source_id"),
    )
    newest = {
        j.project_id: j
        for j in jobs.select_related("project")
        .order_by("project_id", "-requested_at", "-pk")
        .distinct("project_id")
    }
    successes = dict(
        jobs.filter(status="SUCCEEDED")
        .order_by("project_id", "-finished_at", "-pk")
        .distinct("project_id")
        .values_list("project_id", "finished_at")
    )
    active = set(
        ProjectOutputSyncJob.objects.filter(
            project__in=selected, status__in=["QUEUED", "PENDING_APPROVAL", "RUNNING"]
        ).values_list("project_id", flat=True)
    )
    names = user_display_names(j.actor_id for j in newest.values())
    items = []
    for p in selected:
        config = configs.get(p.pk)
        can_view = p.pk in readable
        can_sync = permits(sync_scope, person, p)
        ready = bool(config and config.source_status == "CONFIGURED" and config.validated_at)
        summary = (
            summarize_output_rows(
                p.pk, facts[p.pk], include_completeness=True, acceptance_scope=acceptance_scope
            )
            if can_view
            else None
        )
        incomplete_metrics = summary.pop("incomplete_metrics") if summary else None
        items.append(
            dict(
                project_id=p.pk,
                project_code=p.project_code,
                project_name=p.project_name,
                customer_name=p.customer.customer_name,
                pm_name=p.pm.name if p.pm else "",
                can_view_source=source_scope_allows(
                    source_scope, person, p, p.pk in member_ids, granular=auth["granular"]
                ),
                can_edit_source=source_scope_allows(
                    edit_scope, person, p, p.pk in member_ids, granular=auth["granular"]
                ),
                can_view_output=can_view,
                can_sync_permission=can_sync,
                can_sync=can_sync and ready and p.pk not in active,
                can_bypass_backfill=permits(scopes.get(BYPASS, "none"), person, p),
                source_status=config.source_status if config else "UNCONFIGURED",
                source_version=config.version if config else 0,
                logical_source_id=config.logical_source_id if config else "",
                sync_ready=ready,
                sync_status=p.latest_status or "NOT_CONNECTED",
                latest_job=job_result(newest[p.pk], names) if can_view and p.pk in newest else None,
                last_successful_collection_at=successes.get(p.pk) if can_view else None,
                person_entry_count=summary["detail_count"] if summary else None,
                pending_quantity=None,
                incomplete_metrics=incomplete_metrics,
                summary=summary,
            )
        )
    from ..services import output_runtime_health

    return dict(
        runtime_health=output_runtime_health(actor),
        count=count,
        items=items,
        today=today,
        date_from=start,
        date_to=end,
        recent_date_from=today - timedelta(days=14),
    )
