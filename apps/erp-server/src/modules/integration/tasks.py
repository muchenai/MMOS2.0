"""飞书、对象存储和外部系统适配的幂等 Celery 任务入口。"""

import logging

from celery import shared_task
from django.conf import settings

from . import services
from .feishu.approval_client import ApprovalReadError
from .use_cases.trial_resource_dispatch import RetryableTrialResourceDispatchError
from .use_cases.trial_resource_processing import RetryableInboxProcessingError


@shared_task(bind=True, max_retries=2, ignore_result=True)
def refresh_avatars_task(self, person_ids, identity_id=None):
    result = services.refresh_avatars(
        person_ids, identity_id=identity_id, force=identity_id is not None
    )
    if failed := result["failed"]:
        logging.getLogger(__name__).warning(
            "avatar_refresh_failed count=%d attempt=%d", len(failed), self.request.retries + 1
        )
        raise self.retry(
            args=[failed if identity_id is None else [], identity_id],
            countdown=15 * (self.request.retries + 1),
            exc=RuntimeError("avatar_refresh_failed"),
        )


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def cleanup_unpublished_files_task():
    # Durable upload markers own the lease and finite attempt budget.
    return services.cleanup_unpublished_files(limit=100)


@shared_task(max_retries=0, queue="hr-approval-execution")
def queue_approval_execution_observation_task(event_id: int):
    result = services.queue_approval_execution_observation(event_id)
    return result.pk if result else None


@shared_task(max_retries=0, queue="hr-approval-execution")
def execute_approval_execution_job_task(job_id: int):
    services.execute_approval_execution_job(job_id)


@shared_task(max_retries=0, queue="hr-approval-execution")
def recover_approval_execution_jobs_task():
    return services.recover_approval_execution_jobs()


@shared_task(max_retries=0, queue="hr-approval-execution")
def scan_approval_execution_instances_task():
    return services.scan_approval_execution_instances()


@shared_task(max_retries=0, queue="hr-approval-execution")
def backfill_recent_approval_execution_instances_task():
    return services.backfill_recent_approval_execution_instances()


@shared_task(bind=True, max_retries=3)
def enrich_approval_display_task(self, event_id: int):
    try:
        return services.enrich_approval_display(event_id)
    except ApprovalReadError as exc:
        raise self.retry(exc=exc, countdown=min(30 * (self.request.retries + 1), 120)) from None


@shared_task(max_retries=0)
def queue_approval_display_reads_task():
    return services.queue_approval_display_reads()


@shared_task(max_retries=0)
def sync_outing_approval_instances_task():
    return services.sync_outing_approval_instances()


@shared_task(max_retries=0)
def sync_hr_approval_instances_task():
    return services.sync_hr_approval_instances()


@shared_task(max_retries=0)
def process_approval_event_task(event_id: int):
    services.process_approval_inbox_event(event_id)


@shared_task(max_retries=0)
def recover_approval_events_task():
    return services.recover_approval_events()


@shared_task(max_retries=0)
def process_due_approval_changes_task():
    return services.process_due_approval_changes()


@shared_task(bind=True, max_retries=0)
def build_directory_preview_task(self, batch_id: int):
    # 永久退役返回 503，不对旧 JSON 任务反复重试。
    return services.build_directory_preview(batch_id).pk


@shared_task(max_retries=0)
def read_directory_preview_task(batch_id: int):
    # 仅结构化读取预览；失败留痕后需新建预览，不自动重试永久权限/版本错误。
    services.read_directory_preview(batch_id)


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def read_person_link_preview_task(batch_id: int):
    # Durable attempt count owns retries (initial + 3), including restarted Workers.
    services.read_person_link_preview(batch_id)


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def execute_person_link_batch_task(batch_id: int):
    # Per-item durable attempts and leases own initial + three transient retries.
    services.execute_person_link_batch(batch_id)


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def refresh_person_link_approvals_task(item_id: int):
    # Durable page lease/attempts own the initial read plus three retries.
    services.refresh_person_link_approvals(item_id)


@shared_task(max_retries=0)
def recover_directory_previews_task():
    return services.recover_directory_previews()


@shared_task(max_retries=0)
def execute_directory_import_task(batch_id: int):
    # 永久权限/旧值错误不自动重试；进度和有限租约恢复在同步服务中维护。
    services.execute_directory_import(batch_id)


@shared_task(max_retries=0)
def recover_directory_imports_task():
    return services.recover_directory_imports()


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


@shared_task(max_retries=0)
def execute_project_group_task(request_id):
    return services.execute_project_group_creation(request_id)


@shared_task(max_retries=0)
def recover_project_groups_task():
    return {
        "delivered": services.recover_project_group_deliveries(),
        "reconciled": services.reconcile_project_group_results(),
    }


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def process_finance_approval_read_task(job_id: int):
    return services.process_finance_approval_read_job(job_id)


@shared_task(max_retries=0)
def recover_finance_approval_reads_task():
    try:
        services.recover_part_time_history_sync()
    except Exception as exc:
        # Report the isolated component and finite exception type, never raw source
        # payloads/configuration/DB values from an arbitrary exception message.
        logging.getLogger(__name__).error(
            "part_time_history_recovery_failed", extra={"error_type": type(exc).__name__}
        )
    try:
        services.recover_part_time_attachments()
    except Exception as exc:
        logging.getLogger(__name__).error(
            "part_time_attachment_recovery_failed", extra={"error_type": type(exc).__name__}
        )
    try:
        services.recover_part_time_approval_costs()
    except Exception as exc:
        logging.getLogger(__name__).error(
            "part_time_cost_recovery_failed", extra={"error_type": type(exc).__name__}
        )
    return services.recover_finance_approval_reads()


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def execute_contract_sync_task(job_id):
    services.execute_contract_sync(job_id)


