"""标注项目统计、导入和通知等可重试Celery任务入口。"""

import logging

from celery import shared_task
from django.db import InterfaceError, OperationalError

from . import services

logger = logging.getLogger(__name__)


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def expire_requirements_task():
    count = services.expire_requirements()
    logger.info("Requirement deadline sweep completed: unpublished=%s", count)
    return {"unpublished": count}
