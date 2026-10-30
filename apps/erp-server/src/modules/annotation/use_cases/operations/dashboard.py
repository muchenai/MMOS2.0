"""Read-only scoped operating totals and independent graph project pools."""

from calendar import monthrange
from dataclasses import asdict
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from django.db.models import F
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.models import OperatingWeeklyReport, ProjectOutputFact, ProjectOutputSyncJob

from ..output_trial_scope import trial_output_filter
from .access import visible_operating_projects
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


def _period(kind="week", selected_date=None, custom_end=None):
    try:
        result = resolve_operating_periods(
            PeriodKind(kind),
            selected_date=selected_date or _today(),
            today=_today(),
            custom_end=custom_end,
        )
    except ValueError as error:
        raise HttpError(422, str(error)) from None
    if (result.query_range.end - result.query_range.start).days > 366:
        raise HttpError(422, "经营查询单次最多367天")
    return result


def _projects(actor, project_ids=None, pm_id=None):
    query = visible_operating_projects(actor)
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


def _entry(report, period):
    from .numeric_policy import BASELINE

    result = report.result
    state = (
        "success"
        if not report.pk
        or report.calculation_status == "SUCCEEDED"
        and report.calculation_version == report.desired_version
        else "failed"
        if report.calculation_status == "FAILED"
        else "pending"
    )
    if report.pk and result.get("baseline_version") != BASELINE and state == "success":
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
    }
    cutoff = result.get("source_snapshot", {}).get("cutoff")
    required_through = min(period.end, report.week_start + timedelta(days=6), _today()).isoformat()
    if cutoff and cutoff < required_through:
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
        entry[key], entry[key + "_complete"] = value, complete and state == "success"
    return entry


def _period_reports(
    projects, period, *, calculator=None, include_inactive=False, include_empty=False
):
    calculator = calculator or calculate_report
    ids = [project.pk for project in projects]
    reports = list(
        OperatingWeeklyReport.objects.filter(
            project_id__in=ids,
            week_start__gte=period.start - timedelta(days=6),
            week_start__lte=period.end,
        ).select_related("project", "project__parent")
    )
    existing = {(report.project_id, report.week_start) for report in reports}
    by_id = {project.pk: project for project in projects}
    output_dates = (
        ProjectOutputFact.objects.filter(
            trial_output_filter(),
            project_id__in=ids,
            logical_source_id=F("project__projectoutputconfiguration__logical_source_id"),
            record_kind="DETAIL",
            work_date__range=(period.start, min(period.end, _today())),
        )
        .values_list("project_id", "work_date")
        .distinct()
    )
    auto_keys = {
        (project_id, day - timedelta(days=(day.weekday() - 4) % 7))
        for project_id, day in output_dates
    }
    # Reports retain manual-only costs. Preview only project-weeks with actual
    # detail facts; successful empty syncs and inactive weeks add no placeholders.
    candidates = set(auto_keys)
    from .week_scope import project_week_scopes

    first_week = period.start - timedelta(days=(period.start.weekday() - 4) % 7)
    weeks = [
        first_week + timedelta(days=7 * i) for i in range((period.end - first_week).days // 7 + 1)
    ]
    scopes = project_week_scopes(projects, weeks)
    required_keys = {key for key, scope in scopes.items() if scope.required}
    candidates.update(required_keys)
    if include_empty:
        # Explicit weekly-report forms still need an editable empty preview.
        first_week = period.start - timedelta(days=(period.start.weekday() - 4) % 7)
        candidates.update(
            (project.pk, first_week + timedelta(days=7 * offset))
            for project in projects
            for offset in range((period.end - first_week).days // 7 + 1)
        )
    if include_inactive:
        problem_jobs = (
            ProjectOutputSyncJob.objects.filter(
                project_id__in=ids,
                logical_source_id=F("project__projectoutputconfiguration__logical_source_id"),
                source_version=F("project__projectoutputconfiguration__version"),
                date_from__lte=period.end,
                date_to__gte=period.start,
            )
            .exclude(status="SUCCEEDED", error_count=0)
            .values_list("project_id", "date_from", "date_to")
        )
        for project_id, lo, hi in problem_jobs:
            anchor = max(lo, period.start)
            week = anchor - timedelta(days=(anchor.weekday() - 4) % 7)
            while week <= min(hi, period.end):
                candidates.add((project_id, week))
                week += timedelta(days=7)
    for project_id, start in sorted(candidates - existing):
        report = SimpleNamespace(
            pk=None,
            project_id=project_id,
            project=by_id[project_id],
            week_start=start,
            first_submitted_at=None,
            checked_quantity=None,
            subsidy=None,
            extra_cost=None,
            version=0,
            desired_version=0,
        )
        report.result = calculator(report)
        # No facts and no unresolved read failure: this is an empty week, not a
        # missing-data placeholder. Later successful reads may resolve old jobs.
        if (
            not include_empty
            and (project_id, start) not in auto_keys
            and (project_id, start) not in required_keys
            and "incomplete:output_date_coverage" not in (report.result.get("issues", []))
        ):
            continue
        reports.append(report)
    for report in reports:
        scope = scopes.get((report.project_id, report.week_start))
        report.scope_issues = scope.issues if scope else ()
    return reports


def _period_entries(projects, period):
    return [_entry(report, period) for report in _period_reports(projects, period)]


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
    missing = [row for row in entries if not row["confirmed"]]
    return {
        "unconfirmed_project_count": len({row["project_id"] for row in missing}),
        "unconfirmed_week_count": len(missing),
    }


def summary(
    actor, *, kind="week", selected_date=None, custom_end=None, project_ids=None, pm_id=None
):
    period = _period(kind, selected_date, custom_end)
    projects = _projects(actor, project_ids, pm_id)
    entries = _period_entries(projects, period.query_range)
    quick = {}
    for key in ("day", "week", "month"):
        window = _period(key).query_range
        quick[key] = aggregate_entries(_period_entries(projects, window))
    return {
        "period": asdict(period.query_range),
        "totals": aggregate_entries(entries),
        "quick": quick,
        "project_count": len({row["project_id"] for row in entries}),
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
    projects = _projects(actor, project_ids, pm_id)
    if granularity not in {"day", "week", "month"}:
        raise HttpError(422, "不支持的趋势粒度")
    reports = _period_reports(projects, period.query_range)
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
            if report.week_start <= window.end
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
):
    period = _period(kind, selected_date, custom_end)
    projects = _projects(actor, project_ids, pm_id)
    if mode == "custom" and selected_project_ids is not None:
        chosen = _projects(actor, selected_project_ids)
        if not {p.pk for p in chosen} <= {p.pk for p in projects}:
            raise HttpError(422, "自选项目必须在本图顶部授权范围内")
        projects = chosen
    if mode == "custom" and len(projects) > 10:
        raise HttpError(422, "每张对比图最多选择10个项目")
    entries = select_comparison(
        _project_entries(_period_entries(projects, period.query_range)), mode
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
    projects = _projects(actor, project_ids, pm_id)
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
    current_rows, previous_rows = (
        _period_entries(projects, periods.current_range),
        _period_entries(projects, periods.previous_range),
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
        "metrics": metrics,
    }
