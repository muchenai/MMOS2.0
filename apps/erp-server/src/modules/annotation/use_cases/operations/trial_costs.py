"""失败试标的只读成本归属；不改产量事实、周报快照或财务流水。"""

from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction

from django.utils import timezone

from ...models import ProjectTrial
from .access import SHANGHAI
from .source_reads import ReportSourceReads
from .sources import calculate_report

REASON_MISSING = "trial:failure_reason_missing"
START_MISSING = "trial:start_missing"
COST_UNKNOWN = "incomplete:company_borne_cost"


@dataclass(frozen=True)
class TrialWindow:
    start: date | None
    end: date | None
    issue: str | None = None
    failure_revision: int | None = None

    def intersection(self, report, period=None):
        if self.start is None or self.end is None:
            return None
        lo = max(report.week_start, self.start)
        hi = min(report.week_start + timedelta(days=6), self.end)
        if period is not None:
            lo, hi = max(lo, period.start), min(hi, period.end)
        return (lo, hi) if lo <= hi else None


def _windows(project_ids):
    # 左连接保留没有修订的旧试标。不能用当前状态或补材料的时间代替失败修订。
    rows = (
        ProjectTrial.objects.filter(
            project_id__in=project_ids,
            project__project_origin="NATIVE",
            project__is_legacy=False,
        )
        .order_by("project_id", "result_revisions__revision")
        .values_list(
            "project_id",
            "project__started_on",
            "started_at",
            "result",
            "failure_reason",
            "result_revisions__result",
            "result_revisions__failure_reason",
            "result_revisions__recorded_at",
            "result_revisions__action",
            "result_revisions__failure_revision",
        )
    )
    first, windows = {}, {}
    for (
        pk,
        start,
        trial_start,
        current_result,
        current_reason,
        result,
        reason,
        at,
        action,
        revision,
    ) in rows:
        # 每个项目只有一条试标。撤回或更正取消本次窗口，后续重报重新取截止日。
        if result != "FAILURE" or action == "WITHDRAWN":
            first.pop(pk, None)
            windows.pop(pk, None)
            if result is None and current_result == "FAILURE" and not current_reason.strip():
                windows[pk] = TrialWindow(None, None, REASON_MISSING)
            continue
        if action and action != "REGISTERED":
            continue
        if not reason.strip():
            windows[pk] = TrialWindow(None, None, REASON_MISSING)
            continue
        end = first.setdefault(pk, timezone.localdate(at, SHANGHAI))
        if trial_start:
            start = timezone.localdate(trial_start, SHANGHAI)
        elif revision is not None:
            start = None  # 2.19 只认实际试标时间，旧无时间记录维持原有项目起点。
        windows[pk] = TrialWindow(start, end, None if start else START_MISSING, revision)
    return windows


def _daily_internal(result):
    rows = result.get("daily", ())
    if rows and all("internal_cost_exact" in row for row in rows):
        return {row["day"]: row["internal_cost_exact"] for row in rows}
    rows = result.get("cost_detail", {}).get("daily", ())
    if rows:
        return {
            row["day"]: row["components"]["internal_cost"].get("exact")
            if row["components"]["internal_cost"]["complete"]
            else None
            for row in rows
        }
    return None


def prepare_trial_costs(reports):
    """一次读取当前结果修订；仅为有重叠且无逐日构成的旧快照批量读取来源。"""
    project_ids = {
        r.project_id
        for r in reports
        if r.project.project_origin == "NATIVE" and not r.project.is_legacy
    }
    windows = _windows(project_ids) if project_ids else {}
    pending = []
    for report in reports:
        window = windows.get(report.project_id)
        report.trial_cost_window = window
        report.trial_daily_internal = None
        if not window or not window.intersection(report):
            continue
        if window.failure_revision is not None:
            # 新登记按同一份逐日快照转出全部有效成本。旧记录仍按原口径只转内部成本。
            report.trial_daily_cost = {
                row["day"]: row.get("cost_exact") for row in report.result.get("daily", ())
            }
            continue
        report.trial_daily_internal = _daily_internal(report.result)
        if (
            report.trial_daily_internal is None
            and report.pk
            and report.calculation_status == "SUCCEEDED"
            and report.calculation_version == report.desired_version
            and report.result.get("input_fingerprint")
        ):
            pending.append(report)
    if pending:
        reads = ReportSourceReads(pending)
        for report in pending:
            fresh = calculate_report(report, include_cost_detail=True, source_reads=reads)
            if fresh["input_fingerprint"] == report.result["input_fingerprint"]:
                report.trial_daily_internal = _daily_internal(fresh)


def adjust_trial_entry(report, period, entry):
    """只调整本次日期交集，不回写快照，不叠加重提和复盘修订。"""
    result = {**entry, "company_borne_cost": Fraction(0), "company_borne_cost_complete": True}
    window = getattr(report, "trial_cost_window", None)
    if not window:
        return result
    if window.issue:
        result["issues"] = [*entry["issues"], window.issue]
    overlap = window.intersection(report, period)
    if not overlap:
        if (
            window.issue != START_MISSING
            or period.start > window.end
            or report.week_start > window.end
        ):
            return result
        amount = None
    else:
        lo, hi = overlap
        days = (
            report.trial_daily_cost
            if window.failure_revision is not None
            else getattr(report, "trial_daily_internal", None) or {}
        )
        parts = [days.get((lo + timedelta(days=i)).isoformat()) for i in range((hi - lo).days + 1)]
        amount = (
            sum((Fraction(int(n), int(d)) for n, d in parts), Fraction(0))
            if entry["snapshot_usable"] and all(parts)
            else None
        )
    result.update(company_borne_cost=amount, company_borne_cost_complete=amount is not None)
    if amount is None:
        result["issues"] = [*result["issues"], COST_UNKNOWN]
    for key, sign in (("cost", -1), ("profit", 1)):
        if amount is None or not entry[key + "_complete"]:
            result[key], result[key + "_complete"] = None, False
        else:
            result[key] += sign * amount
    return result
