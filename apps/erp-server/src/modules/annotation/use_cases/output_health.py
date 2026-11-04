"""Read-only, global runtime signals restricted to freshly authorized administrators."""

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db.models import Exists, OuterRef, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from erp_server.celery import app

from ..models import ProjectOutputSyncJob
from .output_sync import SAFE_SOURCE_ERRORS


def _worker_heartbeat(now):
    # No live Celery inspect: a solo worker cannot reply while executing a job.
    try:
        heartbeat = cache.get("project-jobs:heartbeat:worker")
    except Exception:
        return None
    if not isinstance(heartbeat, dict) or heartbeat.get("ready") is not True:
        return None
    try:
        timestamp = parse_datetime(heartbeat.get("timestamp", ""))
    except (TypeError, ValueError):
        return None
    if (
        timestamp is None
        or timezone.is_naive(timestamp)
        or not -timedelta(seconds=5) <= now - timestamp <= timedelta(seconds=120)
    ):
        return None
    try:
        route = app.amqp.router.route({}, "modules.annotation.tasks.execute_output_sync_task")
    except Exception:
        return None
    queue = route.get("queue")
    queue_name = getattr(queue, "name", queue) or app.conf.task_default_queue
    queues = heartbeat.get("queues")
    if not isinstance(queues, list) or queue_name not in queues:
        return None
    return heartbeat


def output_runtime_health(actor):
    if not getattr(settings, "OUTPUT_RUNTIME_MONITORING_ENABLED", False):
        return None
    user_model = get_user_model()
    if not isinstance(actor, user_model) or not actor.pk:
        return None
    user = user_model.objects.filter(
        pk=actor.pk, is_active=True, is_integration_principal=False
    ).first()
    if user is None or not (user.is_superuser or user.has_perm("audit.view_all_audit_events")):
        return None

    now = timezone.now()
    heartbeat = _worker_heartbeat(now)
    counts = {}
    if not (settings.FEISHU_PROJECT_APP_ID and settings.FEISHU_PROJECT_APP_SECRET) or (
        heartbeat is not None and heartbeat.get("credential_presence") is False
    ):
        counts["project_app_not_configured"] = 1
    if heartbeat is None:
        counts["worker_unavailable"] = 1
    jobs = ProjectOutputSyncJob.objects
    queued = jobs.filter(status="QUEUED").annotate(
        last_dispatch=Coalesce("dispatched_at", "started_at", "requested_at")
    )
    counts["queue_backlog"] = queued.filter(
        Q(attempt=0, last_dispatch__lte=now - timedelta(minutes=5))
        | Q(attempt__gt=0, last_dispatch__lte=now - timedelta(minutes=10))
    ).count()
    counts["stalled_jobs"] = (
        queued.filter(
            Q(attempt=0, last_dispatch__lt=now - timedelta(minutes=10))
            | Q(attempt__gt=0, last_dispatch__lt=now - timedelta(minutes=10))
        ).count()
        + jobs.filter(status="RUNNING", lease_expires_at__lte=now).count()
    )
    recovered = jobs.filter(
        project_id=OuterRef("project_id"),
        logical_source_id=OuterRef("logical_source_id"),
        status="SUCCEEDED",
        requested_at__gt=OuterRef("requested_at"),
    )
    # Count affected sources, not raw errors or attempts, to avoid duplicate notices.
    counts["repeated_source_failure"] = (
        jobs.filter(
            ~Exists(recovered),
            Q(finished_at__gte=now - timedelta(hours=24))
            | Q(status="QUEUED", dispatched_at__gte=now - timedelta(hours=24)),
            status__in=["FAILED", "QUEUED"],
            error_code__in=SAFE_SOURCE_ERRORS,
        )
        .values("project_id", "logical_source_id")
        .annotate(total_attempts=Sum("attempt"))
        .filter(total_attempts__gte=2)
        .count()
    )
    return {
        "checked_at": now,
        "issues": [{"code": code, "count": count} for code, count in counts.items() if count],
    }
