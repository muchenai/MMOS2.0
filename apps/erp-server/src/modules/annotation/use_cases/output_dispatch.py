"""Bounded dispatch, lease recovery and separately keyed scheduled reads."""

from datetime import timedelta
from uuid import NAMESPACE_URL, uuid5

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ..models import Project, ProjectOutputConfiguration, ProjectOutputSyncJob
from .output_requests import ACTIVE, SHANGHAI
from .output_sources import _state
from .output_sync import MAX_ATTEMPTS


def terminal_failure(job):
    job.status = "FAILED"
    job.error_code = job.error_code or "retry_exhausted"
    job.finished_at = timezone.now()
    job.lease_token = ""
    job.lease_expires_at = None
    job.version += 1
    job.save()
    transaction.on_commit(lambda: enqueue_output_notification(job.pk))


def enqueue_output_sync(job_id, *, recovery_version=None):
    from ..tasks import execute_output_sync_task

    with transaction.atomic():
        initial = ProjectOutputSyncJob.objects.get(pk=job_id)
        Project.objects.select_for_update().get(pk=initial.project_id)
        job = ProjectOutputSyncJob.objects.select_for_update().get(pk=job_id)
        if job.status != "QUEUED" or job.dispatch_status != "PENDING":
            return False
        reservation = job.version if job.dispatched_at is not None else None
        if reservation != recovery_version:
            return False
        if job.dispatch_attempt >= MAX_ATTEMPTS or job.attempt >= MAX_ATTEMPTS:
            terminal_failure(job)
            return False
        job.dispatch_attempt += 1
        job.dispatch_status = "DISPATCHING"
        job.dispatched_at = timezone.now()
        job.save(update_fields=["dispatch_attempt", "dispatch_status", "dispatched_at"])
        version = job.version
    try:
        execute_output_sync_task.delay(job_id)
        state = "SENT"
    except Exception:
        # Broker exception text may contain credentials; never persist or log it.
        state = "FAILED"
    ProjectOutputSyncJob.objects.filter(pk=job_id, status="QUEUED", version=version).update(
        dispatch_status=state
    )
    return state == "SENT"


