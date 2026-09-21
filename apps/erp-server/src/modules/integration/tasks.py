"""飞书、对象存储和外部系统适配的幂等 Celery 任务入口。"""

from celery import shared_task
from django.conf import settings

from . import services
from .use_cases.trial_resource_dispatch import RetryableTrialResourceDispatchError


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
