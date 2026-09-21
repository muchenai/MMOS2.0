import logging
from datetime import timedelta

from django.db import transaction
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError

from modules.integration.models import IntegrationInboxEvent, IntegrationSyncFailure

logger = logging.getLogger(__name__)


class RetryableInboxProcessingError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _result(event) -> dict:
    return {
        "inbox_id": event.pk,
        "status": event.status,
        "error_code": event.error_code,
    }


def _record_version_conflict(event) -> None:
    IntegrationSyncFailure.objects.create(
        status=IntegrationInboxEvent.InboxStatus.CONFLICT,
        details={
            "error_code": "EVENT_VERSION_CONFLICT",
            "inbox_id": event.pk,
            "provider": event.provider,
            "event_key": event.event_key,
            "correlation_key": event.correlation_key,
            "event_version": event.event_version,
        },
    )


@transaction.atomic
def _prepare(inbox_id: int) -> dict:
    event = IntegrationInboxEvent.objects.select_for_update().get(pk=inbox_id)
    terminal = {
        IntegrationInboxEvent.InboxStatus.PROCESSED,
        IntegrationInboxEvent.InboxStatus.IGNORED_STALE,
        IntegrationInboxEvent.InboxStatus.CONFLICT,
    }
    if event.status in terminal or (
        event.status == IntegrationInboxEvent.InboxStatus.FAILED
        and event.error_code != "TRANSIENT_INTERNAL"
    ):
        return {"process": False, "result": _result(event)}

    processed = list(
        IntegrationInboxEvent.objects.select_for_update()
        .filter(
            provider=event.provider,
            correlation_key=event.correlation_key,
            status=IntegrationInboxEvent.InboxStatus.PROCESSED,
        )
        .exclude(pk=event.pk)
        .order_by("-event_version", "pk")
    )
    if processed:
        latest_version = processed[0].event_version
        if latest_version is not None and event.event_version is not None:
            if latest_version > event.event_version:
                event.status = IntegrationInboxEvent.InboxStatus.IGNORED_STALE
                event.error_code = ""
                event.processed_at = timezone.now()
                event.save(update_fields=["status", "error_code", "processed_at", "updated_at"])
                return {"process": False, "result": _result(event)}
            if latest_version == event.event_version:
                event.status = IntegrationInboxEvent.InboxStatus.CONFLICT
                event.error_code = "EVENT_VERSION_CONFLICT"
                event.processed_at = timezone.now()
                event.save(update_fields=["status", "error_code", "processed_at", "updated_at"])
                _record_version_conflict(event)
                return {"process": False, "result": _result(event)}

    event.status = IntegrationInboxEvent.InboxStatus.PROCESSING
    event.attempt_count += 1
    event.error_code = ""
    event.save(update_fields=["status", "attempt_count", "error_code", "updated_at"])
    return {
        "process": True,
        "event": {
            "inbox_id": event.pk,
            "provider": event.provider,
            "event_key": event.event_key,
            "resource_kind": event.resource_kind,
            "external_request_id": event.external_request_id,
            "payload": event.details,
        },
    }


def _route(event: dict) -> None:
    result_key = f"{event['provider']}:{event['event_key']}"
    if event["resource_kind"] == "recommendation":
        from modules.annotation import services as business_services

        business_services.apply_external_recommendation_result(
            event["provider"],
            event["external_request_id"],
            result_key,
            event["payload"],
        )
        return
    if event["resource_kind"] == "secondment":
        from modules.annotation import services as business_services

        business_services.apply_external_secondment_result(
            event["provider"],
            event["external_request_id"],
            result_key,
            event["payload"],
        )
        return
    if event["resource_kind"] == "recruitment":
        from modules.hr import services as business_services

        business_services.confirm_external_trial_recruitment_person(
            event["provider"],
            event["external_request_id"],
            result_key,
            event["payload"],
        )
        return
    raise HttpError(422, "不支持的试标资源事件类型")


@transaction.atomic
def _complete(inbox_id: int) -> dict:
    event = IntegrationInboxEvent.objects.select_for_update().get(pk=inbox_id)
    if event.status == IntegrationInboxEvent.InboxStatus.PROCESSED:
        return _result(event)
    if event.status != IntegrationInboxEvent.InboxStatus.PROCESSING:
        return _result(event)
    event.status = IntegrationInboxEvent.InboxStatus.PROCESSED
    event.error_code = ""
    event.processed_at = timezone.now()
    event.save(update_fields=["status", "error_code", "processed_at", "updated_at"])
    return _result(event)


@transaction.atomic
def _fail(inbox_id: int, error_code: str) -> dict:
    event = IntegrationInboxEvent.objects.select_for_update().get(pk=inbox_id)
    event.status = IntegrationInboxEvent.InboxStatus.FAILED
    event.error_code = error_code
    event.last_error_at = timezone.now()
    event.save(update_fields=["status", "error_code", "last_error_at", "updated_at"])
    return _result(event)


@transaction.atomic
def mark_trial_resource_inbox_retry_exhausted(inbox_id: int) -> dict:
    return _fail(inbox_id, "RETRY_EXHAUSTED")


@transaction.atomic
def recover_trial_resource_inbox_events(*, stale_seconds: int, limit: int) -> int:
    if stale_seconds <= 0 or limit <= 0:
        return 0
    stale_before = timezone.now() - timedelta(seconds=stale_seconds)
    rows = list(
        IntegrationInboxEvent.objects.select_for_update(skip_locked=True)
        .filter(
            status__in=[
                IntegrationInboxEvent.InboxStatus.RECEIVED,
                IntegrationInboxEvent.InboxStatus.PROCESSING,
            ],
            updated_at__lte=stale_before,
            provider__isnull=False,
            resource_kind__isnull=False,
        )
        .order_by("updated_at", "pk")[:limit]
    )
    from .trial_resource_inbox import schedule_trial_resource_inbox_processing

    for event in rows:
        if event.status == IntegrationInboxEvent.InboxStatus.PROCESSING:
            event.status = IntegrationInboxEvent.InboxStatus.RECEIVED
            event.save(update_fields=["status", "updated_at"])
        schedule_trial_resource_inbox_processing(
            event.pk,
            event.provider,
            event.resource_kind,
        )
    return len(rows)


def process_trial_resource_inbox_event(inbox_id: int) -> dict:
    prepared = _prepare(inbox_id)
    if not prepared["process"]:
        return prepared["result"]
    try:
        _route(prepared["event"])
    except Http404:
        return _fail(inbox_id, "UNKNOWN_EXTERNAL_REQUEST")
    except HttpError as exc:
        if exc.status_code in {404, 409, 422}:
            code = (
                "UNKNOWN_EXTERNAL_REQUEST" if exc.status_code == 404 else "BUSINESS_STATE_REJECTED"
            )
            return _fail(inbox_id, code)
        _fail(inbox_id, "TRANSIENT_INTERNAL")
        logger.error("试标资源事件业务服务异常: inbox_id=%s", inbox_id)
        raise RetryableInboxProcessingError("TRANSIENT_INTERNAL") from exc
    except Exception as exc:
        _fail(inbox_id, "TRANSIENT_INTERNAL")
        logger.error("试标资源事件处理异常: inbox_id=%s", inbox_id)
        raise RetryableInboxProcessingError("TRANSIENT_INTERNAL") from exc
    return _complete(inbox_id)
