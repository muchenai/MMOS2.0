import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.utils import timezone

from modules.iam.models import FeishuIdentity, User
from modules.integration import models, services, tasks


def _event(*, event_id="evt-1", open_id="ou-admin", tenant="bot-tenant", content="预览同步"):
    return {
        "schema": "2.0",
        "header": {
            "event_id": event_id,
            "event_type": "im.message.receive_v1",
            "app_id": "bot-app",
            "tenant_key": tenant,
            "token": "verification-token",
        },
        "event": {
            "sender": {"sender_id": {"open_id": open_id}},
            "message": {
                "message_id": "om-1",
                "chat_type": "p2p",
                "message_type": "text",
                "content": json.dumps({"text": content}),
            },
        },
    }


def _signed(event, settings):
    body = json.dumps(event, separators=(",", ":")).encode()
    timestamp = str(int(datetime.now(UTC).timestamp()))
    nonce = "nonce-1"
    signature = hashlib.sha256(
        (timestamp + nonce + settings.FEISHU_BOT_ENCRYPT_KEY).encode() + body
    ).hexdigest()
    return body, {
        "X-Lark-Request-Timestamp": timestamp,
        "X-Lark-Request-Nonce": nonce,
        "X-Lark-Signature": signature,
    }


@pytest.fixture
def bot_settings(settings):
    settings.FEISHU_CLIENT_ID = "bot-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["bot-tenant"]
    settings.FEISHU_BOT_ENCRYPT_KEY = "encrypt-key"
    settings.FEISHU_BOT_VERIFICATION_TOKEN = "verification-token"
    return settings


@pytest.mark.django_db
def test_bot_rejects_invalid_signature_without_inbox(bot_settings):
    body, headers = _signed(_event(), bot_settings)
    headers["X-Lark-Signature"] = "0" * 64

    with pytest.raises(PermissionDenied):
        services.ingest_organization_bot_event(headers, body)

    assert not models.IntegrationInboxEvent.objects.exists()


@pytest.mark.django_db
def test_bot_deduplicates_verified_delivery(
    bot_settings, monkeypatch, django_capture_on_commit_callbacks
):
    body, headers = _signed(_event(), bot_settings)
    queued = []
    monkeypatch.setattr(tasks.process_organization_bot_event_task, "delay", queued.append)

    with django_capture_on_commit_callbacks(execute=True):
        first = services.ingest_organization_bot_event(headers, body)
        second = services.ingest_organization_bot_event(headers, body)

    assert first == second
    assert models.IntegrationInboxEvent.objects.count() == 1
    assert queued == [first["inbox_id"]]


@pytest.mark.django_db
def test_bot_rejects_unknown_and_cross_tenant_identity(bot_settings):
    user = User.objects.create_user(username="bot-admin", is_superuser=True)
    FeishuIdentity.objects.create(
        user=user,
        app_id="bot-app",
        tenant_key="bot-tenant",
        open_id="ou-admin",
        employee_no="ADMIN",
    )
    body, headers = _signed(_event(open_id="ou-stranger"), bot_settings)
    inbox = services.ingest_organization_bot_event(headers, body)

    result = services.handle_organization_bot_event(inbox["inbox_id"], client=None)

    assert result["status"] == "FAILED"
    assert result["error_code"] == "identity_unbound"


@pytest.mark.django_db
def test_bot_authorized_preview_uses_bound_actor(bot_settings, monkeypatch):
    user = User.objects.create_user(username="bot-admin", is_superuser=True)
    FeishuIdentity.objects.create(
        user=user,
        app_id="bot-app",
        tenant_key="bot-tenant",
        open_id="ou-admin",
        employee_no="ADMIN",
    )
    models.OrganizationSyncConfig.objects.create(
        app_id="bot-app", tenant_key="bot-tenant", mode="ERP"
    )
    body, headers = _signed(_event(), bot_settings)
    inbox = services.ingest_organization_bot_event(headers, body)
    seen = []
    monkeypatch.setattr(
        services,
        "preview_organization_push",
        lambda actor: (
            seen.append(actor.pk)
            or {
                "batch_id": 7,
                "version": "v1",
                "status": "PREVIEWED",
                "counts": {"departments": 1, "people": 0},
                "conflicts": [],
            }
        ),
    )

    result = services.handle_organization_bot_event(inbox["inbox_id"], client=None)

    assert seen == [user.pk]
    assert result["status"] == "PROCESSED"
    assert result["batch_id"] == 7


