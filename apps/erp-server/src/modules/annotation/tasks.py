"""标注项目统计、导入和通知等可重试Celery任务入口。"""

import logging

from celery import shared_task
from django.db import InterfaceError, OperationalError

from . import services

logger = logging.getLogger(__name__)


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def schedule_operating_weekly_reminders_task():
    return {"created": services.schedule_operating_weekly_reminders()}


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def recover_project_flow_events_task():
    return {"processed": services.recover_project_flow_events()}


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def advance_project_startup_task(project_id):
    return {"started": services.evaluate_project_startup(project_id)}


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def advance_trial_review_task(trial_id):
    services.sync_trial_review_work(trial_id)
    return {"trial_id": trial_id}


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


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def process_project_maintenance_event_task(event_id):
    return services.process_project_maintenance_event(event_id)


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def recover_project_maintenance_events_task():
    return services.recover_project_maintenance_events()


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def schedule_project_monthly_maintenance_task():
    return services.schedule_project_monthly_maintenance()


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def schedule_project_inactivity_reminders_task():
    return services.schedule_project_inactivity_reminders()


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def process_acceptance_group_handoff_task(group_id):
    return {"ready": services.process_group_handoff(group_id)}


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def recover_acceptance_group_handoffs_task():
    return {"recovered": services.recover_acceptance_group_handoffs()}


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def recalculate_december_preview_task(target_id):
    return services.recalculate_december_preview(target_id)


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def recalculate_operating_report_task(report_id, target_version):
    return services.recalculate_operating_report(report_id, target_version)


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def recover_operating_calculations_task():
    return {"dispatched": services.recover_operating_calculations()}


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def source_operating_work_items_task(project_id=None):
    return {"created": services.source_operating_work_items(project_id)}


@shared_task(
    bind=True, max_retries=3, autoretry_for=(OperationalError, InterfaceError), retry_backoff=True
)
def customer_finance_sync_task(self, sync_id):
    if not services.process_customer_finance_sync(sync_id):
        raise self.retry(countdown=min(60 * (2**self.request.retries), 300))
    return {"complete": True}


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def read_attendance_month_change_task(change_id):
    return services.read_attendance_month_change(change_id)


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def recover_attendance_month_changes_task():
    return {"recovered": services.recover_attendance_month_changes()}


@shared_task(
    bind=True, max_retries=3, autoretry_for=(OperationalError, InterfaceError), retry_backoff=True
)
def company_finance_sync_task(self, sync_id):
    if not services.process_company_finance_sync(sync_id):
        raise self.retry(countdown=min(60 * (2**self.request.retries), 300))
    return {"complete": True}


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def import_part_time_attachment_task(record_id, attachment_id, *, generation):
    return services.import_part_time_attachment(record_id, attachment_id, generation=generation)


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def ensure_part_time_approval_cost_task(record_id, *, generation):
    return services.ensure_part_time_approval_cost(record_id, generation=generation)


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def recover_personnel_schedules_task():
    return services.recover_personnel_schedules()


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def run_personnel_job_task(operation, subject_id, version):
    return services.run_personnel_job(operation, subject_id, version)


@shared_task(autoretry_for=(OperationalError, InterfaceError), retry_backoff=True, max_retries=3)
def deliver_personnel_notice_task(notice_id):
    return services.deliver_personnel_notice(notice_id)
