"""Read-only task facts, cached for 30 seconds after fresh IAM authorization.

Queued/running and issues describe current states. Failed counts and latest times
cover terminal completions in the last 24 hours, including historical recovered
or replaced sources. No historical source error is emitted as a current incident.
Attendance includes batch readers and submission readers as separate task units.
"""

from contextlib import suppress
from datetime import timedelta

from django.core.cache import cache
from django.db import DatabaseError, transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from ..models import AttendanceBatch, MonthlyAttendanceSubmission, ProjectOutputSyncJob

CACHE_KEY = "system-runtime:task-facts:v1"


def unknown_job(key, label):
    return dict(
        key=key,
        label=label,
        state="unknown",
        observed_at=None,
        queued=None,
        running=None,
        failed=None,
        last_success_at=None,
        last_failure_at=None,
        issues=[dict(code="task_observation_unavailable", count=1)],
    )


def _counts(manager, status, created, now):
    recent = Q(finished_at__gte=now - timedelta(hours=24), finished_at__lte=now)
    failure = Q(**{f"{status}__in": ["FAILED", "PARTIAL"]}) & recent
    success = Q(**{status: "SUCCEEDED"}) & recent
    queued = Q(**{status: "QUEUED"})
    running = Q(**{status: "RUNNING"})

    def dispatched_before(cutoff):
        return Q(dispatched_at__lte=cutoff) | Q(
            dispatched_at__isnull=True, **{f"{created}__lte": cutoff}
        )

    backlog = queued & (
        Q(attempt=0) & dispatched_before(now - timedelta(minutes=5))
        | Q(attempt__gt=0) & dispatched_before(now - timedelta(minutes=10))
    )
    stalled = queued & dispatched_before(now - timedelta(minutes=10)) | running & Q(
        lease_expires_at__lte=now
    )
    # Bound source rows before aggregation so completed lifetime history is excluded.
    current = queued | running | failure | success
    return manager.filter(current).aggregate(
        queued=Count("pk", filter=queued),
        running=Count("pk", filter=running),
        failed=Count("pk", filter=failure),
        last_success_at=Max("finished_at", filter=success),
        last_failure_at=Max("finished_at", filter=failure),
        queue_backlog=Count("pk", filter=backlog),
        stalled_jobs=Count("pk", filter=stalled),
    )


def _summary(key, label, sources, now):
    try:
        # A failed query rolls back its savepoint, preserving the caller transaction.
        with transaction.atomic():
            rows = [_counts(manager, status, created, now) for manager, status, created in sources]
    except DatabaseError:
        return unknown_job(key, label)
    result = dict(key=key, label=label, state="ready", observed_at=now)
    for field in ("queued", "running", "failed"):
        result[field] = sum(row[field] for row in rows)
    for field in ("last_success_at", "last_failure_at"):
        result[field] = max((row[field] for row in rows if row[field] is not None), default=None)
    result["issues"] = [
        dict(code=code, count=count)
        for code in ("queue_backlog", "stalled_jobs")
        if (count := sum(row[code] for row in rows))
    ]
    return result


def runtime_job_summary(actor):
    from modules.iam.services import require_system_status

    require_system_status(actor)
    try:
        cached = cache.get(CACHE_KEY)
    except Exception:
        cached = None
    if isinstance(cached, list) and len(cached) == 2:
        return cached
    now = timezone.now()
    result = [
        _summary(
            "output",
            "项目产出任务",
            [(ProjectOutputSyncJob.objects, "status", "requested_at")],
            now,
        ),
        _summary(
            "attendance",
            "项目出勤读取任务",
            [
                (AttendanceBatch.objects, "read_status", "created_at"),
                (MonthlyAttendanceSubmission.objects, "read_status", "submitted_at"),
            ],
            now,
        ),
    ]
    # Unknown observations are not cached, allowing immediate recovery on the next read.
    if all(row["state"] == "ready" for row in result):
        with suppress(Exception):
            cache.set(CACHE_KEY, result, timeout=30)
    return result
