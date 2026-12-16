"""One read-only project/week eligibility projection for lists, commands and work items."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db.models import F, Prefetch, Q
from django.utils import timezone

from ...models import (
    OperatingWeeklyReport,
    ProjectOutputConfiguration,
    ProjectOutputError,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    ProjectStatusHistory,
)
from ...project_status import TERMINAL_PROJECT_STATUSES
from ..output_trial_scope import trial_output_filter

BJ = ZoneInfo("Asia/Shanghai")
ACTIVE = frozenset({"OPERATING", "STAGE_DELIVERED"})
ENDED = TERMINAL_PROJECT_STATUSES | {"FINAL_DELIVERED"}


@dataclass(frozen=True)
class WeekScope:
    required: bool
    reasons: tuple[str, ...] = ()
    issues: tuple[str, ...] = ()
    reconciliation_required: bool = False

    def projection(self):
        messages = {
            "status_time_unknown": "状态时间记录不完整，请核对；未按最后编辑时间推算。",
            "status_date_conflict": "基础资料结束日期与状态记录不一致，请核对。",
            "output_after_pause_or_end": "暂停或结束后仍有产出记录，已保留数据，请核对业务日期。",
            "source_state_unverified": (
                "当前来源尚无完整读取核验证据，请核对来源；暂不要求提交空周报。"
            ),
            "incomplete:latest_output_sync": (
                "该业务周存在尚未成功核验的来源读取，请处理同步状态或错误行。"
            ),
        }
        return {
            "inclusion_reasons": list(self.reasons),
            "scope_issues": [{"code": code, "message": messages[code]} for code in self.issues],
        }


def current_source_detail_filter():
    """A retained row from a removed or disabled binding creates no new obligation."""
    return (
        trial_output_filter()
        & Q(
            record_kind="DETAIL",
            logical_source_id=F("project__projectoutputconfiguration__logical_source_id"),
            project__projectoutputconfiguration__source_status="CONFIGURED",
        )
        & ~Q(logical_source_id="")
    )


def _source_issues(config, jobs, week, end, *, has_facts, current):
    from .sources import job_blocks_date, job_has_current_locator

    if config is None:
        return ()
    latest = {}
    for job in jobs:
        lo, hi = max(week, job.date_from), min(end, job.date_to)
        for offset in range(max(0, (hi - lo).days + 1)):
            day = lo + timedelta(days=offset)
            latest[day] = job
    if any(
        not job_has_current_locator(job, config) or job_blocks_date(job, job._scope_errors, day)
        for day, job in latest.items()
    ):
        return ("incomplete:latest_output_sync",)
    # A successful empty read adds no weekly obligation. Unattempted dates need
    # no daily coverage; deletion proof belongs to retiring previously seen rows.
    # Never-attempted historical weeks do not generate backfill reconciliation.
    if not has_facts and current and not latest:
        return ("source_state_unverified",)
    return ()


def project_week_scopes(projects, weeks, *, now=None):
    """No writes, no role-name shortcuts, no inferred historical state from updated_at."""
    projects, weeks = list(projects), list(weeks)
    if not projects or not weeks:
        return {}
    now = (now or timezone.now()).astimezone(BJ)
    today = now.date()
    first, last = min(weeks), min(max(weeks) + timedelta(days=6), today)
    ids = [p.pk for p in projects if not p.is_legacy]
    histories, facts, jobs = defaultdict(list), defaultdict(list), defaultdict(list)
    configs = {
        config.project_id: config
        for config in ProjectOutputConfiguration.objects.filter(
            project_id__in=ids, source_status="CONFIGURED"
        ).exclude(logical_source_id="")
    }
    for job in (
        ProjectOutputSyncJob.objects.filter(
            project_id__in=configs,
            logical_source_id=F("project__projectoutputconfiguration__logical_source_id"),
            source_version=F("project__projectoutputconfiguration__version"),
            date_from__lte=last,
            date_to__gte=first,
        )
        .only("project_id", "date_from", "date_to", "status", "error_count", "frozen_source")
        .prefetch_related(
            Prefetch(
                "row_errors",
                queryset=ProjectOutputError.objects.only("job_id", "raw_fields"),
                to_attr="_scope_errors",
            )
        )
        .order_by("requested_at", "pk")
    ):
        jobs[job.project_id].append(job)
    for event in ProjectStatusHistory.objects.filter(project_id__in=ids).order_by(
        "changed_at", "pk"
    ):
        histories[event.project_id].append(event)
    for pk, day, work in (
        ProjectOutputFact.objects.filter(
            current_source_detail_filter(),
            project_id__in=ids,
            work_date__range=(first, last),
        )
        .values_list("project_id", "work_date", "work_type")
        .distinct()
    ):
        facts[pk].append((day, work))
    submitted = set(
        OperatingWeeklyReport.objects.filter(
            project_id__in=ids,
            week_start__in=weeks,
        ).values_list("project_id", "week_start")
    )
    result = {}
    for project in projects:
        events = histories[project.pk]
        for week in weeks:
            key = (project.pk, week)
            if project.is_legacy or week > today:
                result[key] = WeekScope(False)
                continue
            end = min(week + timedelta(days=6), today)
            reasons, issues = [], []
            within = [(day, work) for day, work in facts[project.pk] if week <= day <= end]
            observed = [e for e in events if e.changed_at <= now]
            if observed:
                state = observed[0].from_status
                cursor = min(
                    project.created_at.astimezone(BJ).date(),
                    observed[0].changed_at.astimezone(BJ).date(),
                )
                for event in observed:
                    day = event.changed_at.astimezone(BJ).date()
                    if state in ACTIVE and cursor <= end and day >= week:
                        reasons.append("本周进行中")
                    if week <= day <= end:
                        if event.to_status == "PAUSED":
                            reasons.append("本周暂停")
                        elif event.to_status in ENDED:
                            reasons.append("本周结束")
                    state, cursor = event.to_status, day
                if state in ACTIVE and cursor <= end:
                    reasons.append("本周进行中")
                if state != project.status:
                    issues.append("status_time_unknown")
                terminal_dates = {
                    e.changed_at.astimezone(BJ).date() for e in observed if e.to_status in ENDED
                }
                if project.ended_on and terminal_dates and project.ended_on not in terminal_dates:
                    issues.append("status_date_conflict")
            elif project.status in ACTIVE:
                # A current state proves today, not arbitrary past weeks of an imported project.
                if week <= today <= end:
                    reasons.append("本周进行中")
                else:
                    issues.append("status_time_unknown")
            elif project.status in ENDED | {"PAUSED"}:
                issues.append("status_time_unknown")
            for day, _ in within:
                day_start = datetime.combine(day, time.min, tzinfo=BJ)
                before_day = [e for e in observed if e.changed_at <= day_start]
                state = (
                    before_day[-1].to_status
                    if before_day
                    else (observed[0].from_status if observed else None)
                )
                resumed_during_day = any(
                    e.to_status in ACTIVE
                    and day_start < e.changed_at
                    and e.changed_at.astimezone(BJ).date() == day
                    for e in observed
                )
                if state in ENDED | {"PAUSED"} and not resumed_during_day:
                    issues.append("output_after_pause_or_end")
            if within:
                reasons.append(
                    "本周有试标记录"
                    if any(work.strip() == "试标" for _, work in within)
                    else "本周有产出记录"
                )
            if key in submitted:
                reasons.append("已提交周报")
            required = bool(within) or key in submitted
            # Pre-start projects (e.g. TRIAL, WAITING_QUOTE, WAITING_START) have
            # validated output bindings before any scheduled operating sync runs;
            # only projects that have entered active execution need unattempted
            # current-week source verification. Explicit sync failures still surface.
            ever_active = project.status in ACTIVE or any(
                e.to_status in ACTIVE or e.from_status in ACTIVE for e in observed
            )
            # A recorded terminal transition before the week ends routine source
            # checks. Explicit attempts still surface failures, even after closure.
            ended_before_week = bool(
                observed
                and observed[-1].to_status in ENDED
                and observed[-1].changed_at.astimezone(BJ).date() < week
                and project.status == observed[-1].to_status
            )
            source_issues = _source_issues(
                configs.get(project.pk),
                jobs[project.pk],
                week,
                end,
                has_facts=bool(within),
                current=week <= today <= end and ever_active and not ended_before_week,
            )
            if not required:
                reasons, issues = [], []
            issues.extend(source_issues)
            result[key] = WeekScope(
                required,
                tuple(dict.fromkeys(reasons)),
                tuple(dict.fromkeys(issues)),
                reconciliation_required=bool(source_issues),
            )
    return result


def project_week_scope(project, week, *, now=None):
    return project_week_scopes([project], [week], now=now)[project.pk, week]
