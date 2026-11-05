from datetime import timedelta
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.project_roles import is_project_operator, operator_filter
from modules.audit.services import record_output_person_read
from modules.iam.services import user_display_names

from ..models import Project, ProjectOutputConfiguration, ProjectOutputFact, ProjectOutputSyncJob
from .output_access import (
    BYPASS,
    dedicated_output_allowed,
    output_authorization,
    output_fact_project,
    output_scope,
    output_sync_allowed,
)
from .output_diagnostics import ISSUES, empty_diagnostics, issue, job_error_message
from .output_person_access import person_access, person_access_for_rows
from .output_trial_scope import trial_output_filter


def pagination(query):
    offset, limit = query.get("offset", 0), query.get("limit", 20)
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")
    return offset, limit


def fact_result(row, capabilities):
    allowed, reason, _ = person_access(row, capabilities)
    return dict(
        id=row.pk,
        project_id=row.project_id,
        person_key=row.person_key,
        employee_no=row.employee_no,
        person_name=row.person_name,
        person_type=row.person_type,
        can_view_person=allowed,
        person_view_reason=reason,
        work_date=row.work_date,
        work_type=row.work_type,
        subproject_identifier=row.subproject_identifier,
        record_kind=row.record_kind,
        parent_record_key=row.parent_record_key,
        confirmation_status=row.confirmation_status,
        normalized_fields=row.normalized_fields,
        missing_columns=row.missing_columns,
        source_record_key=row.source_record_key,
        logical_source_id=row.logical_source_id,
        updated_at=row.updated_at,
    )


def output_person_records(actor, project_id, person_key, query, *, request=None):
    safe_identity = {}
    try:
        output_fact_project(actor, project_id)
        source = query.get("logical_source_id") or (
            ProjectOutputConfiguration.objects.filter(project_id=project_id)
            .values_list("logical_source_id", flat=True)
            .first()
        )
        rows = ProjectOutputFact.objects.filter(
            trial_output_filter(),
            project_id=project_id,
            logical_source_id=source or "",
            person_key=person_key,
            record_kind="DETAIL",
        )
        first = rows.first()
        capabilities = person_access_for_rows([first]) if first else {}
        allowed, _, identity = person_access(first, capabilities) if first else (False, "", None)
        if not allowed:
            raise HttpError(404, "无法定位人员")
        safe_identity = {"person_key": person_key, f"{identity[0]}_id": identity[1]}
        if first.employee_no:
            safe_identity["employee_no"] = first.employee_no
        result = records(rows, query, capabilities=capabilities)
    except (PermissionDenied, Http404, HttpError):
        record_output_person_read(
            actor=actor, project_id=project_id, query=query, outcome="denied", request=request
        )
        raise
    record_output_person_read(
        actor=actor,
        project_id=project_id,
        query={**query, "logical_source_id": source},
        outcome="succeeded",
        result_count=result["count"],
        identity=safe_identity,
        request=request,
    )
    return result


def records(rows, query, *, capabilities=None):
    offset, limit = pagination(query)
    for key, lookup in (
        ("date_from", "work_date__gte"),
        ("date_to", "work_date__lte"),
        ("confirmation_status", "confirmation_status"),
        ("work_type", "work_type"),
        ("person_key", "person_key"),
        ("logical_source_id", "logical_source_id"),
    ):
        if query.get(key):
            rows = rows.filter(**{lookup: query[key]})
    selected = list(rows.order_by("-work_date", "-updated_at", "-pk")[offset : offset + limit])
    if capabilities is None:
        capabilities = person_access_for_rows(selected)
    return dict(
        count=rows.count(),
        items=[fact_result(row, capabilities) for row in selected],
    )


def output_records(actor, project_id, query):
    output_fact_project(actor, project_id)
    return records(
        ProjectOutputFact.objects.filter(trial_output_filter(), project_id=project_id), query
    )


def job_waiting_state(row, *, now=None):
    """An estimate, not a promised execution time: recovery runs periodically."""
    from .output_sync import MAX_ATTEMPTS

    now = now or timezone.now()
    reason, next_retry = "", None
    if row.status == "QUEUED":
        reason = "retry_wait" if row.attempt and row.error_code else "queued"
        if row.dispatch_status == "FAILED":
            reason = "dispatch_retry"
        if row.dispatched_at:
            next_retry = row.dispatched_at + timedelta(seconds=300)
        if now - (row.dispatched_at or row.started_at or row.requested_at) >= timedelta(minutes=10):
            reason = "stalled"
    elif row.status == "RUNNING" and row.lease_expires_at and row.lease_expires_at <= now:
        reason = "stalled"
    return {
        "waiting_reason": reason,
        "next_retry_at": next_retry,
        "max_attempts": MAX_ATTEMPTS,
        "retry_exhausted": row.status == "FAILED"
        and (row.attempt >= MAX_ATTEMPTS or row.dispatch_attempt >= MAX_ATTEMPTS),
    }


