"""Read-only scoped operating totals and independent graph project pools."""

from calendar import monthrange
from dataclasses import asdict
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.models import OperatingWeeklyReport

from .access import authorization, visible_operating_projects
from .amount_access import aggregate_amount_permissions, amount_permissions
from .amount_projection import (
    comparison_projection,
    periods_projection,
    summary_projection,
    trend_projection,
)
from .comparisons import compare_amounts
from .periods import DateRange, PeriodKind, resolve_operating_periods
from .sources import amount_text, calculate_report

KEYS = ("value", "cost", "profit")
SHANGHAI = ZoneInfo("Asia/Shanghai")


def _metric(value, complete, issues, confirmed, *, subtotal=None, missing_project_count=0):
    return {
        "value": amount_text(value) if complete else None,
        "complete": complete,
        "issues": list(dict.fromkeys(issues)),
        "confirmed": confirmed,
        "subtotal": amount_text(subtotal),
        "missing_project_count": missing_project_count,
    }


def aggregate_entries(entries):
    entries = list(entries)
    totals = {}
    for key in KEYS:
        known = [
            row for row in entries if row.get(key + "_complete", False) and row.get(key) is not None
        ]
        missing = {
            row["project_id"]
            for row in entries
            if not row.get(key + "_complete", False) or row.get(key) is None
        }
        complete = not missing
        subtotal = sum((row[key] for row in known), Fraction(0)) if known or not entries else None
        issues = [issue for row in entries for issue in row.get("issues", [])]
        totals[key] = _metric(
            subtotal,
            complete,
            issues,
            bool(entries) and all(row["confirmed"] for row in entries),
            subtotal=subtotal,
            missing_project_count=len(missing),
        )
    denominator = totals["value"]["value"]
    complete = totals["value"]["complete"] and totals["profit"]["complete"]
    ratio = (
        (
            sum((row["profit"] for row in entries), Fraction(0))
            / sum((row["value"] for row in entries), Fraction(0))
        )
        if complete and denominator != "0"
        else None
    )
    totals["margin"] = _metric(
        ratio,
        complete,
        [] if complete else ["incomplete:margin"],
        totals["value"]["confirmed"] and totals["profit"]["confirmed"],
        missing_project_count=len(
            {
                row["project_id"]
                for row in entries
                if not row.get("value_complete") or not row.get("profit_complete")
            }
        ),
    )
    return totals


def select_comparison(entries, mode):
    if mode not in {"default", "custom", "positive", "negative"}:
        raise HttpError(422, "不支持的对比模式")
    entries = list(entries)
    if mode == "custom":
        if len(entries) > 10:
            raise HttpError(422, "每张对比图最多选择10个项目")
        return entries
    positive = sorted(
        (
            row
            for row in entries
            if row.get("profit_complete") and row["profit"] is not None and row["profit"] > 0
        ),
        key=lambda row: (-row["profit"], row["project_id"]),
    )
    negative = sorted(
        (
            row
            for row in entries
            if row.get("profit_complete") and row["profit"] is not None and row["profit"] < 0
        ),
        key=lambda row: (row["profit"], row["project_id"]),
    )
    if mode == "positive":
        return positive[:10]
    if mode == "negative":
        return negative[:10]
    return positive[:5] + negative[:5]


def _today():
    return timezone.localdate(timezone.now(), timezone=SHANGHAI)


def _period(kind="week", selected_date=None, custom_end=None, *, today=None):
    today = today or _today()
    try:
        result = resolve_operating_periods(
            PeriodKind(kind),
            selected_date=selected_date or today,
            today=today,
            custom_end=custom_end,
        )
    except ValueError as error:
        raise HttpError(422, str(error)) from None
    if (result.query_range.end - result.query_range.start).days > 366:
        raise HttpError(422, "经营查询单次最多367天")
    return result


