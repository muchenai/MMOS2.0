"""Read-only scoped operating totals and independent graph project pools."""

from calendar import monthrange
from dataclasses import asdict
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.models import OperatingWeeklyReport

from .access import authorization
from .amount_access import aggregate_amount_permissions, amount_permissions, subtotal_permissions
from .amount_projection import (
    comparison_projection,
    periods_projection,
    summary_projection,
    trend_projection,
)
from .comparisons import compare_amounts
from .dashboard_scope import allocated_revenue, dashboard_pool, overlaps, select_scope
from .groups import parse_ids, resolve_projects, select_projects
from .periods import DateRange, PeriodKind, resolve_operating_periods
from .scoped_totals import scoped_totals
from .sources import RETAINED_OUTPUT, amount_text, calculate_report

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


def _slices(entries):
    # Keep each report as one business row for counts/rank; sum its actual date
    # slices so a missing slice does not discard the known part of that report.
    return (part for row in entries for part in row.get("slices", (row,)))


def aggregate_entries(entries):
    entries = list(_slices(entries))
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
    stale_ranges = [span for row in entries for span in row.get("stale_ranges", ())]
    if stale_ranges:
        for metric in totals.values():
            metric["stale_ranges"] = stale_ranges
        totals["margin"]["issues"].append("calculation:failed")
    if any(row.get("scope_label") for row in entries):
        for metric in totals.values():
            metric["scope_label"] = "筛选范围小计"
    return totals


def _company_cost(entries, *, include_project):
    rows = []
    for row in _slices(entries):
        value = row.get("company_borne_cost")
        complete = row.get("company_borne_cost_complete", False)
        if include_project:
            complete = complete and row["cost_complete"]
            value = value + row["cost"] if complete else None
        rows.append({**row, "cost": value, "cost_complete": complete})
    return aggregate_entries(rows)["cost"]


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
        period_kind = PeriodKind(kind)
    except ValueError:
        raise HttpError(422, "统计周期参数无效") from None
    try:
        result = resolve_operating_periods(
            period_kind,
            selected_date=selected_date or today,
            today=today,
            custom_end=custom_end,
        )
    except OverflowError:
        raise HttpError(422, "统计周期超出可用日期范围") from None
    except ValueError as error:
        raise HttpError(422, str(error)) from None
    # 周报需回看起日前 6 天，末日所在的周五还需能展开到下周四。
    for window in _windows(result):
        if window.start < date.min + timedelta(days=6) or window.end == date.max:
            raise HttpError(422, "统计周期超出可用日期范围")
    if (result.query_range.end - result.query_range.start).days > 366:
        raise HttpError(422, "经营查询单次最多367天")
    return result


def _projects(actor, project_ids=None, pm_id=None, *, group_ids=None, auth=None, periods=None):
    if periods is None:
        return resolve_projects(actor, project_ids, pm_id, group_ids=group_ids, auth=auth)
    from .groups import GROUP_SCOPE_MESSAGE

    ids, groups = parse_ids(project_ids), parse_ids(group_ids, GROUP_SCOPE_MESSAGE)
    selection = None
    if ids is not None or groups is not None:
        selection = Q(pk__in=ids or ()) | Q(pk__in=groups or ()) | Q(parent_id__in=groups or ())
    pool = dashboard_pool(actor, auth, periods, selection=selection)
    return select_scope(pool, ids, groups, pm_id)


def _windows(period, quick=None):
    return [
        p
        for p in (
            period.query_range,
            period.previous_range,
            period.current_range,
            *(quick or {}).values(),
        )
        if p is not None
    ]


def _fraction(value, exact=None):
    if exact and len(exact) == 2:
        return Fraction(int(exact[0]), int(exact[1]))
    return Fraction(Decimal(value)) if value is not None else None


def _snapshot_state(report, retain_failed):
    from .numeric_policy import BASELINE, includes_legacy_payment_costs, needs_piecework_review

    if not report.pk:
        if getattr(report, "preview_last_success", False):
            return "failed", retain_failed
        if getattr(report, "preview_failed", False):
            return "failed", False
        return "success", True
    result = report.result
    compatible = (
        result.get("baseline_version") == BASELINE
        and not needs_piecework_review(result)
        and not includes_legacy_payment_costs(result)
    )
    if report.calculation_status == "FAILED":
        # Failure changes the job state, not the last published result/version.
        published = (
            0 < report.calculation_version <= report.desired_version
            and result.get("input_version", report.calculation_version)
            == report.calculation_version
            and result.get("calculation_status", "SUCCEEDED") == "SUCCEEDED"
        )
        return "failed", retain_failed and compatible and published
    if (
        compatible
        and report.calculation_status == "SUCCEEDED"
        and report.calculation_version == report.desired_version
    ):
        return "success", True
    return "pending", False


