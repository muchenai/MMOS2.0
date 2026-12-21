"""Transactional delivery records. Remote sends claim a channel before leaving the DB."""

from datetime import timedelta
from hashlib import sha256

from django.conf import settings
from django.db import transaction
from django.db.models import BooleanField, Case, Count, OuterRef, Subquery, Value, When
from django.utils import timezone

from ..models import OperationDelivery


def queue_notices(event, recipients, *, sensitive, batch_id=None):
    from ..tasks import deliver_operation_card

    for recipient in recipients:
        key = (
            str(event.event_id)
            if sensitive
            else sha256(
                f"{recipient}:{event.project_id}:{event.action}:"
                f"{batch_id or event.request_id}".encode()
            ).hexdigest()
        )
        OperationDelivery.objects.get_or_create(
            operation=event,
            recipient_id=recipient,
            channel="IN_APP",
            defaults={"batch_key": key, "status": "SENT", "sent_at": timezone.now()},
        )
        if sensitive:
            delivery, created = OperationDelivery.objects.get_or_create(
                operation=event,
                recipient_id=recipient,
                channel="FEISHU",
                defaults={"batch_key": key},
            )
            if created:
                transaction.on_commit(
                    lambda pk=delivery.pk: deliver_operation_card.delay(pk), robust=True
                )


def _inbox(actor):
    from modules.iam.services import active_person_id

    person_id = active_person_id(actor)
    return OperationDelivery.objects.filter(recipient_id=person_id, channel="IN_APP", status="SENT")


def operation_notifications(actor):
    rows = _inbox(actor)
    batch = rows.filter(batch_key=OuterRef("batch_key"))
    return (
        rows.filter(pk=Subquery(batch.order_by("-pk").values("pk")[:1]))
        .select_related("operation")
        .annotate(
            batch_count=Subquery(
                batch.values("batch_key").annotate(total=Count("pk")).values("total")
            ),
            is_read=Case(
                When(read_at__isnull=False, then=Value(True)),
                default=Value(False),
                output_field=BooleanField(),
            ),
        )
    )


def read_operation_notifications(actor, batch_key=None):
    rows = _inbox(actor).filter(read_at__isnull=True)
    if batch_key:
        rows = rows.filter(batch_key=batch_key)
    rows.update(read_at=timezone.now())


def deliver_card(pk):
    from modules.integration import services as integration

    with transaction.atomic():
        row = (
            OperationDelivery.objects.select_for_update()
            .select_related("operation")
            .get(pk=pk, channel="FEISHU")
        )
        if row.status not in {"PENDING", "FAILED"} or row.attempts >= 4:
            return row.status
        row.status, row.claimed_at = "SENDING", timezone.now()
        row.attempts += 1
        row.save(update_fields=["status", "claimed_at", "attempts"])
    # Do not include project names, user-provided commentary, prices or credentials.
    card = {
        "header": {"template": "orange", "title": {"tag": "plain_text", "content": "项目操作提醒"}},
        "elements": [
            {"tag": "div", "text": {"tag": "plain_text", "content": row.operation.summary_text}}
        ],
    }
    base = settings.MMOS_PUBLIC_BASE_URL.rstrip("/")
    if base.startswith("https://"):
        card["elements"].append(
            {
                "tag": "action",
                "actions": [
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": "查看记录"},
                        "url": f"{base}/todos?operation_batch={row.batch_key}",
                        "type": "primary",
                    }
                ],
            }
        )
    try:
        receipt = integration.send_project_operation_card(
            row.recipient_id,
            card,
            message_key=f"operation:{row.recipient_id}:{row.operation.event_id}",
        )
    except integration.PersonnelDeliveryUnconfirmed:
        row.status, row.error_code = "UNCONFIRMED", "DELIVERY_UNCONFIRMED"
    except Exception as exc:
        row.status, row.error_code = "FAILED", type(exc).__name__[:128]
    else:
        row.status, row.receipt, row.sent_at, row.error_code = "SENT", receipt, timezone.now(), ""
    row.save(update_fields=["status", "error_code", "sent_at", "receipt"])
    return row.status


def recover_deliveries():
    from ..tasks import deliver_operation_card

    threshold = timezone.now() - timedelta(minutes=10)
    cards = OperationDelivery.objects.filter(channel="FEISHU")
    cards.filter(status="SENDING", claimed_at__lt=threshold).update(
        status="UNCONFIRMED", error_code="MISSING_RECEIPT"
    )
    retry = cards.filter(status__in=["PENDING", "FAILED"], attempts__lt=4, created_at__lt=threshold)
    for pk in retry.order_by("pk").values_list("pk", flat=True)[:100]:
        deliver_operation_card.delay(pk)
