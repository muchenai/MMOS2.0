"""Bounded, durable creation-date preview; explicit confirmation is the only import trigger."""

import logging
from datetime import timedelta
from uuid import uuid4

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from ..feishu.project_incentive_client import FeishuProjectIncentiveClient, ProjectIncentiveError
from ..models import ProjectIncentiveBackfill, ProjectIncentiveSource
from .project_incentive_configuration import require_actor, source_rows, valid_source
from .project_incentive_jobs import LEASE, _enqueue, _queue

logger = logging.getLogger(__name__)


def _send(preview_id):
    from ..tasks import preview_project_incentive_backfill_task

    try:
        with preview_project_incentive_backfill_task.app.connection_for_write(
            connect_timeout=0.5
        ) as broker:
            broker.transport_options = {
                **broker.transport_options,
                "socket_connect_timeout": 0.5,
                "socket_timeout": 0.5,
                "retry_on_timeout": False,
            }
            preview_project_incentive_backfill_task.apply_async(
                args=[preview_id], connection=broker, retry=False
            )
    except Exception:
        logger.warning("project_incentive_preview_queue_unavailable preview=%s", preview_id)


def out(row):
    return {
        key: getattr(row, key)
        for key in (
            "id",
            "source_id",
            "generation",
            "start_at",
            "end_at",
            "state",
            "error_code",
            "expires_at",
            "confirmed_at",
        )
    } | {
        "instance_count": len(row.instance_codes),
        "warning": "范围按审批创建时间筛选；确认后仍须重新核验最终状态与附件。",
    }


def create_preview(actor, source_id, start_at, end_at):
    from modules.audit.services import record_business_operation

    actor = require_actor(actor)
    now = timezone.now()
    if timezone.is_naive(start_at) or timezone.is_naive(end_at) or not start_at < end_at <= now:
        raise HttpError(422, "project_incentive_backfill_range_invalid")
    if end_at - start_at > timedelta(days=31):
        raise HttpError(422, "project_incentive_backfill_operational_range_limit")
    with transaction.atomic():
        source = source_rows(actor).select_for_update().filter(pk=source_id).first()
        if source is None:
            raise HttpError(404, "project_incentive_source_not_found")
        row = ProjectIncentiveBackfill.objects.create(
            source=source,
            generation=source.generation,
            requested_by=actor,
            start_at=start_at,
            end_at=end_at,
            cursor=start_at,
            expires_at=now + timedelta(hours=24),
        )
        record_business_operation(
            actor=actor,
            action="project_incentive_backfill_previewed",
            object_type="project_incentive_backfill",
            object_id=row.pk,
            after={
                "source_id": source.pk,
                "generation": source.generation,
                "start_at": start_at,
                "end_at": end_at,
                "instance_count": 0,
            },
        )
        transaction.on_commit(lambda: _send(row.pk))
    return out(row)


def detail(actor, preview_id):
    actor = require_actor(actor)
    row = ProjectIncentiveBackfill.objects.filter(
        pk=preview_id, source__in=source_rows(actor)
    ).first()
    if row is None:
        raise HttpError(404, "project_incentive_backfill_not_found")
    return out(row)


