import hashlib
import json

from django.db import IntegrityError, transaction
from django.utils import timezone

from erp_server.business import validated
from modules.integration.dto import TrialResourceEventEnvelope
from modules.integration.models import IntegrationInboxEvent, IntegrationSyncFailure


def _payload_hash(event: dict) -> str:
    canonical = json.dumps(
        event,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _result(event, *, duplicate: bool, conflict: bool) -> dict:
    return {
        "inbox_id": event.pk,
        "status": IntegrationInboxEvent.InboxStatus.CONFLICT if conflict else event.status,
        "duplicate": duplicate,
        "conflict": conflict,
    }


def _record_conflict(event) -> dict:
    IntegrationSyncFailure.objects.create(
        status=IntegrationInboxEvent.InboxStatus.CONFLICT,
        details={
            "error_code": "EVENT_PAYLOAD_CONFLICT",
            "inbox_id": event.pk,
            "provider": event.provider,
            "event_key": event.event_key,
        },
    )
    return _result(event, duplicate=False, conflict=True)


def _compare_existing(event, payload_hash: str) -> dict:
    if event.payload_hash == payload_hash:
        return _result(event, duplicate=True, conflict=False)
    return _record_conflict(event)


@transaction.atomic
def ingest_verified_trial_resource_event(data: dict) -> dict:
    normalized = validated(TrialResourceEventEnvelope, data)
    payload_hash = _payload_hash(normalized)
    provider = normalized["provider"]
    event_key = normalized["event_key"]
    existing = (
        IntegrationInboxEvent.objects.select_for_update()
        .filter(provider=provider, event_key=event_key)
        .first()
    )
    if existing is not None:
        return _compare_existing(existing, payload_hash)

    try:
        with transaction.atomic():
            event = IntegrationInboxEvent.objects.create(
                provider=provider,
                event_key=event_key,
                event_type="TRIAL_RESOURCE_RESULT",
                resource_kind=normalized["resource_kind"],
                external_request_id=normalized["external_request_id"],
                correlation_key=(
                    f"{normalized['resource_kind']}:{normalized['external_request_id']}"
                ),
                event_version=normalized["event_version"],
                payload_hash=payload_hash,
                verified_at=timezone.now(),
                occurred_at=normalized["occurred_at"],
                status=IntegrationInboxEvent.InboxStatus.RECEIVED,
                details=normalized["normalized_payload"],
            )
    except IntegrityError:
        existing = (
            IntegrationInboxEvent.objects.select_for_update()
            .filter(provider=provider, event_key=event_key)
            .first()
        )
        if existing is None:
            raise
        return _compare_existing(existing, payload_hash)

    return _result(event, duplicate=False, conflict=False)
