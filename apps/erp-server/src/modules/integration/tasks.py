"""飞书、对象存储和外部系统适配的幂等 Celery 任务入口。"""

from celery import shared_task
from django.conf import settings

from . import services
from .models import OrganizationSyncItem
from .use_cases.trial_resource_dispatch import RetryableTrialResourceDispatchError
from .use_cases.trial_resource_processing import RetryableInboxProcessingError


@shared_task(bind=True, autoretry_for=(Exception,), retry_backoff=True, max_retries=3)
def sync_feishu_approval_event(self, event_id: int) -> None:
    """异步审批同步占位入口；详情查询和业务分发在后续批次实现。"""
    services.mark_approval_event_processing(event_id)


@shared_task(bind=True, max_retries=3)
def dispatch_trial_resource_request_task(self, kind: str, object_id: int):
    try:
        return services.dispatch_trial_resource_request(kind, object_id)
    except RetryableTrialResourceDispatchError as exc:
        countdown = min(2**self.request.retries, 60)
        raise self.retry(exc=exc, countdown=countdown) from exc


@shared_task
def recover_trial_resource_dispatches_task():
    return services.recover_trial_resource_dispatches(
        stale_seconds=settings.TRIAL_RESOURCE_DISPATCH_STALE_SECONDS,
        limit=settings.TRIAL_RESOURCE_DISPATCH_SCAN_LIMIT,
    )


@shared_task(bind=True, max_retries=3)
def process_trial_resource_inbox_event_task(self, inbox_id: int):
    try:
        return services.process_trial_resource_inbox_event(inbox_id)
    except RetryableInboxProcessingError as exc:
        if self.request.retries >= self.max_retries:
            services.mark_trial_resource_inbox_retry_exhausted(inbox_id)
            raise
        countdown = min(2**self.request.retries, 60)
        raise self.retry(exc=exc, countdown=countdown) from exc


@shared_task
def recover_trial_resource_inbox_events_task():
    return services.recover_trial_resource_inbox_events(
        stale_seconds=settings.TRIAL_RESOURCE_INBOX_STALE_SECONDS,
        limit=settings.TRIAL_RESOURCE_INBOX_SCAN_LIMIT,
    )


@shared_task(bind=True, max_retries=5)
def push_organization_batch_task(self, batch_id: int):
    result = services.run_organization_push(batch_id)
    transient = OrganizationSyncItem.objects.filter(
        batch_id=batch_id,
        status="FAILED",
        error_code__in=["feishu_unavailable", "dependency_pending"],
    ).exists()
    if transient and self.request.retries < self.max_retries:
        raise self.retry(countdown=min(60 * 2**self.request.retries, 900))
    return result


@shared_task
def reconcile_organization_task():
    from .models import OrganizationSyncConfig

    if OrganizationSyncConfig.objects.filter(mode="ERP").count() != 1:
        return None
    return services.reconcile_organization()


@shared_task
def process_organization_bot_event_task(event_id: int):
    from .feishu.organization_bot_client import FeishuOrganizationBotClient

    return services.handle_organization_bot_event(event_id, client=FeishuOrganizationBotClient())


@shared_task
def recover_organization_pushes_task():
    return services.recover_organization_pushes()


@shared_task
def recover_organization_bot_events_task():
    return services.recover_organization_bot_events(stale_seconds=1800)