def _projects(actor, project_ids=None, pm_id=None, *, auth=None):
    query = visible_operating_projects(actor, auth=auth, member_actions=("weekly_read",))
    if project_ids == "":
        return []
    if project_ids is not None:
        try:
            ids = [int(item) for item in project_ids.split(",")]
        except (ValueError, AttributeError):
            raise HttpError(422, "项目范围不合法") from None
        if len(ids) != len(set(ids)) or any(value <= 0 for value in ids):
            raise HttpError(422, "项目范围不合法")
        selected = query.filter(pk__in=ids)
        if selected.count() != len(ids):
            raise HttpError(403, "项目不在当前授权范围内")
        query = selected
    if pm_id is not None:
        query = query.filter(pm_id=pm_id)
    return list(query.select_related("parent").order_by("pk"))


def _fraction(value, exact=None):
    if exact and len(exact) == 2:
        return Fraction(int(exact[0]), int(exact[1]))
    return Fraction(Decimal(value)) if value is not None else None


def _entry(report, period, *, last_success=False):
    from .numeric_policy import BASELINE, includes_legacy_payment_costs, needs_piecework_review

    result = report.result
    state = (
        "failed"
        if getattr(report, "preview_failed", False)
        else "success"
        if not report.pk
        or report.calculation_status == "SUCCEEDED"
        and report.calculation_version == report.desired_version
        else "failed"
        if report.calculation_status == "FAILED"
        else "pending"
    )
    if (
        report.pk
        and state == "success"
        and (
            result.get("baseline_version") != BASELINE
            or needs_piecework_review(result)
            or includes_legacy_payment_costs(result)
        )
    ):
        state = "pending"
    entry = {
        "project_id": report.project_id,
        "project_name": report.project.project_name,
        "confirmed": bool(report.pk),
        "issues": list(
            dict.fromkeys(
                (list(result.get("issues", [])) if state == "success" else [])
                + list(getattr(report, "scope_issues", ()))
            )
        ),
        "calculation_state": state,
        "computed_at": result.get("computed_at"),
        "report_id": report.pk,
        "submission_required": getattr(report, "submission_required", True),
    }
    cutoff = result.get("source_snapshot", {}).get("cutoff")
    required_through = min(period.end, report.week_start + timedelta(days=6), _today()).isoformat()
    if (
        cutoff
        and cutoff < required_through
        and not (last_success or getattr(report, "preview_last_success", False))
    ):
        if state == "success":
            state = "pending"
            entry["calculation_state"] = state
        entry["issues"].append("stale:business_date")
    if state != "success":
        entry["issues"].append("calculation:" + state)
    whole = period.start <= report.week_start and period.end >= report.week_start + timedelta(
        days=6
    )
    for key, field in (("value", "output_value"), ("cost", "total_cost"), ("profit", "profit")):
        if whole:
            metric = result.get("details", {}).get(key, {})
            value = _fraction(result.get(field), metric.get("exact"))
            complete = result.get(key + "_complete", False) and value is not None
        else:
            days = [
                row
                for row in result.get("daily", [])
                if period.start.isoformat() <= row["day"] <= period.end.isoformat()
            ]
            expected = (
                min(period.end, report.week_start + timedelta(days=6))
                - max(period.start, report.week_start)
            ).days + 1
            values = [_fraction(row.get(key), row.get(key + "_exact")) for row in days]
            complete = len(days) == expected and all(value is not None for value in values)
            value = sum(values, Fraction(0)) if complete else None
            if not complete and state == "success":
                reasons = result.get("details", {}).get("allocation", {}).get("issues", [])
                entry["issues"].extend(reasons or ["incomplete:daily_" + key])
        entry[key], entry[key + "_complete"] = (
            value,
            (
                complete
                and state == "success"
                and not getattr(report, "source_reconciliation_only", False)
            ),
        )
    return entry


