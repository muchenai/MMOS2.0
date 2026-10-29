"""Scoped project lifetime cost projection; no writes or external source reads."""

from copy import copy
from datetime import timedelta
from fractions import Fraction

from django.db.models import Max, Min
from django.utils import timezone
from ninja.errors import HttpError

from modules.payroll.services import can_manage_position_costs

from ...models import (
    OperatingWeeklyReport,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
)
from ..access import project_for_actor
from ..output_trial_scope import trial_output_filter
from .access import require_project
from .cost_detail import COMPONENTS
from .dashboard import _entry, _fraction, _metric, _period_reports, _today, aggregate_entries
from .periods import DateRange
from .recalculation import issue_message
from .sources import calculate_report


def _issue(code):
    messages = {
        "no_records": "暂无可计算数据，请先配置并同步产出表",
        "calculation:pending": "最新输入待重算，未显示旧汇总和新明细",
        "calculation:failed": "本次经营计算失败，请查看经营周报",
        "incomplete:internal_cost": "内部出勤成本不完整，请核对工时和岗位成本标准",
        "incomplete:external_cost": "外部成本不完整，请核对外部类别、费率和试标费用",
        "incomplete:external_trial_cost": "外部试标费用不完整，不能默认为零",
    }
    return {"code": code, "message": messages.get(code) or issue_message(code)}


def _range(project, date_from, date_to):
    today = _today()
    if (date_from is None) != (date_to is None):
        raise HttpError(422, "请选择完整的起止日期")
    if date_from is not None:
        if date_to < date_from or date_to > today:
            raise HttpError(422, "日期范围无效或超过今天")
        if (date_to - date_from).days > 366:
            raise HttpError(422, "自定义查询最多367天；查看全部请使用全部期间")
        return DateRange(date_from, date_to)
    config = ProjectOutputConfiguration.objects.filter(project=project).first()
    source = config.logical_source_id if config else ""
    facts = ProjectOutputFact.objects.filter(
        trial_output_filter(),
        project=project,
        logical_source_id=source,
        record_kind="DETAIL",
        work_date__lte=today,
    ).aggregate(lo=Min("work_date"), hi=Max("work_date"))
    jobs = ProjectOutputSyncJob.objects.filter(
        project=project,
        logical_source_id=source,
        source_version=config.version if config else 0,
        status="SUCCEEDED",
        error_count=0,
        date_from__lte=today,
    ).aggregate(lo=Min("date_from"), hi=Max("date_to"))
    reports = OperatingWeeklyReport.objects.filter(
        project=project, week_start__lte=today
    ).aggregate(lo=Min("week_start"), hi=Max("week_start"))
    starts = [
        day
        for day in (project.started_on, facts["lo"], jobs["lo"], reports["lo"])
        if day and day <= today
    ]
    if not starts:
        return None
    ends = [
        day
        for day in (
            project.ended_on,
            facts["hi"],
            jobs["hi"],
            reports["hi"] + timedelta(days=6) if reports["hi"] else None,
        )
        if day
    ]
    end = min(today, max(ends)) if project.ended_on and ends else today
    return DateRange(min(starts), max(min(starts), end))


def _enrich(report):
    if not report.pk:
        return report
    current = (
        report.calculation_status == "SUCCEEDED"
        and report.calculation_version == report.desired_version
    )
    if not current:
        return report
    fresh = calculate_report(report, include_cost_detail=True)
    report = copy(report)
    if (
        not report.result.get("input_fingerprint")
        or fresh["input_fingerprint"] != report.result["input_fingerprint"]
    ):
        report.calculation_status = "PENDING"
        return report
    report.result = fresh
    return report


def _component(report, period, key, ready):
    detail = report.result.get("cost_detail", {})
    whole = period.start <= report.week_start and period.end >= report.week_start + timedelta(
        days=6
    )
    if whole:
        rows = [detail.get("components", {}).get(key, {})]
    else:
        rows = [
            row["components"][key]
            for row in detail.get("daily", [])
            if period.start.isoformat() <= row["day"] <= period.end.isoformat()
        ]
        expected = (
            min(period.end, report.week_start + timedelta(days=6))
            - max(period.start, report.week_start)
        ).days + 1
        if len(rows) != expected:
            rows.append({})
    complete = ready and bool(rows) and all(row.get("complete") for row in rows)
    value = (
        sum((_fraction(row["value"], row.get("exact")) for row in rows), Fraction(0))
        if complete
        else None
    )
    issues = [issue for row in rows for issue in row.get("issues", [])]
    return value, complete, issues or ([] if complete else ["incomplete:" + key])


def project_cost_profit(actor, project_id, *, date_from=None, date_to=None, offset=0, limit=50):
    project_for_actor(actor, project_id)
    project = require_project(actor, project_id)
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页范围不合法")
    period = _range(project, date_from, date_to)
    allowed = can_manage_position_costs(actor)
    reports = (
        _period_reports(
            [project],
            period,
            calculator=lambda report: calculate_report(report, include_cost_detail=True),
            include_inactive=True,
        )
        if period
        else []
    )
    entries, rows, pieces = [], [], {key: [] for key in COMPONENTS}
    missing = 0
    for report in reports:
        report = _enrich(report)
        entry = _entry(report, period)
        entries.append(entry)
        ready = entry["calculation_state"] == "success"
        if "missing:project_week_source" in entry["issues"]:
            missing += 1
        for key in COMPONENTS:
            pieces[key].append(_component(report, period, key, ready))
        if ready and allowed:
            rows.extend(
                row
                for row in report.result.get("cost_detail", {}).get("rows", [])
                if period.start <= row["work_date"] <= period.end
            )
    rows.sort(key=lambda row: (row["work_date"], row["id"]), reverse=True)
    components = {}
    confirmed = bool(reports) and all(report.pk for report in reports)
    for key, values in pieces.items():
        complete = bool(values) and all(row[1] for row in values)
        value = sum((row[0] for row in values), Fraction(0)) if complete else None
        issues = [issue for row in values for issue in row[2]] or ([] if values else ["no_records"])
        components[key] = _metric(value, complete, issues, confirmed)
    issues = list(
        dict.fromkeys(
            [issue for row in entries for issue in row["issues"]]
            + [issue for item in components.values() for issue in item["issues"]]
        )
    )
    return {
        "project_id": project.pk,
        "scope": "all" if date_from is None else "custom",
        "date_from": period.start if period else None,
        "date_to": period.end if period else None,
        "totals": aggregate_entries(entries)
        if period
        else {
            key: _metric(None, False, ["no_records"], False)
            for key in ("value", "cost", "profit", "margin")
        },
        "components": components,
        "can_view_details": allowed,
        "rows": rows[offset : offset + limit],
        "row_count": len(rows),
        "offset": offset,
        "limit": limit,
        "missing_week_count": missing,
        "issues": [_issue(code) for code in issues],
        "computed_at": timezone.now(),
    }
