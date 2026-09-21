import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from ..adapters import TrialResourceDispatchError, send_trial_resource

logger = logging.getLogger(__name__)


class RetryableTrialResourceDispatchError(Exception):
    pass


def schedule_trial_resource_dispatch(kind, object_id):
    def enqueue():
        from ..tasks import dispatch_trial_resource_request_task

        try:
            dispatch_trial_resource_request_task.delay(kind, object_id)
        except Exception:
            # Broker exceptions can contain connection URLs. Do not include the
            # exception text or traceback in logs because those URLs may carry a
            # password; the pending row is enough for the compensation worker.
            logger.error(
                "试标资源任务入队失败，等待补偿扫描: kind=%s object_id=%s",
                kind,
                object_id,
            )

    transaction.on_commit(enqueue)


def recover_trial_resource_dispatches(*, stale_seconds, limit):
    if stale_seconds <= 0 or limit <= 0:
        return 0
    stale_before = timezone.now() - timedelta(seconds=stale_seconds)
    from modules.annotation import services as annotation_services
    from modules.hr import services as hr_services

    recoverable = annotation_services.recoverable_trial_resource_dispatches(stale_before, limit)
    remaining = limit - len(recoverable)
    if remaining > 0:
        recoverable.extend(
            hr_services.recoverable_trial_recruitment_dispatches(stale_before, remaining)
        )
    for kind, object_id in recoverable:
        schedule_trial_resource_dispatch(kind, object_id)
    return len(recoverable)


def _business_services(kind):
    if kind == "recruitment":
        from modules.hr import services

        return services
    from modules.annotation import services

    return services


def dispatch_trial_resource_request(kind, object_id):
    # IAM imports integration services during Django startup. Resolve business
    # modules only when a dispatch runs to avoid cross-domain import cycles.
    business_services = _business_services(kind)
    if kind == "recruitment":
        payload = business_services.prepare_trial_recruitment_dispatch(object_id)
    else:
        payload = business_services.prepare_trial_resource_dispatch(kind, object_id)
    if payload is None:
        return {"status": "SKIPPED", "provider": "", "external_request_id": ""}
    try:
        result = send_trial_resource(kind, payload)
        provider = str(result.get("provider", "")).strip()
        external_request_id = str(result.get("external_request_id", "")).strip()
        if not provider or len(provider) > 64:
            raise TrialResourceDispatchError("INVALID_EXTERNAL_PROVIDER", retryable=False)
        if not external_request_id or len(external_request_id) > 128:
            raise TrialResourceDispatchError("INVALID_EXTERNAL_REQUEST_ID", retryable=False)
    except TrialResourceDispatchError as exc:
        if kind == "recruitment":
            business_services.fail_trial_recruitment_dispatch(object_id, exc.code)
        else:
            business_services.fail_trial_resource_dispatch(kind, object_id, exc.code)
        if exc.retryable:
            raise RetryableTrialResourceDispatchError(exc.code) from exc
        return {"status": "FAILED", "provider": "", "external_request_id": ""}
    except Exception as exc:
        if kind == "recruitment":
            business_services.fail_trial_recruitment_dispatch(object_id, "UPSTREAM_ERROR")
        else:
            business_services.fail_trial_resource_dispatch(kind, object_id, "UPSTREAM_ERROR")
        raise RetryableTrialResourceDispatchError("UPSTREAM_ERROR") from exc
    try:
        if kind == "recruitment":
            business_services.complete_trial_recruitment_dispatch(
                object_id, provider, external_request_id
            )
        else:
            business_services.complete_trial_resource_dispatch(
                kind, object_id, provider, external_request_id
            )
    except HttpError:
        raise
    return {
        "status": "SENT",
        "provider": provider,
        "external_request_id": external_request_id,
    }
