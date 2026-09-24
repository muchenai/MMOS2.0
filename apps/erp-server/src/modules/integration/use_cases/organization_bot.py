"""飞书组织机器人：验签、最小化收件箱和真实身份授权。"""

import base64
import hashlib
import hmac
import json
import logging
import time
from datetime import timedelta

from Crypto.Cipher import AES
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from modules.iam.models import FeishuIdentity

from ..feishu.oauth_client import FeishuError
from ..models import IntegrationInboxEvent, OrganizationSyncBatch

logger = logging.getLogger(__name__)


def _verified_payload(headers: dict, body: bytes) -> dict:
    key = settings.FEISHU_BOT_ENCRYPT_KEY
    token = settings.FEISHU_BOT_VERIFICATION_TOKEN
    if not key or not token or not isinstance(body, bytes) or len(body) > 64_000:
        raise PermissionDenied
    normalized = {name.lower(): value for name, value in headers.items()}
    timestamp = normalized.get("x-lark-request-timestamp", "")
    nonce = normalized.get("x-lark-request-nonce", "")
    signature = normalized.get("x-lark-signature", "")
    if not timestamp.isdecimal() or abs(time.time() - int(timestamp)) > 300 or not nonce:
        raise PermissionDenied
    expected = hashlib.sha256((timestamp + nonce + key).encode() + body).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise PermissionDenied
    try:
        payload = json.loads(body)
        if not isinstance(payload, dict):
            raise ValueError
        if "encrypt" in payload:
            encrypted = base64.b64decode(payload["encrypt"], validate=True)
            if len(encrypted) < 32 or len(encrypted) % 16:
                raise ValueError
            cipher = AES.new(hashlib.sha256(key.encode()).digest(), AES.MODE_CBC, encrypted[:16])
            clear = cipher.decrypt(encrypted[16:])
            pad = clear[-1]
            if not 1 <= pad <= 16 or clear[-pad:] != bytes([pad]) * pad:
                raise ValueError
            payload = json.loads(clear[:-pad])
            if not isinstance(payload, dict):
                raise ValueError
        if payload.get("type") == "url_verification":
            if not hmac.compare_digest(payload["token"], token):
                raise ValueError
            if not isinstance(payload.get("challenge"), str) or not payload["challenge"]:
                raise ValueError
            return payload
        header = payload["header"]
        if not isinstance(header, dict) or not isinstance(header["token"], str):
            raise ValueError
        if not hmac.compare_digest(header["token"], token):
            raise ValueError
        if header["app_id"] != settings.FEISHU_CLIENT_ID:
            raise ValueError
        if header["tenant_key"] not in settings.FEISHU_ALLOWED_TENANT_KEYS:
            raise ValueError
        if header["event_type"] not in {"im.message.receive_v1", "card.action.trigger"}:
            raise ValueError
        if not isinstance(header["event_id"], str) or not header["event_id"]:
            raise ValueError
        return payload
    except (KeyError, TypeError, ValueError, UnicodeError, IndexError):
        raise PermissionDenied from None


def _command(payload: dict) -> dict:
    header, event = payload["header"], payload["event"]
    if header["event_type"] == "im.message.receive_v1":
        if event["message"]["message_type"] != "text":
            raise ValueError("unsupported_message")
        content = json.loads(event["message"]["content"])["text"].strip()
        sender_id = event["sender"]["sender_id"]["open_id"]
        if content == "预览同步":
            action = "preview"
        elif content == "查看差异":
            action = "reconcile"
        elif content.startswith("查看失败 ") and content[5:].isdigit():
            action = "batch"
        else:
            raise ValueError("unsupported_command")
        return {
            "app_id": header["app_id"],
            "tenant_key": header["tenant_key"],
            "open_id": sender_id,
            "action": action,
            "batch_id": int(content[5:]) if action == "batch" else None,
            "message_id": event["message"]["message_id"],
        }
    value = event["action"]["value"]
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict) or value.get("action") != "confirm_push":
        raise ValueError("unsupported_card_action")
    return {
        "app_id": header["app_id"],
        "tenant_key": header["tenant_key"],
        "open_id": event["operator"]["open_id"],
        "action": "confirm",
        "batch_id": int(value["batch_id"]),
        "version": str(value["version"]),
        "message_id": event.get("message_id", ""),
    }