def job_result(row, names):
    result = {
        k: getattr(row, k)
        for k in (
            "id",
            "project_id",
            "actor_id",
            "trigger",
            "status",
            "date_from",
            "date_to",
            "source_version",
            "logical_source_id",
            "processed_count",
            "error_count",
            "updated_count",
            "deleted_count",
            "error_code",
            "deletion_status",
            "attempt",
            "requested_at",
            "started_at",
            "finished_at",
            "version",
            "authority_mode",
            "dispatch_status",
            "dispatch_attempt",
            "notification_status",
        )
    }
    result["error_message"] = job_error_message(row)
    result.update(job_waiting_state(row))
    result.update(
        actor_name=names.get(row.actor_id, "姓名未维护") if row.actor_id else "系统定时同步",
        project_code=row.project.project_code,
        project_name=row.project.project_name,
    )
    return result


def output_jobs(actor, project_id, query):
    output_fact_project(actor, project_id)
    offset, limit = pagination(query)
    rows = ProjectOutputSyncJob.objects.filter(project_id=project_id).select_related("project")
    if query.get("status"):
        rows = rows.filter(status=query["status"])
    selected = list(rows.order_by("-requested_at", "-pk")[offset : offset + limit])
    names = user_display_names(row.actor_id for row in selected)
    return dict(
        count=rows.count(),
        items=[job_result(row, names) for row in selected],
    )


def output_job_detail(actor, job_id, query):
    row = get_object_or_404(ProjectOutputSyncJob.objects.select_related("project"), pk=job_id)
    output_fact_project(actor, row.project_id)
    offset, limit = pagination(query)
    errors = row.row_errors.order_by("row_index", "pk")
    issue_filter = {key: query[key] for key in ("category", "field") if query.get(key)}
    if issue_filter:
        condition = Q(diagnostic_detail__issues__contains=[issue_filter])
        if not query.get("field"):
            legacy_codes = [
                code for code, spec in ISSUES.items() if spec[0] == query.get("category")
            ]
            condition |= Q(diagnostic_detail={}, code__in=legacy_codes)
        errors = errors.filter(condition)
    diagnostics = row.diagnostics or empty_diagnostics("LEGACY")
    return dict(
        job=job_result(row, user_display_names([row.actor_id])),
        schema_attempts=row.schema_attempts,
        diagnostics=diagnostics,
        error_count=errors.count(),
        errors=[
            dict(
                **(
                    e.diagnostic_detail
                    or dict(
                        location_kind="UNKNOWN",
                        source_row=None,
                        source_record_id="",
                        issues=[issue(e.code, e.raw_fields, historical=True)],
                    )
                ),
                id=e.pk,
                row_index=e.row_index,
                source_record_key=e.source_record_key,
                code=e.code,
                raw_fields=e.raw_fields,
                missing_columns=e.missing_columns,
            )
            for e in errors[offset : offset + limit]
        ],
    )


def output_projects(actor, query):
    offset, limit = pagination(query)
    authorization = output_authorization(actor)
    scope, person = output_scope(actor, authorization=authorization)
    sync_scope, _ = output_scope(actor, sync=True, authorization=authorization)
    if scope == "none":
        raise PermissionDenied
    rows = Project.objects.prefetch_related("role_assignments")
    own = operator_filter(person)
    if scope == "self":
        rows = rows.filter(own)
    elif scope == "all_except_self":
        rows = rows.exclude(own)
    if query.get("search"):
        rows = rows.filter(
            Q(project_code__icontains=query["search"]) | Q(project_name__icontains=query["search"])
        )
    count = rows.count()
    selected = list(rows.order_by("project_id")[offset : offset + limit])
    configs = {
        r.project_id: r for r in ProjectOutputConfiguration.objects.filter(project__in=selected)
    }
    items = []
    for row in selected:
        own_row = is_project_operator(row, person)
        config = configs.get(row.pk)
        items.append(
            dict(
                project_id=row.pk,
                project_code=row.project_code,
                project_name=row.project_name,
                can_view_output=True,
                can_sync=sync_scope == "all"
                or sync_scope == "self"
                and own_row
                or sync_scope == "all_except_self"
                and not own_row,
                source_status=config.source_status if config else "UNCONFIGURED",
                source_version=config.version if config else 0,
                logical_source_id=config.logical_source_id if config else "",
                can_bypass_backfill=dedicated_output_allowed(
                    actor, row, BYPASS, authorization=authorization
                ),
            )
        )
    return dict(count=count, items=items)


