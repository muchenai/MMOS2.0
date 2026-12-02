"""Read-only task facts, cached for 30 seconds after fresh IAM authorization.

Queued/running and issues are current. Last read outcomes cover the last 24 hours;
confirming, reviewing or cancelling attendance is not a new sheet read.
"""

from contextlib import suppress
from datetime import timedelta

from django.core.cache import cache
from django.db import DatabaseError, transaction
from django.db.models import Count, DateTimeField, Max, Q
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast, Coalesce
from django.utils import timezone

from ..models import AttendanceMonthChange, ProjectOutputSyncJob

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


def _aggregate(query, *, queued, running, failure, success, success_at, backlog, stalled):
    return query.aggregate(
        queued=Count("pk", filter=queued),
        running=Count("pk", filter=running),
        failed=Count("pk", filter=failure),
        last_success_at=Max(success_at, filter=success),
        last_failure_at=Max("finished_at", filter=failure),
        queue_backlog=Count("pk", filter=backlog),
        stalled_jobs=Count("pk", filter=stalled),
    )


def _output_counts(now):
    recent = Q(finished_at__gte=now - timedelta(hours=24), finished_at__lte=now)
    failure = Q(status__in=["FAILED", "PARTIAL"]) & recent
    success = Q(status="SUCCEEDED") & recent
    queued, running = Q(status="QUEUED"), Q(status="RUNNING")

    def dispatched_before(cutoff):
        return Q(dispatched_at__lte=cutoff) | Q(
            dispatched_at__isnull=True, requested_at__lte=cutoff
        )

    backlog = queued & (
        Q(attempt=0) & dispatched_before(now - timedelta(minutes=5))
        | Q(attempt__gt=0) & dispatched_before(now - timedelta(minutes=10))
    )
    stalled = queued & dispatched_before(now - timedelta(minutes=10)) | running & Q(
        lease_expires_at__lte=now
    )
    return _aggregate(
        ProjectOutputSyncJob.objects.filter(queued | running | failure | success),
        queued=queued,
        running=running,
        failure=failure,
        success=success,
        success_at="finished_at",
        backlog=backlog,
        stalled=stalled,
    )


def _attendance_counts(now):
    start = now - timedelta(hours=24)
    recent = Q(finished_at__gte=start, finished_at__lte=now)
    queued, running = Q(status="QUEUED"), Q(status="RUNNING")
    failure = Q(status="FAILED") & recent
    # finished_at is advanced by re-preview, confirmation, rejection and cancellation.
    # It bounds candidates using the runtime index, but only read_at dates a successful read.
    read_complete = Q(status__in=["PREVIEW", "PENDING_REVIEW", "APPLIED", "REJECTED", "CANCELLED"])
    read_time = Cast(KeyTextTransform("read_at", "source_snapshot"), DateTimeField())
    query = (
        AttendanceMonthChange.objects.filter(kind="ONLINE")
        .filter(queued | running | failure | (read_complete & recent))
        .alias(
            read_at=read_time,
            # Transient failures release the lease and clear dispatched_at before the next delivery.
            queue_since=Coalesce("dispatched_at", "finished_at", "submitted_at"),
        )
    )
    backlog = queued & (
        Q(dispatch_status="FAILED") | Q(queue_since__lte=now - timedelta(minutes=5))
    )
    stalled = queued & Q(queue_since__lte=now - timedelta(minutes=10)) | running & (
        Q(lease_expires_at__lte=now) | Q(lease_expires_at__isnull=True) | Q(lease_token="")
    )
    return _aggregate(
        query,
        queued=queued,
        running=running,
        failure=failure,
        success=read_complete & Q(read_at__gte=start, read_at__lte=now),
        success_at=read_time,
        backlog=backlog,
        stalled=stalled,
    )


def _summary(key, label, counter, now):
    try:
        # A failed query rolls back its savepoint, preserving the caller transaction.
        with transaction.atomic():
            counts = counter(now)
    except DatabaseError:
        return unknown_job(key, label)
    issues = [
        dict(code=code, count=count)
        for code in ("queue_backlog", "stalled_jobs")
        if (count := counts.pop(code))
    ]
    return dict(key=key, label=label, state="ready", observed_at=now, **counts, issues=issues)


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
        _summary("output", "项目产出任务", _output_counts, now),
        _summary("attendance", "PM 月表出勤读取任务", _attendance_counts, now),
    ]
    # Unknown observations are not cached, allowing immediate recovery on the next read.
    if all(row["state"] == "ready" for row in result):
        with suppress(Exception):
            cache.set(CACHE_KEY, result, timeout=30)
    return result