def ingest_organization_bot_event(headers: dict, body: bytes) -> dict:
    payload = _verified_payload(headers, body)
    if payload.get("type") == "url_verification":
        return {"challenge": payload["challenge"]}
    event_id = payload["header"]["event_id"]
    try:
        details = _command(payload)
    except (AttributeError, KeyError, TypeError, ValueError, IndexError):
        raise PermissionDenied from None
    digest = hashlib.sha256(body).hexdigest()
    with transaction.atomic():
        event, created = IntegrationInboxEvent.objects.get_or_create(
            provider="feishu_organization_bot",
            event_key=event_id,
            defaults={
                "event_type": payload["header"]["event_type"],
                "payload_hash": digest,
                "verified_at": timezone.now(),
                "status": IntegrationInboxEvent.InboxStatus.RECEIVED,
                "details": details,
            },
        )
        if not created and event.payload_hash != digest:
            raise PermissionDenied
        if created:

            def enqueue() -> None:
                from ..tasks import process_organization_bot_event_task

                process_organization_bot_event_task.delay(event.pk)

            transaction.on_commit(enqueue)
    return {"inbox_id": event.pk, "status": event.status}


def recover_organization_bot_events(*, stale_seconds: int = 600, limit: int = 100) -> int:
    if stale_seconds < 60 or not 1 <= limit <= 1000:
        raise ValueError("recovery_bounds_invalid")
    cutoff = timezone.now() - timedelta(seconds=stale_seconds)
    with transaction.atomic():
        events = list(
            IntegrationInboxEvent.objects.select_for_update(skip_locked=True)
            .filter(
                provider="feishu_organization_bot",
                status__in=["RECEIVED", "PROCESSING"],
                updated_at__lt=cutoff,
            )
            .order_by("updated_at", "pk")[:limit]
        )
        for event in events:
            if event.attempt_count >= 3:
                event.status = IntegrationInboxEvent.InboxStatus.FAILED
                event.error_code = "delivery_exhausted"
                event.last_error_at = timezone.now()
                event.save(update_fields=["status", "error_code", "last_error_at", "updated_at"])
                continue
            event.status = IntegrationInboxEvent.InboxStatus.RECEIVED
            event.save(update_fields=["status", "updated_at"])

            def enqueue(event_id=event.pk) -> None:
                from ..tasks import process_organization_bot_event_task

                try:
                    process_organization_bot_event_task.delay(event_id)
                except Exception:
                    logger.exception("组织机器人恢复入队失败 inbox_id=%s", event_id)

            transaction.on_commit(enqueue)
    return len(events)


def _actor(details: dict):
    identity = (
        FeishuIdentity.objects.select_related("user")
        .filter(
            app_id=details["app_id"],
            tenant_key=details["tenant_key"],
            open_id=details["open_id"],
            is_active=True,
        )
        .first()
    )
    if identity is None or not identity.user.is_active:
        raise ValueError("identity_unbound")
    if not identity.user.has_perm("organization.manage_organization"):
        raise ValueError("organization_forbidden")
    return identity.user


def handle_organization_bot_event(event_id: int, *, client=None) -> dict:
    from .. import services

    with transaction.atomic():
        event = IntegrationInboxEvent.objects.select_for_update().get(
            pk=event_id, provider="feishu_organization_bot"
        )
        if event.status != IntegrationInboxEvent.InboxStatus.RECEIVED:
            return {"status": event.status, "inbox_id": event.pk}
        event.status = IntegrationInboxEvent.InboxStatus.PROCESSING
        event.attempt_count += 1
        event.save(update_fields=["status", "attempt_count", "updated_at"])
    details = event.details
    try:
        actor = _actor(details)
        if details["action"] == "preview":
            result = services.preview_organization_push(actor)
        elif details["action"] == "confirm":
            result = services.confirm_organization_push(
                actor, details["batch_id"], details["version"]
            )
        elif details["action"] == "batch":
            result = services.organization_batch_detail(actor, details["batch_id"])
        else:
            result = services.reconcile_organization(actor=actor)
        if client is not None and details["message_id"]:
            try:
                client.reply(details["message_id"], details["action"], result)
            except FeishuError:
                event.error_code = "reply_failed"
        event.status = IntegrationInboxEvent.InboxStatus.PROCESSED
        event.processed_at = timezone.now()
        event.save(update_fields=["status", "error_code", "processed_at", "updated_at"])
        return {**result, "status": event.status, "inbox_id": event.pk}
    except (ValueError, OrganizationSyncBatch.DoesNotExist, PermissionDenied) as exc:
        event.status = IntegrationInboxEvent.InboxStatus.FAILED
        event.error_code = (
            "stale_preview"
            if isinstance(exc, OrganizationSyncBatch.DoesNotExist)
            else "organization_forbidden"
            if isinstance(exc, PermissionDenied)
            else str(exc)[:64]
        )
        event.last_error_at = timezone.now()
        event.save(update_fields=["status", "error_code", "last_error_at", "updated_at"])
        return {"status": event.status, "inbox_id": event.pk, "error_code": event.error_code}
