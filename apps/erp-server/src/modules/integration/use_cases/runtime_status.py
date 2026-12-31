"""Passive infrastructure observations. No task dispatch or external API calls."""

from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import DatabaseError, connection
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from erp_server.celery import app
from erp_server.runtime_metadata import safe_identifier


def _component(
    key, label, state, *, revision=None, config_version=None, observed_at=None, reason_code=None
):
    return dict(
        key=key,
        label=label,
        state=state,
        revision=revision,
        config_version=config_version,
        observed_at=observed_at,
        reason_code=reason_code,
    )


def _heartbeat(role, payload, now):
    key = "project_" + role
    label = "项目 Worker" if role == "worker" else "项目 Beat"
    if payload is None:
        return _component(key, label, "unknown", reason_code="heartbeat_missing")
    if not isinstance(payload, dict):
        return _component(key, label, "unknown", reason_code="heartbeat_malformed")
    try:
        timestamp = parse_datetime(payload.get("timestamp", ""))
    except (TypeError, ValueError):
        timestamp = None
    if timestamp is None or timezone.is_naive(timestamp):
        return _component(key, label, "unknown", reason_code="heartbeat_malformed")
    revision = safe_identifier(payload.get("revision"))
    config_version = safe_identifier(payload.get("config_version"))
    values = dict(revision=revision, config_version=config_version, observed_at=timestamp)
    if now - timestamp < -timedelta(seconds=5):
        return _component(key, label, "unknown", **values, reason_code="heartbeat_future")
    if now - timestamp > timedelta(seconds=120):
        return _component(key, label, "unavailable", **values, reason_code="heartbeat_expired")
    if payload.get("ready") is not True:
        return _component(key, label, "unavailable", **values, reason_code="heartbeat_not_ready")
    if role == "worker":
        route = app.amqp.router.route({}, "modules.annotation.tasks.execute_output_sync_task")
        queue = route.get("queue")
        queue_name = getattr(queue, "name", queue) or app.conf.task_default_queue
        queues = payload.get("queues")
        if not isinstance(queues, list) or queue_name not in queues:
            return _component(
                key, label, "unavailable", **values, reason_code="worker_queue_missing"
            )
    if revision is None or config_version is None:
        return _component(key, label, "unknown", **values, reason_code="runtime_metadata_missing")
    return _component(key, label, "ready", **values)


def _consistency(components):
    reasons = []
    runtime = [row for row in components if row["key"] in {"web", "project_worker", "project_beat"}]
    for row in runtime:
        if row["state"] == "unknown":
            reasons.append(row["key"] + "_unknown")
            continue
        if row["state"] != "ready":
            reasons.append(row["key"] + "_unavailable")
        if row["revision"] is None or row["config_version"] is None:
            reasons.append(row["key"] + "_metadata_missing")
        elif row["revision"].endswith("-dirty"):
            reasons.append(row["key"] + "_revision_dirty")
    trusted = [
        row
        for row in runtime
        if row["state"] == "ready"
        and row["revision"] is not None
        and not row["revision"].endswith("-dirty")
    ]
    mismatches = []
    if len({row["revision"] for row in trusted}) > 1:
        mismatches.append("revision_mismatch")
    if len({row["config_version"] for row in trusted if row["config_version"] is not None}) > 1:
        mismatches.append("config_version_mismatch")
    if mismatches:
        return "mismatch", reasons + mismatches
    return ("unknown" if reasons else "match"), reasons


def system_runtime_status(actor):
    from modules.annotation.services import runtime_job_summary
    from modules.iam.services import require_system_status

    user = require_system_status(actor)
    now = timezone.now()
    revision = safe_identifier(settings.MMOS_RELEASE_REVISION)
    config_version = safe_identifier(settings.FEISHU_PROJECT_APP_CONFIG_VERSION)
    components = [
        _component(
            "web",
            "Web 后端",
            "ready",
            revision=revision,
            config_version=config_version,
            observed_at=now,
        )
    ]
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        components.append(
            _component("database", "数据库", "unavailable", reason_code="database_unavailable")
        )
    else:
        components.append(_component("database", "数据库", "ready", observed_at=now))
    cache_available = True
    for role in ("worker", "beat"):
        try:
            payload = cache.get("project-jobs:heartbeat:" + role)
        except Exception:
            cache_available = False
            components.append(
                _component(
                    "project_" + role,
                    "项目 Worker" if role == "worker" else "项目 Beat",
                    "unknown",
                    reason_code="cache_unavailable",
                )
            )
        else:
            components.append(_heartbeat(role, payload, now))
    components.insert(
        2,
        _component(
            "cache",
            "缓存",
            "ready" if cache_available else "unavailable",
            observed_at=now if cache_available else None,
            reason_code=None if cache_available else "cache_unavailable",
        ),
    )
    components.extend(
        [
            _component(
                "hr_tasks", "HR 任务", "not_integrated", reason_code="signal_not_integrated"
            ),
            _component(
                "finance_tasks", "财务任务", "not_integrated", reason_code="signal_not_integrated"
            ),
        ]
    )
    jobs = runtime_job_summary(user)
    if getattr(settings, "MMOS_LOCAL_SIMULATION_STATUS", False) is True:
        from .runtime_simulation import simulation_components

        prefix = getattr(settings, "MMOS_LOCAL_SIMULATION_QUEUE_PREFIX", "")
        components = components[:3] + simulation_components(cache.get, now, prefix)
        config_version = components[3]["config_version"]
        components[0]["config_version"] = config_version
        jobs = [dict(job, label=job["label"] + "（备份记录，模拟任务不消费）") for job in jobs]
    consistency, reasons = _consistency(components)
    return dict(
        checked_at=now,
        backend_revision=revision,
        config_version=config_version,
        components=components,
        consistency=consistency,
        consistency_reasons=reasons,
        jobs=jobs,
    )