def _period_weeks(period):
    first_week = period.start - timedelta(days=(period.start.weekday() - 4) % 7)
    return [
        first_week + timedelta(days=7 * i) for i in range((period.end - first_week).days // 7 + 1)
    ]


class _ReportReads:
    """An explicit read lifetime shared by overlapping dashboard windows only."""

    def __init__(
        self,
        projects,
        periods,
        *,
        calculator=None,
        include_empty=False,
        scopes=None,
        report_keys=None,
        calculate_options=None,
        enrich_saved=False,
    ):
        from .december_previews import failed_preview_results, unsubmitted_report
        from .source_reads import ReportSourceReads
        from .week_scope import project_week_scopes

        by_id = {project.pk: project for project in projects}
        weeks = sorted({week for period in periods for week in _period_weeks(period)})
        query = OperatingWeeklyReport.objects.filter(project_id__in=by_id, week_start__in=weeks)
        if report_keys is not None:
            selected = Q(pk__in=[])
            for project_id, week in report_keys:
                selected |= Q(project_id=project_id, week_start=week)
            query = query.filter(selected)
        self.reports = list(query.select_related("project", "project__parent"))
        # A historical selection may be far from today's quick cards. Keep
        # scope reads bounded to the requested runs instead of loading the gap.
        runs = []
        for week in weeks:
            if not runs or week != runs[-1][-1] + timedelta(days=7):
                runs.append([])
            runs[-1].append(week)
        if scopes is None:
            scopes = {}
            for run in runs:
                scopes.update(project_week_scopes(projects, run))
        candidates = {
            key for key, scope in scopes.items() if scope.required or scope.reconciliation_required
        }
        if include_empty:
            # Direct previews explain excluded weeks without enabling creation.
            candidates.update((project.pk, week) for project in projects for week in weeks)
        if report_keys is not None:
            candidates &= report_keys
        existing = {(report.project_id, report.week_start) for report in self.reports}
        previews = [
            unsubmitted_report(by_id[project_id], start)
            for project_id, start in sorted(candidates - existing)
        ]
        failed = (
            failed_preview_results(previews, _today()) if previews and calculator is None else {}
        )
        source_reports = [r for r in previews if (r.project_id, r.week_start) not in failed] + (
            [
                report
                for report in self.reports
                if report.calculation_status == "SUCCEEDED"
                and report.calculation_version == report.desired_version
            ]
            if enrich_saved
            else []
        )
        self.source_reads = (
            ReportSourceReads(source_reports) if source_reports and calculator is None else None
        )
        for report in previews:
            saved = failed.get((report.project_id, report.week_start))
            if saved is not None:
                report.result = saved
                report.preview_last_success = "calculation:last_success" in saved["issues"]
                report.preview_failed = not report.preview_last_success
                continue
            report.result = (
                calculator(report)
                if calculator is not None
                else calculate_report(
                    report, source_reads=self.source_reads, **(calculate_options or {})
                )
            )
        self.reports.extend(previews)
        for report in self.reports:
            scope = scopes.get((report.project_id, report.week_start))
            report.scope_issues = scope.issues if scope else ()
            report.submission_required = bool(scope and scope.required)
            report.source_reconciliation_only = bool(
                scope and scope.reconciliation_required and not scope.required
            )

    def for_period(self, period):
        return [
            report
            for report in self.reports
            if period.start - timedelta(days=6) <= report.week_start <= period.end
        ]


def _period_reports(
    projects,
    period,
    *,
    calculator=None,
    include_inactive=False,
    include_empty=False,
    report_reads=None,
):
    if report_reads is None:
        report_reads = _ReportReads(
            projects, [period], calculator=calculator, include_empty=include_empty
        )
    project_ids = {project.pk for project in projects}
    return [
        report for report in report_reads.for_period(period) if report.project_id in project_ids
    ]


def _period_entries(projects, period, *, report_reads=None):
    return [
        _entry(report, period)
        for report in _period_reports(projects, period, report_reads=report_reads)
        if not report.source_reconciliation_only
    ]


def _project_entries(entries):
    groups = {}
    for entry in entries:
        groups.setdefault(entry["project_id"], []).append(entry)
    result = []
    for project_id, rows in groups.items():
        totals = aggregate_entries(rows)
        result.append(
            {
                "project_id": project_id,
                "project_name": rows[0]["project_name"],
                "issues": list(dict.fromkeys(issue for row in rows for issue in row["issues"])),
                "confirmed": all(row["confirmed"] for row in rows),
                "totals": totals,
                **{
                    key: sum((row[key] for row in rows), Fraction(0))
                    if totals[key]["complete"]
                    else None
                    for key in KEYS
                },
                **{key + "_complete": totals[key]["complete"] for key in KEYS},
            }
        )
    return result


def confirmation_counts(entries):
    missing = [
        row for row in entries if not row["confirmed"] and row.get("submission_required", True)
    ]
    return {
        "unconfirmed_project_count": len({row["project_id"] for row in missing}),
        "unconfirmed_week_count": len(missing),
    }


def summary(
    actor, *, kind="week", selected_date=None, custom_end=None, project_ids=None, pm_id=None
):
    period = _period(kind, selected_date, custom_end)
    auth = authorization(actor)
    projects = _projects(actor, project_ids, pm_id, auth=auth)
    windows = {key: _period(key).query_range for key in ("day", "week", "month")}
    report_reads = _ReportReads(projects, [period.query_range, *windows.values()])
    return summary_projection(
        _summary(projects, period, windows, report_reads),
        aggregate_amount_permissions(actor, projects, auth=auth),
    )


def _summary(projects, period, windows, report_reads):
    entries = _period_entries(projects, period.query_range, report_reads=report_reads)
    quick = {
        key: aggregate_entries(_period_entries(projects, window, report_reads=report_reads))
        for key, window in windows.items()
    }
    return {
        "period": asdict(period.query_range),
        "totals": aggregate_entries(entries),
        "quick": quick,
        "project_count": len({row["project_id"] for row in entries}),
        "source_issue_project_count": len(
            {
                report.project_id
                for report in _period_reports(
                    projects, period.query_range, report_reads=report_reads
                )
                if report.source_reconciliation_only
            }
        ),
        **confirmation_counts(entries),
        "incomplete_project_count": len(
            {
                row["project_id"]
                for row in entries
                if any(not row[key + "_complete"] for key in KEYS)
            }
        ),
        "issues": list(dict.fromkeys(issue for row in entries for issue in row["issues"])),
        "computed_at": min(
            (row["computed_at"] for row in entries if row.get("computed_at")), default=None
        ),
    }


def trend(
    actor,
    *,
    kind="month",
    selected_date=None,
    custom_end=None,
    project_ids=None,
    pm_id=None,
    granularity="day",
):
    period = _period(kind, selected_date, custom_end)
    auth = authorization(actor)
    projects = _projects(actor, project_ids, pm_id, auth=auth)
    return trend_projection(
        _trend(projects, period, granularity),
        aggregate_amount_permissions(actor, projects, auth=auth),
    )


def _trend(projects, period, granularity, report_reads=None):
    if granularity not in {"day", "week", "month"}:
        raise HttpError(422, "不支持的趋势粒度")
    reports = _period_reports(projects, period.query_range, report_reads=report_reads)
    cursor, points = period.query_range.start, []
    while cursor <= period.query_range.end:
        natural_end = (
            cursor
            if granularity == "day"
            else cursor + timedelta(days=6 - (cursor.weekday() - 4) % 7)
            if granularity == "week"
            else cursor.replace(day=monthrange(cursor.year, cursor.month)[1])
        )
        window = DateRange(cursor, min(natural_end, period.query_range.end))
        totals = aggregate_entries(
            _entry(report, window)
            for report in reports
            if not report.source_reconciliation_only
            and report.week_start <= window.end
            and report.week_start + timedelta(days=6) >= window.start
        )
        points.append(
            {
                "start": window.start,
                "end": window.end,
                **{key: totals[key]["value"] for key in KEYS},
                "complete": all(totals[key]["complete"] for key in KEYS),
                "metrics": totals,
            }
        )
        cursor = window.end + timedelta(days=1)
    return {"points": points, "project_ids": [project.pk for project in projects]}


def comparison(
    actor,
    *,
    kind="week",
    selected_date=None,
    custom_end=None,
    project_ids=None,
    pm_id=None,
    mode="default",
    selected_project_ids=None,
    metric="amount",
):
    if metric not in {"amount", "margin"}:
        raise HttpError(422, "不支持的对比指标")
    period = _period(kind, selected_date, custom_end)
    auth = authorization(actor)
    projects = _projects(actor, project_ids, pm_id, auth=auth)
    if mode == "custom" and selected_project_ids is not None:
        chosen = _projects(actor, selected_project_ids, auth=auth)
        if not {p.pk for p in chosen} <= {p.pk for p in projects}:
            raise HttpError(422, "自选项目必须在本图顶部授权范围内")
        projects = chosen
    if mode == "custom" and len(projects) > 10:
        raise HttpError(422, "每张对比图最多选择10个项目")
    return _authorized_comparison(
        actor, projects, period, mode, auth=auth, for_margin=metric == "margin"
    )


def _authorized_comparison(
    actor, projects, period, mode, report_reads=None, *, auth=None, for_margin=False
):
    auth = auth or authorization(actor)
    permissions = aggregate_amount_permissions(actor, projects, auth=auth)
    ranking_allowed = (
        (permissions["profit"] and permissions["value"])
        if for_margin
        else (mode == "custom" or permissions["profit"])
    )
    data = (
        _comparison(projects, period, mode, report_reads)
        if ranking_allowed
        else {
            "items": [],
            "mode": mode,
            "project_ids": [],
        }
    )
    return comparison_projection(
        data,
        {p.pk: amount_permissions(actor, p, auth=auth) for p in projects},
        permissions,
        ranking_permitted=ranking_allowed,
    )


def _comparison(projects, period, mode, report_reads=None):
    entries = select_comparison(
        _project_entries(_period_entries(projects, period.query_range, report_reads=report_reads)),
        mode,
    )
    items = []
    for row in entries:
        totals = row["totals"]
        items.append(
            {
                "project_id": row["project_id"],
                "project_name": row["project_name"],
                **{key: totals[key]["value"] for key in (*KEYS, "margin")},
                "metrics": totals,
            }
        )
    return {"items": items, "mode": mode, "project_ids": [row["project_id"] for row in entries]}


def comparison_periods(
    actor, *, kind="week", selected_date=None, custom_end=None, project_ids=None, pm_id=None
):
    periods = _period(kind, selected_date, custom_end)
    auth = authorization(actor)
    projects = _projects(actor, project_ids, pm_id, auth=auth)
    return periods_projection(
        _comparison_periods(projects, periods),
        aggregate_amount_permissions(actor, projects, auth=auth),
    )


def _comparison_periods(projects, periods, report_reads=None):
    if not periods.can_compare:
        return {
            "periods": asdict(periods),
            "current": None,
            "previous": None,
            "metrics": {
                key: {
                    "status": "waiting"
                    if periods.comparison_status.value == "waiting"
                    else "not_applicable",
                    "label": "待期间结束"
                    if periods.comparison_status.value == "waiting"
                    else "自定义期间无环比",
                    "reasons": [periods.reason.value],
                }
                for key in KEYS
            },
        }
    if report_reads is None:
        report_reads = _ReportReads(projects, [periods.current_range, periods.previous_range])
    current_rows, previous_rows = (
        _period_entries(projects, periods.current_range, report_reads=report_reads),
        _period_entries(projects, periods.previous_range, report_reads=report_reads),
    )
    current, previous = aggregate_entries(current_rows), aggregate_entries(previous_rows)
    metrics = {}
    for key in KEYS:

        def state(rows):
            states = {row["calculation_state"] for row in rows}
            return (
                "failed" if "failed" in states else "pending" if "pending" in states else "success"
            )

        result = compare_amounts(
            current_amount=Decimal(current[key]["value"])
            if current[key]["value"] is not None
            else None,
            previous_amount=Decimal(previous[key]["value"])
            if previous[key]["value"] is not None
            else None,
            metric="output" if key == "value" else key,
            current_complete=current[key]["complete"],
            previous_complete=previous[key]["complete"],
            current_calculation_state=state(current_rows),
            previous_calculation_state=state(previous_rows),
            current_confirmed=current[key]["confirmed"],
            previous_confirmed=previous[key]["confirmed"],
            current_reasons=tuple(current[key]["issues"]),
            previous_reasons=tuple(previous[key]["issues"]),
        )
        metrics[key] = {
            name: str(value) if isinstance(value, Decimal) else value
            for name, value in asdict(result).items()
        }
    return {
        "periods": asdict(periods),
        "current": current,
        "previous": previous,
        "excluded_source_project_count": len(
            {
                report.project_id
                for window in (periods.current_range, periods.previous_range)
                for report in _period_reports(projects, window, report_reads=report_reads)
                if report.source_reconciliation_only
            }
        ),
        "metrics": metrics,
    }


def _select_projects(projects, project_ids=None, pm_id=None):
    """Select from this request's authorized project pool; never widen a panel."""
    if project_ids == "":
        return []
    if project_ids is not None:
        try:
            ids = [int(item) for item in project_ids.split(",")]
        except (ValueError, AttributeError):
            raise HttpError(422, "项目范围不合法") from None
        if len(ids) != len(set(ids)) or any(value <= 0 for value in ids):
            raise HttpError(422, "项目范围不合法")
        selected = [project for project in projects if project.pk in ids]
        if len(selected) != len(ids):
            raise HttpError(403, "项目不在当前授权范围内")
        projects = selected
    return [project for project in projects if pm_id is None or project.pm_id == pm_id]


def _comparison_projects(authorized, projects, mode, selected_project_ids):
    if mode not in {"default", "custom", "positive", "negative"}:
        raise HttpError(422, "不支持的对比模式")
    if mode == "custom" and selected_project_ids is not None:
        chosen = _select_projects(authorized, selected_project_ids)
        if not {project.pk for project in chosen} <= {project.pk for project in projects}:
            raise HttpError(422, "自选项目必须在本图顶部授权范围内")
        projects = chosen
    if mode == "custom" and len(projects) > 10:
        raise HttpError(422, "每张对比图最多选择10个项目")
    return projects


def dashboard_read(
    actor,
    *,
    kind="week",
    selected_date=None,
    custom_end=None,
    project_ids=None,
    pm_id=None,
    trend_project_ids=None,
    include_trend=True,
    granularity="day",
    mode="default",
    selected_project_ids=None,
    margin_mode="default",
    margin_selected_project_ids=None,
):
    """One authorized, request-local source batch for every dashboard panel."""
    today = _today()
    period = _period(kind, selected_date, custom_end, today=today)
    windows = {key: _period(key, today=today).query_range for key in ("day", "week", "month")}
    if include_trend and granularity not in {"day", "week", "month"}:
        raise HttpError(422, "不支持的趋势粒度")
    auth = authorization(actor)
    authorized = _projects(actor, auth=auth)
    projects = _select_projects(authorized, project_ids, pm_id)
    trend_projects = _select_projects(authorized, trend_project_ids) if include_trend else []
    amount_projects = _comparison_projects(authorized, projects, mode, selected_project_ids)
    margin_projects = _comparison_projects(
        authorized, projects, margin_mode, margin_selected_project_ids
    )
    ranges = [period.query_range, *windows.values()]
    if period.can_compare:
        ranges.extend([period.current_range, period.previous_range])
    selected_ids = {project.pk for project in projects + trend_projects}
    source_projects = [project for project in authorized if project.pk in selected_ids]
    reads = _ReportReads(
        source_projects, ranges, calculate_options={"include_calculation_detail": False}
    )
    comparison_result = _authorized_comparison(
        actor, amount_projects, period, mode, reads, auth=auth
    )
    margin_result = (
        comparison_result
        if margin_mode == mode
        and margin_projects == amount_projects
        and comparison_result["amount_permissions"]["value"]
        and comparison_result["amount_permissions"]["profit"]
        else _authorized_comparison(
            actor, margin_projects, period, margin_mode, reads, auth=auth, for_margin=True
        )
    )
    return {
        "summary": summary_projection(
            _summary(projects, period, windows, reads),
            aggregate_amount_permissions(actor, projects, auth=auth),
        ),
        "trend": trend_projection(
            _trend(trend_projects, period, granularity, reads),
            aggregate_amount_permissions(actor, trend_projects, auth=auth),
        )
        if include_trend
        else None,
        "comparison": comparison_result,
        "margin_comparison": margin_result,
        "periods": periods_projection(
            _comparison_periods(projects, period, reads),
            aggregate_amount_permissions(actor, projects, auth=auth),
        ),
    }