def _entry(report, period, *, retain_failed=False):
    result = report.result
    state, usable = _snapshot_state(report, retain_failed)
    week_end = report.week_start + timedelta(days=6)
    start, end = max(period.start, report.week_start), min(period.end, week_end)
    cutoff = (result.get("source_snapshot") or {}).get("cutoff")
    stale_cutoff = isinstance(cutoff, str) and cutoff and cutoff < min(end, _today()).isoformat()
    if stale_cutoff and state == "success":
        state, usable = "pending", False
    computed_at = result.get("computed_at")
    if not computed_at and getattr(report, "computed_at", None):
        computed_at = report.computed_at.isoformat()
    entry = {
        "project_id": report.project_id,
        "project_name": report.project.project_name,
        "confirmed": bool(report.pk),
        "issues": list(
            dict.fromkeys(
                (
                    list(result.get("issues", []))
                    # Non-blocking, but the kept amounts must name the failed refresh.
                    + [code for code in result.get("warnings", []) if code == RETAINED_OUTPUT]
                    if usable
                    else []
                )
                + list(getattr(report, "scope_issues", ()))
            )
        ),
        "calculation_state": state,
        "snapshot_usable": usable,
        "computed_at": computed_at,
        "stale_ranges": [
            {
                "project_id": report.project_id,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "computed_at": computed_at,
            }
        ]
        if state == "failed" and usable
        else [],
        "report_id": report.pk,
        "submission_required": getattr(report, "submission_required", True),
    }
    if stale_cutoff:
        entry["issues"].append("stale:business_date")
    if state != "success":
        entry["issues"].append("calculation:" + state)
    whole = start == report.week_start and end == week_end
    if usable and not whole:
        first, last = start.isoformat(), end.isoformat()
        days = [row for row in result.get("daily", []) if first <= row["day"] <= last]
        covered = len(days) == len({row["day"] for row in days}) == (end - start).days + 1
    for key, field in (("value", "output_value"), ("cost", "total_cost"), ("profit", "profit")):
        if not usable:
            entry[key], entry[key + "_complete"] = None, False
            continue
        if whole:
            metric = result.get("details", {}).get(key, {})
            value = _fraction(result.get(field), metric.get("exact"))
            complete = result.get(key + "_complete", False) and value is not None
        else:
            values = [_fraction(row.get(key), row.get(key + "_exact")) for row in days]
            complete = covered and all(value is not None for value in values)
            value = sum(values, Fraction(0)) if complete else None
            if not complete:
                reasons = result.get("details", {}).get("allocation", {}).get("issues", [])
                entry["issues"].extend(reasons or ["incomplete:daily_" + key])
        entry[key] = value
        entry[key + "_complete"] = complete and not getattr(
            report, "source_reconciliation_only", False
        )
    from .trial_costs import adjust_trial_entry

    return adjust_trial_entry(report, period, entry)


def _covered_windows(report, windows):
    """Split only failed reads: daily zeros after the published cutoff are not facts."""
    if not (
        (report.pk and report.calculation_status == "FAILED")
        or getattr(report, "preview_last_success", False)
    ):
        for window in windows:
            yield window, True
        return
    cutoff = (report.result.get("source_snapshot") or {}).get("cutoff")
    try:
        last = date.fromisoformat(cutoff) if cutoff else None
    except (TypeError, ValueError):
        last = None
    for window in windows:
        if last is None or last < window.start:
            yield window, False
        elif last < window.end:
            yield DateRange(window.start, last), True
            yield DateRange(last + timedelta(days=1), window.end), False
        else:
            yield window, True