@pytest.mark.django_db
def test_bot_rejects_cross_tenant_event(bot_settings):
    body, headers = _signed(_event(tenant="other-tenant"), bot_settings)

    with pytest.raises(PermissionDenied):
        services.ingest_organization_bot_event(headers, body)


@pytest.mark.django_db
def test_bot_rejects_user_without_permission(bot_settings):
    user = User.objects.create_user(username="bot-reader")
    FeishuIdentity.objects.create(
        user=user,
        app_id="bot-app",
        tenant_key="bot-tenant",
        open_id="ou-admin",
        employee_no="READER",
    )
    body, headers = _signed(_event(), bot_settings)
    inbox = services.ingest_organization_bot_event(headers, body)

    result = services.handle_organization_bot_event(inbox["inbox_id"])

    assert result["error_code"] == "organization_forbidden"


@pytest.mark.django_db
def test_card_confirmation_checks_batch_version(bot_settings):
    user = User.objects.create_user(username="bot-admin", is_superuser=True)
    FeishuIdentity.objects.create(
        user=user,
        app_id="bot-app",
        tenant_key="bot-tenant",
        open_id="ou-admin",
        employee_no="ADMIN",
    )
    models.OrganizationSyncConfig.objects.create(
        app_id="bot-app", tenant_key="bot-tenant", mode="ERP"
    )
    event = _event()
    event["header"]["event_type"] = "card.action.trigger"
    event["event"] = {
        "operator": {"open_id": "ou-admin"},
        "action": {"value": {"action": "confirm_push", "batch_id": 9, "version": "expired"}},
    }
    body, headers = _signed(event, bot_settings)
    inbox = services.ingest_organization_bot_event(headers, body)

    result = services.handle_organization_bot_event(inbox["inbox_id"])

    assert result["status"] == "FAILED"


@pytest.mark.django_db
def test_signed_bot_callback_accepts_challenge_but_not_unsigned(bot_settings):
    payload = {
        "type": "url_verification",
        "token": "verification-token",
        "challenge": "challenge-1",
    }
    body, headers = _signed(payload, bot_settings)
    client = Client()

    denied = client.post(
        "/api/v1/integrations/feishu/organization/bot/events",
        data=body,
        content_type="application/json",
    )
    accepted = client.post(
        "/api/v1/integrations/feishu/organization/bot/events",
        data=body,
        content_type="application/json",
        headers=headers,
    )

    assert denied.status_code == 403
    assert accepted.status_code == 200
    assert accepted.json() == {"challenge": "challenge-1"}


@pytest.mark.django_db
def test_bot_recovery_requeues_stale_processing_event(
    bot_settings, monkeypatch, django_capture_on_commit_callbacks
):
    body, headers = _signed(_event(), bot_settings)
    inbox = services.ingest_organization_bot_event(headers, body)
    models.IntegrationInboxEvent.objects.filter(pk=inbox["inbox_id"]).update(
        status="PROCESSING", updated_at=timezone.now() - timedelta(minutes=20)
    )
    queued = []
    monkeypatch.setattr(tasks.process_organization_bot_event_task, "delay", queued.append)

    with django_capture_on_commit_callbacks(execute=True):
        count = services.recover_organization_bot_events(stale_seconds=600)

    assert count == 1
    assert queued == [inbox["inbox_id"]]


@pytest.mark.django_db
def test_signed_malformed_payload_fails_closed(bot_settings):
    body, headers = _signed([], bot_settings)

    with pytest.raises(PermissionDenied):
        services.ingest_organization_bot_event(headers, body)

    assert not models.IntegrationInboxEvent.objects.exists()


@pytest.mark.django_db
def test_bot_recovery_stops_after_three_failed_deliveries(
    bot_settings, monkeypatch, django_capture_on_commit_callbacks
):
    body, headers = _signed(_event(), bot_settings)
    inbox = services.ingest_organization_bot_event(headers, body)
    models.IntegrationInboxEvent.objects.filter(pk=inbox["inbox_id"]).update(
        status="PROCESSING", attempt_count=3, updated_at=timezone.now() - timedelta(hours=1)
    )
    queued = []
    monkeypatch.setattr(tasks.process_organization_bot_event_task, "delay", queued.append)

    with django_capture_on_commit_callbacks(execute=True):
        services.recover_organization_bot_events(stale_seconds=600)

    event = models.IntegrationInboxEvent.objects.get(pk=inbox["inbox_id"])
    assert event.status == "FAILED"
    assert event.error_code == "delivery_exhausted"
    assert queued == []