def recover_output_sync_jobs(*, stale_seconds=300, limit=100):
    if (
        type(stale_seconds) is not int
        or stale_seconds < 0
        or type(limit) is not int
        or not 1 <= limit <= 100
    ):
        raise ValueError("Invalid output recovery bounds")
    now = timezone.now()
    ids = list(
        ProjectOutputSyncJob.objects.filter(
            Q(status="RUNNING", lease_expires_at__lte=now) | Q(status="QUEUED")
        )
        .filter(
            Q(status="RUNNING")
            | Q(dispatched_at__isnull=True)
            | Q(dispatched_at__lte=now - timedelta(seconds=stale_seconds))
        )
        .order_by("requested_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    recovered = 0
    for pk in ids:
        with transaction.atomic():
            initial = ProjectOutputSyncJob.objects.get(pk=pk)
            Project.objects.select_for_update().get(pk=initial.project_id)
            job = ProjectOutputSyncJob.objects.select_for_update().get(pk=pk)
            if job.status == "RUNNING" and (not job.lease_expires_at or job.lease_expires_at > now):
                continue
            if job.status not in ("RUNNING", "QUEUED"):
                continue
            if (
                job.status == "QUEUED"
                and job.dispatched_at
                and job.dispatched_at > now - timedelta(seconds=stale_seconds)
            ):
                continue
            if job.attempt >= MAX_ATTEMPTS or job.dispatch_attempt >= MAX_ATTEMPTS:
                terminal_failure(job)
                continue
            job.status = "QUEUED"
            job.lease_token = ""
            job.lease_expires_at = None
            job.version += 1
            # Reserve before commit. Another recovery scan must not take the same
            # dispatch slot while the first callback is waiting to run.
            job.dispatch_status = "PENDING"
            job.dispatched_at = now
            job.save(
                update_fields=[
                    "status",
                    "lease_token",
                    "lease_expires_at",
                    "version",
                    "dispatch_status",
                    "dispatched_at",
                ]
            )
            transaction.on_commit(
                lambda job_id=pk, version=job.version: enqueue_output_sync(
                    job_id, recovery_version=version
                )
            )
        recovered += 1
    return recovered


def run_output_sync_job(job_id):
    from ..services import execute_output_sync

    result = execute_output_sync(job_id)
    with transaction.atomic():
        initial = ProjectOutputSyncJob.objects.get(pk=job_id)
        Project.objects.select_for_update().get(pk=initial.project_id)
        job = ProjectOutputSyncJob.objects.select_for_update().get(pk=job_id)
        # Core failure publication already retained retry reservation atomically.
        # Recovery owns delayed retry; this wrapper only arranges terminal notices.
        if job.status in {"FAILED", "PARTIAL"}:
            transaction.on_commit(lambda: enqueue_output_notification(job.pk))
    return result


def schedule_output_sync(*, slot, at=None):
    if slot not in {"DAILY", "FRIDAY"}:
        raise ValueError("Unknown output scheduling slot")
    at = at or timezone.now()
    day = at.astimezone(SHANGHAI).date()
    ids = list(
        ProjectOutputConfiguration.objects.filter(
            source_status="CONFIGURED", validated_at__isnull=False
        ).values_list("project_id", flat=True)
    )
    count = 0
    for project_id in ids:
        with transaction.atomic():
            project = Project.objects.select_for_update().get(pk=project_id)
            if project.status == "CLOSED" and hasattr(project, "manual_closure"):
                continue
            config = ProjectOutputConfiguration.objects.filter(
                project=project, source_status="CONFIGURED", validated_at__isnull=False
            ).first()
            if (
                not config
                or ProjectOutputSyncJob.objects.filter(project=project, status__in=ACTIVE).exists()
            ):
                continue
            window_start = day - timedelta(days=14)
            if config.sync_effective_from:
                if config.sync_effective_from > day:
                    continue
                window_start = max(window_start, config.sync_effective_from)
            key = uuid5(NAMESPACE_URL, f"mmos:output:{project_id}:{config.version}:{slot}:{day}")
            if ProjectOutputSyncJob.objects.filter(idempotency_key=key).exists():
                continue
            job = ProjectOutputSyncJob.objects.create(
                project=project,
                actor=None,
                trigger="SCHEDULED",
                authority_mode="SYSTEM",
                source_version=config.version,
                logical_source_id=config.logical_source_id,
                frozen_source=_state(config),
                idempotency_key=key,
                date_from=window_start,
                date_to=day,
                request_intent={
                    "slot": slot,
                    "day": day.isoformat(),
                    "source_version": config.version,
                },
            )
            transaction.on_commit(lambda pk=job.pk: enqueue_output_sync(pk))
            count += 1
    return count


def enqueue_output_notification(job_id, *, stale_before=None):
    from ..tasks import notify_output_sync_task

    with transaction.atomic():
        job = ProjectOutputSyncJob.objects.select_for_update().get(pk=job_id)
        if job.notification_status in {"SENT", "EXHAUSTED"}:
            return False
        if job.notification_status == "QUEUED" and (
            stale_before is None
            or (job.notification_dispatched_at and job.notification_dispatched_at > stale_before)
        ):
            return False
        if job.notification_attempt >= MAX_ATTEMPTS:
            job.notification_status = "EXHAUSTED"
            job.save(update_fields=["notification_status"])
            return False
        job.notification_attempt += 1
        job.notification_status = "QUEUED"
        sent_at = job.notification_dispatched_at = timezone.now()
        job.save(
            update_fields=[
                "notification_attempt",
                "notification_status",
                "notification_dispatched_at",
            ]
        )
    try:
        notify_output_sync_task.delay(job_id)
    except Exception:
        ProjectOutputSyncJob.objects.filter(
            pk=job_id,
            notification_status="QUEUED",
            notification_dispatched_at=sent_at,
            notification_attempt=job.notification_attempt,
        ).update(notification_status="FAILED")
        return False
    return True