def scoped_entry(report, project, period):
    windows = overlaps(report, project, period)
    if not windows:
        return None
    rows = []
    for window, covered in _covered_windows(report, windows):
        row = _entry(report, window, retain_failed=covered)
        if not covered:
            row["company_borne_cost"], row["company_borne_cost_complete"] = None, False
            if "stale:business_date" not in row["issues"]:
                row["issues"].append("stale:business_date")
        restricted = getattr(project, "operating_segment_only", False)
        if restricted:
            row["scope_label"] = "筛选范围小计"
        if (
            restricted
            and report.pk
            and row["snapshot_usable"]
            and (window.end - window.start).days < 6
        ):
            value = allocated_revenue(report, window)
            row["value"] = value
            row["value_complete"] = value is not None and not report.source_reconciliation_only
            row["profit_complete"] = row["value_complete"] and row["cost_complete"]
            row["profit"] = value - row["cost"] if row["profit_complete"] else None
            if value is None:
                row["issues"].append("incomplete:manager_value_allocation")
        if any(
            s.manager_id is None and s.start <= window.end and s.end >= window.start
            for s in getattr(project, "operating_segments", ())
        ):
            row["issues"].append("unknown:project_manager")
        rows.append(row)
    if len(rows) == 1:
        return rows[0]
    combined = {
        **rows[0],
        "slices": rows,
        "snapshot_usable": all(row["snapshot_usable"] for row in rows),
        "calculation_state": next(
            (row["calculation_state"] for row in rows if row["calculation_state"] != "success"),
            "success",
        ),
        "stale_ranges": [span for row in rows for span in row["stale_ranges"]],
        "issues": list(dict.fromkeys(code for row in rows for code in row["issues"])),
    }
    for key in (*KEYS, "company_borne_cost"):
        complete = all(row.get(key + "_complete", False) for row in rows)
        combined[key + "_complete"] = complete
        combined[key] = sum((row[key] for row in rows), Fraction()) if complete else None
    return combined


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

        from .trial_costs import prepare_trial_costs

        prepare_trial_costs(self.reports)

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
    by_id = {project.pk: project for project in projects}
    return [
        report
        for report in report_reads.for_period(period)
        if report.project_id in by_id and overlaps(report, by_id[report.project_id], period)
    ]


def _period_entries(projects, period, *, report_reads=None):
    by_id = {p.pk: p for p in projects}
    return [
        entry
        for report in _period_reports(projects, period, report_reads=report_reads)
        if not report.source_reconciliation_only
        and (entry := scoped_entry(report, by_id[report.project_id], period)) is not None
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
    actor,
    *,
    include_actual=False,
    kind="week",
    selected_date=None,
    custom_end=None,
    project_ids=None,
    pm_id=None,
    group_ids=None,
):
    period = _period(kind, selected_date, custom_end)
    auth = authorization(actor)
    windows = {key: _period(key).query_range for key in ("day", "week", "month")}
    projects = _projects(
        actor,
        project_ids,
        pm_id,
        group_ids=group_ids,
        auth=auth,
        periods=[period.query_range, *windows.values()],
    )
    report_reads = _ReportReads(projects, [period.query_range, *windows.values()])
    return summary_projection(
        _summary(
            projects,
            period,
            windows,
            report_reads,
            actor=actor,
            auth=auth,
            include_actual=include_actual,
            company=pm_id is None,
        ),
        subtotal_permissions(actor, projects, auth=auth),
    )


def _summary(projects, period, windows, report_reads, *, actor, auth, include_actual, company):
    entries = _period_entries(projects, period.query_range, report_reads=report_reads)
    quick = {
        key: scoped_totals(_period_entries(projects, window, report_reads=report_reads), projects)
        for key, window in windows.items()
    }
    actual = {}
    if include_actual:
        from .actual_costs import actual_period

        missing = {
            report.project_id
            for report in _period_reports(projects, period.query_range, report_reads=report_reads)
            if report.source_reconciliation_only
            or any(
                issue in report.result.get("issues", ())
                for issue in (
                    "incomplete:output_date_coverage",
                    "missing:configured_output_source",
                    "missing:attendance_hours",
                    "missing:project_week_source",
                )
            )
        }
        actual["actual"] = actual_period(
            actor,
            projects,
            period.query_range,
            auth=auth,
            missing_sources=missing,
            company=company,
        )
    return {
        **actual,
        "period": asdict(period.query_range),
        "totals": scoped_totals(entries, projects),
        "quick": quick,
        "company_borne_cost": scoped_totals(entries, projects, company=False)["cost"],
        "cost_including_company": scoped_totals(entries, projects, company=True)["cost"],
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
    group_ids=None,
):
    period = _period(kind, selected_date, custom_end)
    auth = authorization(actor)
    projects = _projects(
        actor, project_ids, pm_id, group_ids=group_ids, auth=auth, periods=[period.query_range]
    )
    return trend_projection(
        _trend(projects, period, granularity),
        subtotal_permissions(actor, projects, auth=auth),
    )


