"""事件持久化；同步任务尚不具备详情拉取闭环。"""

from django.db import transaction

from modules.integration.models import IntegrationInboxEvent


@transaction.atomic
def ingest_feishu_approval_event(payload: dict) -> IntegrationInboxEvent:
    """保存飞书事件并按 event_id 幂等返回。"""
    event_id = str(payload.get("event_id", "")).strip()
    if not event_id:
        raise ValueError("event_id is required")
    event, _ = IntegrationInboxEvent.objects.get_or_create(
        event_id=event_id,
        defaults={
            "status": "RECEIVED",
            "event_type": str(payload.get("event_type", "")),
            "details": payload,
        },
    )
    return event


def mark_approval_event_processing(event_id: int) -> None:
    event = IntegrationInboxEvent.objects.get(pk=event_id)
    event.status = "PROCESSING"
    event.save(update_fields=["status", "updated_at"])
