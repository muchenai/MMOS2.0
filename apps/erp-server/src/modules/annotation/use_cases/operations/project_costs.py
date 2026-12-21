"""Scoped project lifetime cost projection; no writes or external source reads."""

from copy import copy
from datetime import date, timedelta
from fractions import Fraction

from django.db.models import Max, Min
from django.utils import timezone
from ninja.errors import HttpError

from ...models import (
    OperatingWeeklyReport,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
)
from ..access import project_for_actor
from ..output_access import output_authorization, output_sync_allowed
from ..output_sources import output_allowed
from ..output_trial_scope import trial_output_filter
from .access import authorization, require_project
from .actual_costs import actual_period
from .amount_projection import project_cost_projection
from .approved_settlement import approved_settlement_projection
from .cost_detail import COMPONENTS, archived_cost_detail
from .cost_visibility import cost_visibility_decision
from .dashboard import (
    _covered_windows,
    _entry,
    _fraction,
    _metric,
    _ReportReads,
    _today,
    aggregate_entries,
)
from .monthly_pricing import (
    ARCHIVE_MISSING,
    LABEL_MISSING,
    LAST_SUCCESS,
    RATE_MISSING,
    project_pricing_evidence,
)
from .periods import DateRange
from .recalculation import issue_message
from .sources import RETAINED_OUTPUT, amount_text, calculate_report
from .trial_costs import COST_UNKNOWN, REASON_MISSING, START_MISSING


def _issue(code, contexts=()):
    messages = {
        "incomplete:latest_output_sync": "统计周内的产出同步未全部成功",
        "no_records": "暂无可计算数据，请先配置并同步产出表",
        "calculation:pending": "最新输入待重算，未显示旧汇总和新明细",
        LAST_SUCCESS: "本次重算失败，显示上次成功结果",
        ARCHIVE_MISSING: "上次成功明细未留存",
        RATE_MISSING: "取价待核对",
        "calculation:failed": "本次经营计算失败，请查看经营周报",
        "calculation:output_unavailable": "缺少对应期间的产出表快照，产值和利润待核对",
        "incomplete:internal_cost": "内部出勤成本不完整，请核对工时和岗位成本标准",
        "incomplete:external_cost": "外部理论成本不完整，请核对人员类别和费率",
        "incomplete:external_trial_cost": "外部试标理论成本不完整",
        REASON_MISSING: "失败原因未提交，成本暂留项目",
        START_MISSING: "项目及试标开始日期缺失，无法确定公司承担范围",
        COST_UNKNOWN: "试标期间成本未核实，公司承担金额待核算",
    }
    message = messages.get(code) or issue_message(code)
    if contexts:
        message += "（" + "；".join(dict.fromkeys(contexts)) + "）"
    return {"code": code, "message": message}


def _issue_contexts(report, entry):
    """Explain historical warnings without calling them the project's latest job."""
    detail = report.result.get("calculation_detail", {})
    week = f"统计周 {report.week_start} 至 {report.week_start + timedelta(days=6)}"
    result = {}
    if "incomplete:latest_output_sync" in entry["issues"]:
        status = {
            "PARTIAL": "部分成功",
            "FAILED": "失败",
            "RUNNING": "处理中",
            "QUEUED": "排队中",
            "PENDING_APPROVAL": "待审批",
            "REJECTED": "已拒绝",
            "CANCELED": "已取消",
        }.get(detail.get("latest_sync_status"), "未全部成功")
        job = detail.get("latest_sync_id")
        result["incomplete:latest_output_sync"] = f"{week}，对应任务 #{job}：{status}"
    if "incomplete:output_date_coverage" in entry["issues"]:
        coverage = next(
            (i for i in detail.get("issues", []) if i["code"] == "incomplete:output_date_coverage"),
            {},
        )
        dates = "、".join(coverage.get("dates", []))
        result["incomplete:output_date_coverage"] = (
            f"{week}，读取异常日期：{dates}" if dates else week
        )
        if coverage.get("job_id"):
            result["incomplete:output_date_coverage"] += f"，关联任务 #{coverage['job_id']}"
    if RETAINED_OUTPUT in entry["issues"]:
        retained = next(
            (i for i in detail.get("issues", []) if i["code"] == RETAINED_OUTPUT),
            {},
        )
        dates = "、".join(str(day) for day in retained.get("dates", []))
        result[RETAINED_OUTPUT] = f"{week}，沿用日期：{dates}" if dates else week
        if retained.get("job_id"):
            result[RETAINED_OUTPUT] += f"，未读到数据的任务 #{retained['job_id']}"
    if "missing:company_calendar" in entry["issues"]:
        result["missing:company_calendar"] = f"{week}，请在组织管理 → 公司工作日历补齐"
    return result


