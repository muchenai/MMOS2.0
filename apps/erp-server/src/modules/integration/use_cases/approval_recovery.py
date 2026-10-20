"""审批队列失败及 Worker 租约恢复；永久冲突不自动重放，投递不持数据库事务。"""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ..models import IntegrationInboxEvent, IntegrationSyncFailure
from .approval_inbox import PROVIDER


def enqueue_approval_event(event_id):
    from ..tasks import process_approval_event_task

    if not settings.FEISHU_APPROVAL_PROCESSING_ENABLED:
        return
    with transaction.atomic():
        event = IntegrationInboxEvent.objects.select_for_update().get(
            pk=event_id, provider=PROVIDER
        )
        if event.transport == "API_CONFIRMED":
            return
        if event.enqueue_attempts >= 4 or event.status not in {"RECEIVED", "FAILED", "PROCESSING"}:
            return
        if event.worker_token and event.lease_until and event.lease_until > timezone.now():
            return
        event.enqueue_attempts += 1
        event.save(update_fields=["enqueue_attempts", "updated_at"])
    try:
        process_approval_event_task.delay(event_id)
    except Exception:
        # Broker 的异常可能含连接信息；只保存固定错误码，HTTP 接收仍已成功落库。
        with transaction.atomic():
            current = IntegrationInboxEvent.objects.select_for_update().get(pk=event_id)
            if current.status in {"RECEIVED", "FAILED"}:
                current.error_code, current.last_error_at = (
                    "approval_queue_unavailable",
                    timezone.now(),
                )
                current.save(update_fields=["error_code", "last_error_at", "updated_at"])
                IntegrationSyncFailure.objects.create(
                    event=current,
                    attempt_no=current.enqueue_attempts,
                    error_code="approval_queue_unavailable",
                    retryable=current.enqueue_attempts < 4,
                    occurred_at=timezone.now(),
                    status="FAILED",
                )


def recover_approval_events(*, limit=100):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid approval recovery bounds")
    if not settings.FEISHU_APPROVAL_PROCESSING_ENABLED:
        return 0
    now = timezone.now()
    query = (
        IntegrationInboxEvent.objects.filter(provider=PROVIDER, config__approval_enabled=True)
        .exclude(status="OBSERVED")
        .exclude(transport="API_CONFIRMED")
    )
    exhausted = query.filter(status="PROCESSING", lease_until__lte=now, round_attempt_count__gte=4)
    exhausted.update(
        status="FAILED",
        worker_token=None,
        lease_until=None,
        next_attempt_at=None,
        error_code="approval_retry_exhausted",
        last_error_at=now,
        updated_at=now,
    )
    ids = list(
        query.filter(enqueue_attempts__lt=4, round_attempt_count__lt=4)
        .filter(
            Q(status="RECEIVED", updated_at__lte=now - timedelta(seconds=300))
            | Q(status="FAILED", next_attempt_at__lte=now)
            | Q(status="PROCESSING", lease_until__lte=now)
        )
        .order_by("updated_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    for pk in ids:
        enqueue_approval_event(pk)
    return len(ids)
