"""Unsubmitted project-week views are read projections, never fabricated reports."""

import re
from datetime import date, timedelta

from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from ...models import OperatingWeeklyReport
from .access import (
    authorization,
    can_edit,
    current_week,
)
from .amount_access import report_amount_permissions
from .amount_projection import report_projection
from .cost_detail import backfill_external_subject_identities
from .dashboard import _period_reports, _ReportReads
from .periods import DateRange
from .recalculation import issue_message
from .report_manager_scope import ReportManagerScope, partial_week, scoped_week_data
from .report_queries import DETAIL_METRICS, report_lookups
from .sources import calculate_report
from .week_scope import project_week_scope, project_week_scopes


def _check_week(week_start):
    if week_start.weekday() != 4:
        raise HttpError(422, "业务周必须从周五开始")


def _preview(
    actor,
    project,
    week_start,
    auth,
    *,
    include_rows=False,
    scope=None,
    report=None,
    manager_scope=None,
):
    windows = manager_scope.week_windows(project.pk, week_start) if manager_scope else None
    if windows == []:
        raise Http404
    historical = manager_scope is not None and project.pk in manager_scope.historical
    include_rows = include_rows and not historical
    partial = partial_week(windows, week_start)
    scope = scope or project_week_scope(project, week_start)
    if report is None:
        report = _period_reports(
            [project], DateRange(week_start, week_start + timedelta(days=6)), include_empty=True
        )[0]
    if report.pk is not None:
        raise HttpError(409, f"该周已提交，请打开周报{report.pk}")
    # A detail preview resolves configuration even without any output fact;
    # absence stays explicit and no human submission date/month is manufactured.
    result = (
        report.result
        if getattr(report, "preview_failed", False)
        or getattr(report, "preview_last_success", False)
        or partial
        or report.result.get("calculation_detail")
        and not include_rows
        else calculate_report(report, include_calculation_rows=include_rows)
    )
    details = result.get("details", {})
    reconciliation_only = scope.reconciliation_required and not scope.required
    calculation_detail = (
        None if reconciliation_only or historical else result.get("calculation_detail")
    )
    if calculation_detail and calculation_detail.get("rows"):
        enriched_rows = backfill_external_subject_identities(
            calculation_detail["rows"], id_key="source_id"
        )
        if enriched_rows is not calculation_detail["rows"]:
            calculation_detail = {**calculation_detail, "rows": enriched_rows}
    data = {
        "id": None,
        "project_id": project.pk,
        "project_name": project.project_name,
        "project_code": project.project_code,
        "pm_id": project.pm_id,
        "pm_name": project.pm.name if project.pm_id else "",
        "week_start": week_start,
        "week_end": week_start + timedelta(days=6),
        "first_submitted_at": None,
        "confirmation_status": "UNSUBMITTED"
        if scope.required
        else "RECONCILIATION_REQUIRED"
        if scope.reconciliation_required
        else "NOT_REQUIRED",
        "calculation_status": "PREVIEW",
        "can_create": scope.required
        and week_start <= current_week()[0]
        and can_edit(auth, project),
        "is_backfill": week_start < current_week()[0],
        **scope.projection(),
        "baseline_version": result.get("baseline_version", "MMOS1.0-WEEKLY-20261023-V1"),
        "computed_at": result.get("computed_at"),
        **{
            key: None
            if reconciliation_only and key not in {"quantity_unit", "reference_unit"}
            else result.get(key)
            for key in (
                "automatic_quantity",
                "output_value",
                "total_cost",
                "profit",
                "profit_margin",
                "quantity_unit",
                "reference_unit",
            )
        },
        "issues": [
            {"code": code, "message": issue_message(code)} for code in result.get("issues", [])
        ],
        "warnings": [
            {"code": code, "message": issue_message(code)} for code in result.get("warnings", [])
        ],
        "metrics": [
            {
                "key": key,
                "label": label,
                "section": section,
                "unit": unit,
                "value": None if reconciliation_only else details.get(key, {}).get("value"),
                "complete": not reconciliation_only and details.get(key, {}).get("complete", False),
                "issues": list(scope.issues)
                if reconciliation_only
                else details.get(key, {}).get("issues", []),
            }
            for key, label, section, unit in DETAIL_METRICS
        ],
        "lookups": report_lookups(project, auth, details.get("lookups", {})),
        "calculation_detail": calculation_detail,
    }

    if partial:
        data.update(scoped_week_data(report, manager_scope, windows), can_create=False)
    permissions = (
        manager_scope.permissions(project, auth)
        if manager_scope
        else report_amount_permissions(project, auth)
    )
    return report_projection(data, **permissions)