def _range(project, date_from, date_to):
    today = _today()
    if (date_from is None) != (date_to is None):
        raise HttpError(422, "请选择完整的起止日期")
    if date_from is not None:
        if date_from < date.min + timedelta(days=6):
            raise HttpError(422, "统计周期超出可用日期范围")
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
    # Failed/partial attempts also establish a period requiring verification;
    # using only valid facts/successes would silently discard earlier bad rows.
    jobs = ProjectOutputSyncJob.objects.filter(
        project=project,
        logical_source_id=source,
        source_version=config.version if config else 0,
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


def _output_readiness(actor, project):
    config = ProjectOutputConfiguration.objects.filter(project=project).first()
    authorization = output_authorization(actor)
    latest_job = None
    if config:
        latest_job = (
            ProjectOutputSyncJob.objects.filter(
                project=project,
                logical_source_id=config.logical_source_id,
                source_version=config.version,
            )
            .order_by("-requested_at", "-pk")
            .first()
        )
    historical_only = bool(
        config
        and config.validated_at is None
        and isinstance(config.locator, dict)
        and config.locator.get("historical_import")
    )
    return {
        "source_status": config.source_status if config else "UNCONFIGURED",
        "sync_status": latest_job.status if latest_job else "NOT_SYNCED",
        "latest_job_id": latest_job.pk if latest_job else None,
        "latest_sync_at": (
            latest_job.finished_at or latest_job.requested_at if latest_job else None
        ),
        "can_manage": output_allowed(actor, project, write=True, authorization=authorization),
        "can_sync": output_sync_allowed(actor, project, authorization=authorization)
        and not historical_only,
    }


def _enrich(report, *, source_reads=None):
    if not report.pk:
        return report
    current = (
        report.calculation_status == "SUCCEEDED"
        and report.calculation_version == report.desired_version
    )
    if not current:
        return report
    # Details always show this project's output-table value, even after a
    # weekly report supplies a checked quantity (2.15.0 §1.2, §4).
    fresh = calculate_report(
        report, include_cost_detail=True, source_reads=source_reads, value_basis="output"
    )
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
    if not ready:
        if not report.pk:
            # Source-only previews have no persisted calculation task/status.
            # Keep the actual source failure instead of inventing a zero amount.
            issues = list(
                dict.fromkeys(
                    (*report.result.get("issues", ()), *getattr(report, "scope_issues", ()))
                )
            )
            return None, False, issues or ["calculation:pending"]
        state = "failed" if report.calculation_status == "FAILED" else "pending"
        return None, False, ["calculation:" + state]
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


def _cost_windows(reports, period):
    for report in reports:
        if not getattr(report, "preview_last_success", False):
            yield report, period, True
            continue
        week = DateRange(
            max(period.start, report.week_start),
            min(period.end, report.week_start + timedelta(days=6)),
        )
        for window, covered in _covered_windows(report, [week]):
            yield report, window, covered


def project_cost_profit(actor, project_id, *, date_from=None, date_to=None, offset=0, limit=50):
    project_for_actor(actor, project_id, include_members=True)
    auth = authorization(actor)
    project = require_project(
        actor, project_id, auth=auth, member_actions=("weekly_read", "value", "cost", "profit")
    )
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页范围不合法")
    period = _range(project, date_from, date_to)
    lifetime = _range(project, None, None) if date_from is not None else period
    allowed = cost_visibility_decision(actor, project, auth=auth).details.allowed
    report_reads = (
        _ReportReads(
            [project],
            [period],
            calculate_options={
                "include_cost_detail": True,
                "coverage_start": lifetime.start if lifetime else None,
                "value_basis": "output",
            },
            enrich_saved=True,
        )
        if period
        else None
    )
    reports = report_reads.reports if report_reads else []
    daily = {}
    if period:
        for offset_days in range((period.end - period.start).days + 1):
            day = period.start + timedelta(days=offset_days)
            daily[day] = {"day": day, "value": None, "cost": None, "profit": None}
    entries, rows, pieces = [], [], {key: [] for key in (*COMPONENTS, "company_borne_cost")}
    missing = 0
    contexts = {}
    pricing_days = []
    for report, selection, covered in _cost_windows(reports, period):
        report = _enrich(report, source_reads=report_reads.source_reads)
        failed = report.pk and report.calculation_status == "FAILED"
        previous = False
        if failed:
            # A published weekly amount alone cannot establish the output-table basis.
            saved = report.result.get("details", {}).get("output_snapshot")
            cutoff = (report.result.get("source_snapshot") or {}).get("cutoff")
            last_day = min(period.end, report.week_start + timedelta(days=6))
            if saved and cutoff and cutoff >= last_day.isoformat():
                report = copy(report)
                report.result = {
                    **report.result,
                    **saved,
                    "details": {**report.result["details"], **saved["details"]},
                }
                previous = True
        retain = previous or (not report.pk and covered)
        entry = _entry(report, selection, retain_failed=retain)
        entries.append(entry)
        if not covered:
            if "stale:business_date" not in entry["issues"]:
                entry["issues"].append("stale:business_date")
            for values in pieces.values():
                values.append((None, False, entry["issues"]))
            continue
        ready = entry["snapshot_usable"]
        if failed and not ready:
            entry["issues"].append("calculation:output_unavailable")
        if previous and ready:
            entry["issues"].append(LAST_SUCCESS)
            if "cost_detail" not in report.result:
                restored, complete_archive = archived_cost_detail(report)
                report.result = {**report.result, "cost_detail": restored}
                if not complete_archive:
                    entry["issues"].append(ARCHIVE_MISSING)
        entry["issues"] = [
            code for code in entry["issues"] if code not in {LABEL_MISSING, RATE_MISSING}
        ]
        if ready:
            selected_days = [
                row
                for row in report.result.get("daily", [])
                if selection.start.isoformat() <= row["day"] <= selection.end.isoformat()
            ]
            window = getattr(report, "trial_cost_window", None)
            overlap = window.intersection(report, selection) if window else None
            for row in selected_days:
                evidence = row.get("monthly_pricing")
                if evidence is None:
                    continue
                if (
                    overlap
                    and overlap[0].isoformat() <= row["day"] <= overlap[1].isoformat()
                    and evidence["known_internal_cost"] is not None
                ):
                    known = (
                        0
                        if window.failure_revision is not None
                        else (
                            Fraction(evidence["known_cost"])
                            - Fraction(evidence["known_internal_cost"])
                        )
                    )
                    evidence = {**evidence, "known_cost": str(known), "known_internal_cost": "0"}
                pricing_days.append(evidence)
            if (
                not any("monthly_pricing" in row for row in selected_days)
                and entry["cost_complete"]
                and (entry["cost"] or report.result.get("source_snapshot", {}).get("facts"))
            ):
                internal, complete, _ = _component(report, selection, "internal_cost", True)
                if complete and overlap and window.failure_revision is not None:
                    moved, complete, _ = _component(
                        report, DateRange(*overlap), "internal_cost", True
                    )
                    if complete:
                        internal -= moved
                elif complete and entry["company_borne_cost"] is not None:
                    internal -= entry["company_borne_cost"]
                known_internal = complete and (
                    internal
                    or any(
                        line["source_kind"] == "internal"
                        and line["amount"] is not None
                        and selection.start.isoformat()
                        <= str(line["work_date"])
                        <= selection.end.isoformat()
                        for line in report.result.get("cost_detail", {}).get("rows", [])
                    )
                )
                pricing_days.append(
                    {
                        "known_cost": str(entry["cost"]),
                        "known_internal_cost": str(internal) if known_internal else None,
                        "pending_people": [],
                        "rate_missing": False,
                    }
                )
        for code, context in _issue_contexts(report, entry).items():
            contexts.setdefault(code, []).append(context)
        if ready:
            for offset_days in range(7):
                day = report.week_start + timedelta(days=offset_days)
                if selection.start <= day <= selection.end:
                    detail = _entry(report, DateRange(day, day), retain_failed=retain)
                    for key in ("value", "cost", "profit"):
                        if detail[key + "_complete"]:
                            daily[day][key] = amount_text(detail[key])
        if "missing:project_week_source" in entry["issues"]:
            missing += 1
        borne = entry["company_borne_cost"]
        pieces["company_borne_cost"].append(
            (borne, borne is not None, [] if borne is not None else [COST_UNKNOWN])
        )
        for key in COMPONENTS:
            value, complete, issues = _component(report, selection, key, ready)
            if ready and overlap and window.failure_revision is not None and complete:
                moved, complete, issues = _component(report, DateRange(*overlap), key, ready)
                value = value - moved if complete else None
            elif key == "internal_cost":
                if borne is None:
                    value, complete, issues = None, False, [*issues, COST_UNKNOWN]
                elif complete:
                    value -= borne
            pieces[key].append((value, complete, issues))
        if ready and allowed:
            for row in report.result.get("cost_detail", {}).get("rows", []):
                # Archived last-success rows keep work_date as an ISO string.
                work_date = str(row["work_date"])
                if not selection.start.isoformat() <= work_date <= selection.end.isoformat():
                    continue
                if (
                    overlap
                    and overlap[0].isoformat() <= work_date <= overlap[1].isoformat()
                    and (row["source_kind"] == "internal" or window.failure_revision is not None)
                ):
                    row = {
                        **row,
                        "issues": [*row["issues"], "试标成本由公司承担，不计入项目成本"],
                    }
                rows.append(row)
    rows.sort(key=lambda row: (str(row["work_date"]), row["id"]), reverse=True)
    components = {}
    confirmed = bool(reports) and all(report.pk for report in reports)
    for key, values in pieces.items():
        complete = bool(values) and all(row[1] for row in values)
        value = sum((row[0] for row in values), Fraction(0)) if complete else None
        known = [row[0] for row in values if row[1]]
        issues = [issue for row in values for issue in row[2]] or ([] if values else ["no_records"])
        components[key] = _metric(
            value,
            complete,
            issues,
            confirmed,
            subtotal=sum(known, Fraction(0)) if known else None,
        )
    issues = list(
        dict.fromkeys(
            [issue for row in entries for issue in row["issues"]]
            + [issue for item in components.values() for issue in item["issues"]]
        )
    )
    totals = (
        aggregate_entries(entries)
        if period
        else {
            key: _metric(None, False, ["no_records"], False)
            for key in ("value", "cost", "profit", "margin")
        }
    )
    pending_count, rate_missing, known_cost, known_internal = project_pricing_evidence(pricing_days)
    issues = [code for code in issues if code not in {LABEL_MISSING, RATE_MISSING}]
    if pending_count:
        issues.append(LABEL_MISSING)
    if rate_missing:
        issues.append(RATE_MISSING)
    if pending_count or rate_missing:
        totals["cost"].update(value=known_cost, complete=False)
        components["internal_cost"].update(value=known_internal, complete=False)
    # Keep the final amount check after calculation. The earlier payroll guard
    # avoids collecting unauthorized personnel rows; this fresh decision also
    # removes them if that qualification was revoked while calculation ran.
    visibility = cost_visibility_decision(actor, project)
    if not visibility.details.allowed:
        rows = []
    data = {
        "project_id": project.pk,
        "value_basis": "output",
        "daily": list(daily.values()),
        "scope": "all" if date_from is None else "custom",
        "date_from": period.start if period else None,
        "date_to": period.end if period else None,
        "output_readiness": _output_readiness(actor, project),
        "totals": totals,
        "pending_cost_label_count": pending_count,
        "components": components,
        "can_view_details": allowed and visibility.details.allowed,
        "rows": rows[offset : offset + limit],
        "row_count": len(rows),
        "offset": offset,
        "limit": limit,
        "missing_week_count": missing,
        "issues": [
            {"code": code, "message": f"{pending_count} 人待补标签，成本未算全"}
            if code == LABEL_MISSING
            else _issue(code, contexts.get(code, ()))
            for code in issues
        ],
        "computed_at": timezone.now(),
        "approved_settlement": approved_settlement_projection(
            actor, project, date_from=date_from, date_to=date_to
        ),
    }

    if (
        period
        and data["approved_settlement"]["permitted"]
        and all(visibility.amount_permissions.values())
    ):
        readiness = data["output_readiness"]
        source_missing = bool(
            missing
            or readiness["source_status"] != "CONFIGURED"
            or readiness["sync_status"] not in {"SUCCEEDED", "PARTIAL"}
            or any(
                code in issues
                for code in (
                    "incomplete:output_date_coverage",
                    "missing:configured_output_source",
                    "missing:attendance_hours",
                )
            )
        )
        data["actual"] = actual_period(
            actor,
            [project],
            period,
            auth=auth,
            missing_sources={project.pk} if source_missing else set(),
        )
    return project_cost_projection(data, visibility.amount_permissions)
