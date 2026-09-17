"""飞书、对象存储和外部系统适配的幂等 Celery 任务入口。"""

from celery import shared_task

from . import services


@shared_task(bind=True, autoretry_for=(Exception,), retry_backoff=True, max_retries=3)
def sync_feishu_approval_event(self, event_id: int) -> None:
    """异步审批同步占位入口；详情查询和业务分发在后续批次实现。"""
    services.mark_approval_event_processing(event_id)