@shared_task(max_retries=0)
def schedule_contract_syncs_task():
    return services.schedule_contract_syncs()


@shared_task(max_retries=0)
def recover_contract_syncs_task():
    return services.recover_contract_syncs()


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def run_candidate_sync_task(pk):
    services.run_candidate_sync(pk)


@shared_task(max_retries=0)
def schedule_candidate_syncs_task():
    return services.schedule_candidate_syncs()


@shared_task(max_retries=0)
def recover_candidate_syncs_task():
    return services.recover_candidate_syncs()


@shared_task(ignore_result=True, rate_limit="8/s")
def read_attendance_approval_task(pk):
    return services.read_attendance_approval(pk)


@shared_task(ignore_result=True)
def read_attendance_approval_history_task(pk):
    return services.read_attendance_approval_history(pk)


@shared_task(ignore_result=True)
def recover_attendance_approval_reads_task():
    return services.recover_attendance_approval_reads()


@shared_task(max_retries=0)
def queue_due_outing_tests_task():
    return services.queue_due_outing_tests()


@shared_task(max_retries=0)
def advance_outing_test_task(request_id):
    services.advance_outing_test(request_id)


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def process_project_incentive_job_task(job_id):
    return services.process_project_incentive_job(job_id)


@shared_task(max_retries=0)
def recover_project_incentive_jobs_task():
    return services.recover_project_incentive_jobs()


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def preview_project_incentive_backfill_task(preview_id):
    return services.process_project_incentive_backfill_preview(preview_id)


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def archive_contract_attachment_task(attachment_id):
    return services.archive_contract_attachment(attachment_id)


@shared_task(max_retries=0)
def recover_contract_attachments_task():
    return services.recover_contract_attachments()


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def execute_cli_file_cleanup(receipt_id):
    return services.execute_cli_file_cleanup(receipt_id)


@shared_task(max_retries=0)
def discover_cli_file_cleanup_candidates():
    return services.discover_cli_file_cleanup_candidates()


@shared_task(max_retries=0)
def recover_cli_file_cleanup():
    return services.recover_cli_file_cleanup()


@shared_task(ignore_result=True, max_retries=0, soft_time_limit=150, time_limit=180)
def sync_onboarding_offer_sources_task():
    from .services import sync_onboarding_offer_sources

    return sync_onboarding_offer_sources()


@shared_task(ignore_result=True, max_retries=0, soft_time_limit=150, time_limit=180)
def sync_onboarding_signatures_task():
    return services.sync_onboarding_signatures()


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def process_part_time_history_sync_task(run_id: int):
    return services.process_part_time_history_sync(run_id)


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def archive_part_time_attachment_task(record_id, attachment_id, *, generation, verify_source=False):
    return services.archive_part_time_attachment(
        record_id,
        attachment_id,
        generation=generation,
        verify_source=verify_source,
    )


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True, rate_limit="5/s")
def read_monthly_personal_attendance_task(pk):
    return services.read_monthly_personal_attendance(pk)


@shared_task(max_retries=0)
def schedule_monthly_personal_attendance_task():
    return services.schedule_monthly_personal_attendance()


@shared_task(max_retries=0)
def recover_monthly_personal_attendance_task():
    return services.recover_monthly_personal_attendance()


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True, rate_limit="5/s")
def read_daily_personal_attendance_task(pk):
    return services.read_daily_personal_attendance(pk)


@shared_task(max_retries=0)
def schedule_daily_personal_attendance_task():
    return services.schedule_daily_personal_attendance()


@shared_task(max_retries=0)
def recover_daily_personal_attendance_task():
    return services.recover_daily_personal_attendance()


@shared_task(max_retries=0)
def archive_personnel_attachment_task(archive_id):
    return services.archive_personnel_attachment(archive_id)


@shared_task(max_retries=0)
def recover_personnel_attachments_task():
    return services.recover_personnel_attachments()


@shared_task(max_retries=0)
def sync_personnel_sources_task():
    return services.sync_all_personnel_sources()


@shared_task(max_retries=0)
def scan_auto_person_links_task():
    return services.scan_auto_person_links()


@shared_task(max_retries=0)
def auto_link_people_task(person_ids: list[int]):
    return services.auto_link_people(person_ids)


@shared_task(max_retries=0, acks_late=True, reject_on_worker_lost=True)
def run_hr_background_sync_task(job_id: int):
    return services.run_hr_background_sync(job_id)


@shared_task(bind=True, max_retries=3, acks_late=True, ignore_result=True)
def verify_salary_approval_task(self, event_id: int):
    try:
        return services.verify_salary_approval(event_id)
    except Exception:
        logging.getLogger(__name__).warning("salary_approval_verify_failed receipt=%s", event_id)
        raise self.retry(
            countdown=30 * (self.request.retries + 1),
            exc=RuntimeError("salary_approval_verify_failed"),
        ) from None