def operating_week_preview(actor, project_id, week_start):
    _check_week(week_start)
    auth = authorization(actor)
    manager_scope = ReportManagerScope(
        actor, auth, project_id=project_id, start=week_start, end=week_start + timedelta(days=6)
    )
    project = get_object_or_404(manager_scope.projects(), pk=project_id)
    return _preview(
        actor, project, week_start, auth, include_rows=True, manager_scope=manager_scope
    )


def _week_search(search):
    match = re.fullmatch(
        r"(\d{4}-\d{2}-\d{2})(?:\s*(?:~|至|到|—)\s*(\d{4}-\d{2}-\d{2}))?", search.strip()
    )
    if match:
        try:
            return tuple(date.fromisoformat(value) for value in match.groups() if value)
        except ValueError:
            pass
    return ()


def operating_unsubmitted(
    actor, *, project_id=None, pm_id=None, start=None, end=None, search="", offset=0, limit=50
):
    auth = authorization(actor)
    begin, finish = current_week()
    searched_dates = _week_search(search)
    start = start or (searched_dates[0] if searched_dates else begin)
    end = end or (searched_dates[-1] if searched_dates else finish)
    if end < start or (end - start).days > 366 or offset < 0 or limit < 1 or limit > 100:
        raise HttpError(422, "未提交周报查询范围不合法")
    manager_scope = ReportManagerScope(
        actor, auth, project_id=project_id, start=start, end=end, pm_id=pm_id
    )
    projects = manager_scope.projects()
    # 显式选择不可见的项目应拒绝，已授权项目的经理筛选无匹配则返回空页。
    if (
        project_id is not None
        and not projects.exists()
        and (
            pm_id is None
            or not ReportManagerScope(actor, auth, project_id=project_id, start=start, end=end)
            .projects()
            .exists()
        )
    ):
        raise Http404
    if search and not searched_dates:
        projects = projects.filter(
            Q(project_name__icontains=search)
            | Q(project_code__icontains=search)
            | Q(pm__name__icontains=search)
        )
    projects = list(projects.order_by("project_id"))
    first = start - timedelta(days=(start.weekday() - 4) % 7)
    weeks = [first + timedelta(days=7 * i) for i in range((end - first).days // 7 + 1)]
    if searched_dates:
        weeks = [
            week
            for week in weeks
            if (
                searched_dates[0] in {week, week + timedelta(days=6)}
                if len(searched_dates) == 1
                else (week, week + timedelta(days=6)) == searched_dates
            )
        ]
    existing = set(
        OperatingWeeklyReport.objects.filter(
            project__in=projects, week_start__in=weeks
        ).values_list("project_id", "week_start")
    )
    scopes = project_week_scopes(projects, weeks)
    keys = [
        (project, week)
        for week in reversed(weeks)
        for project in projects
        if (project.pk, week) not in existing
        and scopes[project.pk, week].required
        and manager_scope.week_windows(project.pk, week) != []
    ]
    page = keys[offset : offset + limit]
    page_projects = {project.pk: project for project, _ in page}
    page_keys = {(project.pk, week) for project, week in page}
    report_reads = _ReportReads(
        list(page_projects.values()),
        [DateRange(week, week + timedelta(days=6)) for week in {week for _, week in page}],
        scopes={key: scopes[key] for key in page_keys},
        report_keys=page_keys,
    )
    reports = {(report.project_id, report.week_start): report for report in report_reads.reports}
    return {
        "items": [
            _preview(
                actor,
                project,
                week,
                auth,
                scope=scopes[project.pk, week],
                report=reports[project.pk, week],
                manager_scope=manager_scope,
            )
            for project, week in page
        ],
        "total": len(keys),
    }
