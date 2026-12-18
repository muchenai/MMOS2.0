"""Scope rejected source edits without changing retained output facts."""

from collections import defaultdict

from .output_normalization import RowError, text, work_date, work_type_text
from .output_trial_scope import is_trial_work

TYPE_REJECTION_CODES = frozenset(
    {"person_type_unknown", "identity_type_conflict", "person_type_disabled"}
)
TYPE_REJECTION_STALE = "stale:rejected_person_type"


def in_range(day, start, end):
    return day is not None and (start is None or day >= start) and (end is None or day <= end)


def rejected_fact_days(error, matches, day, start, end, *, confirmation, trial_only):
    """Use retained dates and filters even if the edit moved out of the query window."""
    observed = (error.job.requested_at, error.job_id)
    older = [fact for fact in matches if (fact.last_job.requested_at, fact.last_job_id) < observed]
    if older:
        scoped = defaultdict(list)
        for fact in older:
            if not in_range(fact.work_date, start, end):
                continue
            if confirmation and fact.confirmation_status != confirmation:
                continue
            if trial_only and not is_trial_work(fact.work_type):
                continue
            scoped[fact.work_date].append(fact.pk)
        return scoped
    if matches and all(
        (fact.last_job.requested_at, fact.last_job_id) > observed for fact in matches
    ):
        return {}
    # With no older fact, the rejected row itself determines where to show the issue.
    if not in_range(day, start, end) or not in_range(day, error.job.date_from, error.job.date_to):
        return {}
    raw = error.raw_fields
    try:
        if confirmation and text(raw.get("确认状态")) != confirmation:
            return {}
        if trial_only and not is_trial_work(work_type_text(raw.get("工作类型"))):
            return {}
    except RowError:
        return {}
    return {day: []}


def rejected_type_issues(errors, facts, start, end, *, confirmation="", trial_only=False, jobs=()):
    """Match stable keys, then multiline business keys; unknown keys fail closed by day.

    Only older facts are excluded. Current or newer accepted rows stay usable,
    and a later valid observation clears the corresponding rejection evidence.
    No retained fact or historical classification is mutated.
    """
    by_key, by_day = defaultdict(list), defaultdict(list)
    for fact in facts:
        scope = (fact.project_id, fact.logical_source_id)
        for key in {fact.source_record_key, fact.business_key}:
            by_key[(*scope, key)].append(fact)
        by_day[(*scope, fact.work_date)].append(fact)
    seen, issues = set(), []
    for error in sorted(errors, key=lambda e: (e.job.requested_at, e.job_id, e.pk), reverse=True):
        if error.code not in TYPE_REJECTION_CODES or error.job.status not in {
            "SUCCEEDED",
            "PARTIAL",
            "FAILED",
        }:
            continue
        raw = error.raw_fields
        try:
            day = work_date(
                raw.get("日期"),
                source_kind=error.job.frozen_source.get("locator", {}).get("kind", ""),
            )
        except RowError:
            day = None
        key = error.source_record_key
        identity = (error.job.project_id, error.job.logical_source_id, key or f"day:{day}")
        if identity in seen:
            continue
        seen.add(identity)
        scope = (error.job.project_id, error.job.logical_source_id)
        matches = by_key[(*scope, key)] if key else by_day[(*scope, day)]
        observed = (error.job.requested_at, error.job_id)
        if (
            not matches
            and day is not None
            and any(
                job.project_id == error.job.project_id
                and job.logical_source_id == error.job.logical_source_id
                and job.status == "SUCCEEDED"
                and job.deletion_status == "VERIFIED"
                and in_range(day, job.date_from, job.date_to)
                and (job.requested_at, job.pk) > observed
                for job in jobs
            )
        ):
            continue
        scoped = rejected_fact_days(
            error, matches, day, start, end, confirmation=confirmation, trial_only=trial_only
        )
        for issue_day, ids in scoped.items():
            issues.append(
                {
                    "key": f"error:{error.pk}:人员类型:{issue_day}",
                    "work_date": issue_day,
                    "employee_no": str(raw.get("工号") or "")[:64],
                    "person_name": str(raw.get("姓名") or "")[:128],
                    "column": "人员类型",
                    "reason": "REJECTED_PERSON_TYPE",
                    "source_value": str(raw.get("人员类型") or raw.get("外部人员类型") or "")[:120],
                    "job_id": error.job_id,
                    "_fact_ids": ids,
                }
            )
    return issues
