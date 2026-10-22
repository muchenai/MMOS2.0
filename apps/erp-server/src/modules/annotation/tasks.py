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


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def execute_output_sync_task(job_id):
    return services.run_output_sync_job(job_id)


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def recover_output_sync_jobs_task():
    return {
        "jobs": services.recover_output_sync_jobs(),
        "notifications": services.recover_output_notifications(),
    }


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def schedule_output_sync_task(slot):
    return {"queued": services.schedule_output_sync(slot=slot)}


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def notify_output_sync_task(job_id):
    return services.notify_output_sync(job_id)


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def read_monthly_attendance_task(submission_id):
    result = services.read_monthly_attendance(submission_id)
    if result["read_status"] == "QUEUED":
        services.enqueue_monthly_attendance(submission_id)
    return result


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def recover_monthly_attendance_task():
    return {
        "recovered": services.recover_monthly_attendance(),
        "batches": services.recover_attendance_batches(),
    }


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def read_attendance_batch_task(batch_id):
    result = services.read_attendance_batch(batch_id)
    if result["read_status"] == "QUEUED":
        services.enqueue_attendance_batch(batch_id)
    return result
