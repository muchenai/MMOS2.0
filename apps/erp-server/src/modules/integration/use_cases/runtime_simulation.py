"""Opt-in observations for explicitly isolated synthetic background tasks."""

from datetime import timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from erp_server.runtime_metadata import safe_identifier

ROLES = ("project", "attendance", "hr_display", "hr_execution", "finance", "reminders")
GROUPS = (
    ("project_worker", "项目 Worker", ("project", "attendance", "reminders")),
    ("project_beat", "项目 Beat", ("beat",)),
    ("hr_tasks", "HR 任务", ("hr_display", "hr_execution")),
    ("finance_tasks", "财务任务", ("finance",)),
)


def _fresh(payload, now, seconds):
    if not isinstance(payload, dict) or payload.get("simulation") is not True:
        return None
    try:
        timestamp = parse_datetime(payload.get("timestamp", ""))
    except (TypeError, ValueError):
        return None
    if timestamp is None or timezone.is_naive(timestamp):
        return None
    return (
        timestamp
        if -timedelta(seconds=5) <= now - timestamp <= timedelta(seconds=seconds)
        else None
    )


def _observe(read, role, now, prefix):
    key = "beat" if role == "beat" else "worker:" + role
    payload = read("local-simulation:heartbeat:" + key)
    timestamp = _fresh(payload, now, 30)
    if timestamp is None or payload.get("ready") is not True:
        return None
    revision = safe_identifier(payload.get("revision"))
    if revision is None:
        return None
    if role == "beat":
        schedules = payload.get("schedules")
        if not isinstance(schedules, list) or sorted(schedules) != sorted(
            "simulation-" + r for r in ROLES
        ):
            return None
    else:
        if payload.get("role") != role or payload.get("queues") != [prefix + role]:
            return None
        result = read("local-simulation:last-completed:" + role)
        if (
            _fresh(result, now, 120) is None
            or result.get("role") != role
            or result.get("queue") != prefix + role
            or result.get("business_effects") is not False
        ):
            return None
    return timestamp, revision


def simulation_components(read, now, prefix):
    valid = (
        isinstance(prefix, str)
        and prefix.startswith("local-simulation-")
        and prefix.endswith("-")
        and safe_identifier(prefix) is not None
    )
    rows = []
    for key, label, roles in GROUPS:
        observations = []
        state, reason = "unavailable", "local_simulation_not_ready"
        try:
            if valid:
                observations = [_observe(read, role, now, prefix) for role in roles]
        except Exception:
            state, reason = "unknown", "local_simulation_observation_failed"
        complete = bool(observations) and all(item is not None for item in observations)
        revisions = {item[1] for item in observations if item is not None}
        if complete and len(revisions) == 1:
            state, reason = "ready", "local_simulation_ready"
        rows.append(
            dict(
                key=key,
                label=label + "（本地模拟）",
                state=state,
                revision=next(iter(revisions)) if len(revisions) == 1 else None,
                config_version=prefix.rstrip("-") if valid else None,
                observed_at=min(item[0] for item in observations) if complete else None,
                reason_code=reason,
            )
        )
    return rows