def _trend(projects, period, granularity, report_reads=None):
    if granularity not in {"day", "week", "month"}:
        raise HttpError(422, "不支持的趋势粒度")
    reports = _period_reports(projects, period.query_range, report_reads=report_reads)
    by_id = {p.pk: p for p in projects}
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
        totals = scoped_totals(
            (
                entry
                for report in reports
                if not report.source_reconciliation_only
                and (entry := scoped_entry(report, by_id[report.project_id], window)) is not None
            ),
            projects,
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
    group_ids=None,
):
    if metric not in {"amount", "margin"}:
        raise HttpError(422, "不支持的对比指标")
    period = _period(kind, selected_date, custom_end)
    auth = authorization(actor)
    projects = _projects(
        actor, project_ids, pm_id, group_ids=group_ids, auth=auth, periods=[period.query_range]
    )
    if mode == "custom" and selected_project_ids is not None:
        chosen = _projects(actor, selected_project_ids, auth=auth, periods=[period.query_range])
        if not {p.pk for p in chosen} <= {p.pk for p in projects}:
            raise HttpError(422, "自选项目必须在本图顶部授权范围内")
        chosen_ids = {p.pk for p in chosen}
        projects = [p for p in projects if p.pk in chosen_ids]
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
    from .group_rankings import rank_groups

    if report_reads is None:
        report_reads = _ReportReads(projects, [period.query_range])
    if mode not in {"default", "positive", "negative", "custom"}:
        raise HttpError(422, "不支持的对比模式")
    ranks = rank_groups(
        _period_entries(projects, period.query_range, report_reads=report_reads), projects, mode
    )
    if mode != "custom":
        items = [
            {
                "project_id": g["group_id"],
                "project_name": g["group_name"],
                "metrics": g["metrics"],
                "amount_permissions": dict.fromkeys(KEYS, True),
                **{k: m["value"] for k, m in g["metrics"].items()},
            }
            for g in ranks["ranked_groups"]
        ]
        return {
            **ranks,
            "mode": mode,
            "items": items,
            "project_ids": [row["project_id"] for row in items],
            "ranking_permitted": bool(items) or ranking_allowed,
            "amount_permissions": permissions,
        }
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
        {**data, **ranks},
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
    actor,
    *,
    kind="week",
    selected_date=None,
    custom_end=None,
    project_ids=None,
    pm_id=None,
    group_ids=None,
):
    periods = _period(kind, selected_date, custom_end)
    auth = authorization(actor)
    projects = _projects(
        actor, project_ids, pm_id, group_ids=group_ids, auth=auth, periods=_windows(periods)
    )
    return periods_projection(
        _comparison_periods(projects, periods),
        subtotal_permissions(actor, projects, auth=auth),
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
    current, previous = (
        scoped_totals(current_rows, projects),
        scoped_totals(previous_rows, projects),
    )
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


def _select_projects(projects, project_ids=None, pm_id=None, *, group_ids=None):
    """Select from this request's authorized project pool; never widen a panel."""
    return select_projects(projects, project_ids, pm_id, group_ids=group_ids)


def _trend_projects(authorized, projects, trend_project_ids):
    if trend_project_ids is None:
        return projects
    chosen = _select_projects(authorized, trend_project_ids)
    if not {project.pk for project in chosen} <= {project.pk for project in projects}:
        raise HttpError(422, "趋势自选项目必须在本图顶部授权范围内")
    chosen_ids = {p.pk for p in chosen}
    return [p for p in projects if p.pk in chosen_ids]


def _comparison_projects(authorized, projects, mode, selected_project_ids):
    if mode not in {"default", "custom", "positive", "negative"}:
        raise HttpError(422, "不支持的对比模式")
    if mode == "custom" and selected_project_ids is not None:
        chosen = _select_projects(authorized, selected_project_ids)
        if not {project.pk for project in chosen} <= {project.pk for project in projects}:
            raise HttpError(422, "自选项目必须在本图顶部授权范围内")
        chosen_ids = {p.pk for p in chosen}
        projects = [p for p in projects if p.pk in chosen_ids]
    if mode == "custom" and len(projects) > 10:
        raise HttpError(422, "每张对比图最多选择10个项目")
    return projects


def dashboard_read(
    actor,
    *,
    include_actual=False,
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
    group_ids=None,
):
    """One authorized, request-local source batch for every dashboard panel."""
    today = _today()
    period = _period(kind, selected_date, custom_end, today=today)
    windows = {key: _period(key, today=today).query_range for key in ("day", "week", "month")}
    if include_trend and granularity not in {"day", "week", "month"}:
        raise HttpError(422, "不支持的趋势粒度")
    auth = authorization(actor)
    authorized = _projects(actor, auth=auth, periods=_windows(period, windows))
    projects = select_scope(authorized, project_ids, group_ids, pm_id)
    trend_projects = (
        _trend_projects(authorized, projects, trend_project_ids) if include_trend else []
    )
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
            _summary(
                projects,
                period,
                windows,
                reads,
                actor=actor,
                auth=auth,
                include_actual=include_actual,
                company=pm_id is None,
            ),
            subtotal_permissions(actor, projects, auth=auth),
        ),
        "trend": trend_projection(
            _trend(trend_projects, period, granularity, reads),
            subtotal_permissions(actor, trend_projects, auth=auth),
        )
        if include_trend
        else None,
        "comparison": comparison_result,
        "margin_comparison": margin_result,
        "periods": periods_projection(
            _comparison_periods(projects, period, reads),
            subtotal_permissions(actor, projects, auth=auth),
        ),
    }