def output_project_detail(actor, project_id):
    authorization = output_authorization(actor)
    project = output_fact_project(actor, project_id, authorization=authorization)
    config = ProjectOutputConfiguration.objects.filter(project=project).first()
    active = (
        ProjectOutputSyncJob.objects.filter(
            project=project, status__in=("QUEUED", "PENDING_APPROVAL", "RUNNING")
        )
        .select_related("project")
        .first()
    )
    today = timezone.now().astimezone(ZoneInfo("Asia/Shanghai")).date()
    return dict(
        project_id=project.pk,
        project_code=project.project_code,
        project_name=project.project_name,
        can_view_output=True,
        can_sync=output_sync_allowed(actor, project, authorization=authorization),
        source_status=config.source_status if config else "UNCONFIGURED",
        source_version=config.version if config else 0,
        logical_source_id=config.logical_source_id if config else "",
        can_bypass_backfill=dedicated_output_allowed(
            actor, project, BYPASS, authorization=authorization
        ),
        recent_date_from=today - timedelta(days=14),
        today=today,
        active_job=job_result(active, user_display_names([active.actor_id])) if active else None,
    )


def output_summary(actor, project_id, query):
    output_fact_project(actor, project_id)
    rows = ProjectOutputFact.objects.filter(trial_output_filter(), project_id=project_id)
    source = (
        ProjectOutputConfiguration.objects.filter(project_id=project_id)
        .values_list("logical_source_id", flat=True)
        .first()
    )
    rows = rows.filter(logical_source_id=source) if source else rows.none()
    for key, lookup in (("date_from", "work_date__gte"), ("date_to", "work_date__lte")):
        if query.get(key):
            rows = rows.filter(**{lookup: query[key]})
    return summarize_output_rows(project_id, list(rows))


def summarize_output_rows(project_id, rows, *, include_completeness=False, include_fact_ids=False):
    # Choose an explicit summary per day/subproject/work type. Never add its details a second time.
    summaries = [r for r in rows if r.record_kind == "SUMMARY"]
    candidates = list(summaries)

    def covers(summary, row):
        return (
            summary.work_date == row.work_date
            and (
                not summary.subproject_identifier
                or summary.subproject_identifier == row.subproject_identifier
            )
            and (not summary.work_type or summary.work_type == row.work_type)
        )

    # The explicitly marked project summary covers child groups. Omit subordinate summaries too.
    selected = [
        s
        for s in candidates
        if not any(
            p.pk != s.pk
            and covers(p, s)
            and (p.subproject_identifier != s.subproject_identifier or p.work_type != s.work_type)
            for p in candidates
        )
    ]
    details = [r for r in rows if r.record_kind == "DETAIL"]
    for i, a in enumerate(selected):
        for b in selected[i + 1 :]:
            if (
                a.work_date == b.work_date
                and (
                    not a.subproject_identifier
                    or not b.subproject_identifier
                    or a.subproject_identifier == b.subproject_identifier
                )
                and (not a.work_type or not b.work_type or a.work_type == b.work_type)
                and not covers(a, b)
                and not covers(b, a)
            ):
                return dict(
                    project_id=project_id,
                    totals={},
                    basis="AMBIGUOUS_SOURCE_SUMMARIES",
                    detail_count=len(details),
                    summary_count=len(summaries),
                    error_code="overlapping_summary_scopes",
                    **({"incomplete_metrics": []} if include_completeness else {}),
                )
    totals = {}
    contributing = selected + [r for r in details if not any(covers(s, r) for s in selected)]
    for row in contributing:
        for field in ("output_quantity", "effective_quantity", "attendance_hours"):
            value = getattr(row, field)
            if value is not None:
                totals[field] = totals.get(field, 0) + value
    return dict(
        project_id=project_id,
        totals={k: str(v) for k, v in totals.items()},
        basis="SOURCE_SUMMARY_AND_UNCOVERED_DETAILS" if selected else "DETAIL_ONLY",
        detail_count=len(details),
        summary_count=len(summaries),
        error_code="",
        **({"contributing_fact_ids": [row.pk for row in contributing]} if include_fact_ids else {}),
        **(
            {
                "incomplete_metrics": [
                    field
                    for field in ("output_quantity", "effective_quantity", "attendance_hours")
                    if any(getattr(row, field) is None for row in contributing)
                ]
            }
            if include_completeness
            else {}
        ),
    )