def confirm(actor, preview_id, request_id):
    from modules.audit.services import record_business_operation

    actor = require_actor(actor)
    source_id = (
        ProjectIncentiveBackfill.objects.filter(pk=preview_id, source__in=source_rows(actor))
        .values_list("source_id", flat=True)
        .first()
    )
    if source_id is None:
        raise HttpError(404, "project_incentive_backfill_not_found")
    with transaction.atomic():
        source = ProjectIncentiveSource.objects.select_for_update().get(pk=source_id)
        row = ProjectIncentiveBackfill.objects.select_for_update().get(pk=preview_id)
        if row.confirm_request_id == request_id and row.state == "CONFIRMED":
            return out(row)
        if row.generation != source.generation or not valid_source(source):
            raise HttpError(409, "project_incentive_source_changed")
        now = timezone.now()
        if row.state != "READY" or row.expires_at <= now:
            raise HttpError(409, "project_incentive_backfill_not_ready")
        from ..models import ProjectIncentiveJob

        for code in row.instance_codes:
            job = _queue(source, code)
            locked_job = ProjectIncentiveJob.objects.select_for_update().get(pk=job.pk)
            if (
                locked_job.state != "PROCESSING"
                or not locked_job.lease_until
                or locked_job.lease_until <= now
            ):
                locked_job.state = "PENDING"
                locked_job.attempt_count = 0
                locked_job.error_code = ""
                locked_job.worker_token = None
                locked_job.lease_until = None
                locked_job.next_attempt_at = now
                locked_job.save()
            transaction.on_commit(lambda job_id=locked_job.pk: _enqueue(job_id))
        row.state, row.confirm_request_id, row.confirmed_at = (
            "CONFIRMED",
            request_id,
            timezone.now(),
        )
        row.save()
        record_business_operation(
            actor=actor,
            action="project_incentive_backfill_confirmed",
            object_type="project_incentive_backfill",
            object_id=row.pk,
            after={
                "source_id": source.pk,
                "generation": source.generation,
                "instance_count": len(row.instance_codes),
            },
        )
    return out(row)


def process_preview(preview_id):
    source_id = (
        ProjectIncentiveBackfill.objects.filter(pk=preview_id)
        .values_list("source_id", flat=True)
        .first()
    )
    if source_id is None:
        return
    with transaction.atomic():
        source = ProjectIncentiveSource.objects.select_for_update().get(pk=source_id)
        row = ProjectIncentiveBackfill.objects.select_for_update().get(pk=preview_id)
        row.source = source
        now = timezone.now()
        if row.state not in {"PENDING", "PROCESSING"} or (
            row.lease_until and row.lease_until > now
        ):
            return
        if row.generation != row.source.generation or row.expires_at <= now:
            row.state, row.error_code = "FAILED", "preview_stale"
            row.save()
            return
        if row.attempt_count >= 4:
            row.state, row.error_code = "FAILED", "preview_attempts_exhausted"
            row.save()
            return
        token = row.worker_token = uuid4()
        row.state, row.lease_until = "PROCESSING", now + LEASE
        row.attempt_count += 1
        row.save()
    try:
        client = FeishuProjectIncentiveClient(row.source)
        client.verify_definition()
        end = min(row.end_at, row.cursor + timedelta(hours=10))
        codes, page_token, more = client.list_instances(row.cursor, end, row.page_token)
        with transaction.atomic():
            source = ProjectIncentiveSource.objects.select_for_update().get(pk=row.source_id)
            current = ProjectIncentiveBackfill.objects.select_for_update().get(pk=row.pk)
            if source.generation != row.generation or current.worker_token != token:
                return
            current.instance_codes = sorted(set(current.instance_codes).union(codes))
            if len(current.instance_codes) > 1000:
                raise ProjectIncentiveError("backfill_operational_instance_limit")
            current.page_token = page_token if more else ""
            current.cursor = current.cursor if more else end
            current.state = "READY" if current.cursor >= row.end_at and not more else "PENDING"
            current.attempt_count = 0
            current.worker_token = current.lease_until = None
            current.save()
            if current.state == "PENDING":
                transaction.on_commit(lambda: _send(row.pk))
    except Exception as exc:
        retryable = isinstance(exc, ProjectIncentiveError) and exc.retryable
        ProjectIncentiveBackfill.objects.filter(pk=row.pk, worker_token=token).update(
            state="PENDING" if retryable and row.attempt_count < 4 else "FAILED",
            worker_token=None,
            lease_until=None,
            error_code=exc.code if isinstance(exc, ProjectIncentiveError) else "preview_failed",
        )


def recover_previews():
    due = ProjectIncentiveBackfill.objects.filter(
        Q(state="PENDING") | Q(state="PROCESSING", lease_until__lte=timezone.now())
    ).values_list("pk", flat=True)[:20]
    for preview_id in list(due):
        _send(preview_id)
