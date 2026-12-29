"""Bounded recruitment maintenance through the HR public service boundary."""

from celery import shared_task


@shared_task(ignore_result=True, acks_late=True, reject_on_worker_lost=True)
def process_work_experience_task(job_id):
    from .services import process_work_experience

    return process_work_experience(job_id)


@shared_task(ignore_result=True)
def recover_work_experience_task():
    from .services import recover_work_experience

    return recover_work_experience()


@shared_task(ignore_result=True)
def recover_formal_onboarding_registrations_task():
    from .services import recover_formal_onboarding_registrations

    return recover_formal_onboarding_registrations()


@shared_task(ignore_result=True)
def dispatch_recruitment_delivery_task(job_id):
    from .services import dispatch_recruitment_delivery

    return dispatch_recruitment_delivery(job_id)


@shared_task(ignore_result=True)
def maintain_recruitment_requests_task():
    from .services import expire_recruitment_requests, recover_recruitment_deliveries

    expire_recruitment_requests()
    return recover_recruitment_deliveries()


@shared_task(ignore_result=True)
def process_direct_onboarding_contract_task(onboarding_id, *, followup_only=False):
    from .services import process_direct_onboarding_contract

    return process_direct_onboarding_contract(onboarding_id, followup_only=followup_only)


@shared_task(ignore_result=True)
def queue_direct_contract_followups_task():
    from .services import (
        queue_auto_dispatch_word_pdf_contracts,
        queue_direct_contract_followups,
    )

    queued = queue_direct_contract_followups()
    auto_queued = queue_auto_dispatch_word_pdf_contracts()
    return queued + auto_queued


@shared_task(ignore_result=True)
def process_onboarding_account_task(pk):
    from .services import process_onboarding_account

    return process_onboarding_account(pk)


@shared_task(ignore_result=True)
def recover_onboarding_account_requests_task():
    from .services import recover_onboarding_account_requests

    return recover_onboarding_account_requests()


@shared_task(ignore_result=True)
def refresh_onboarding_anomalies_task():
    from .services import refresh_configured_onboarding_anomalies

    return refresh_configured_onboarding_anomalies()


@shared_task(ignore_result=True)
def verify_onboarding_feishu_activation_task(onboarding_id):
    from .services import verify_onboarding_feishu_activation

    return verify_onboarding_feishu_activation(onboarding_id)


@shared_task(ignore_result=True)
def poll_onboarding_feishu_activation_task():
    from .services import poll_onboarding_feishu_activation

    return poll_onboarding_feishu_activation()


@shared_task(ignore_result=True)
def refresh_contract_renewal_reminders_task():
    from .services import refresh_contract_renewal_reminders, scan_contract_renewals

    result = scan_contract_renewals()
    if result.get("state") == "SKIPPED":
        return result
    return refresh_contract_renewal_reminders()


@shared_task(bind=True, ignore_result=True, max_retries=3)
def scan_contract_renewals_task(self):
    from django.db import DatabaseError

    from .services import scan_contract_renewals

    try:
        result = scan_contract_renewals()
    except DatabaseError:
        raise self.retry(exc=RuntimeError("renewal_discovery_unavailable"), countdown=60) from None
    if result.get("failed"):
        raise self.retry(exc=RuntimeError("renewal_discovery_incomplete"), countdown=60)
    return result


@shared_task(ignore_result=True)
def sync_contract_renewal_pm_tasks_task():
    from .services import sync_contract_renewal_pm_tasks

    return sync_contract_renewal_pm_tasks()


@shared_task(ignore_result=True)
def write_candidate_training_task(pk):
    from .services import write_candidate_training

    return write_candidate_training(pk)


@shared_task(ignore_result=True)
def deliver_training_notification_task(pk):
    from .services import deliver_training_notification

    return deliver_training_notification(pk)


@shared_task(ignore_result=True)
def maintain_project_training_task():
    from .services import maintain_project_training

    return maintain_project_training()


@shared_task(bind=True, ignore_result=True, max_retries=3)
def process_renewal_signing_task(self, renewal_id, **options):
    from .services import process_renewal_signing

    try:
        return process_renewal_signing(renewal_id, **options)
    except Exception:
        raise self.retry(exc=RuntimeError("renewal_processing_unavailable"), countdown=60) from None


@shared_task(bind=True, ignore_result=True, max_retries=3)
def deliver_renewal_notification_task(self, pk):
    from .services import deliver_renewal_notification

    try:
        return deliver_renewal_notification(pk)
    except Exception:
        raise self.retry(
            exc=RuntimeError("renewal_notice_processing_unavailable"), countdown=60
        ) from None


@shared_task(ignore_result=True)
def maintain_renewal_execution_task():
    from .services import maintain_renewal_execution

    return maintain_renewal_execution()


_STAGE_A_RETRY_COUNTDOWNS = (10, 30, 90)


@shared_task(
    ignore_result=True,
    queue="contract_signing",
    rate_limit="30/m",
    acks_late=True,
    reject_on_worker_lost=True,
    bind=True,
    max_retries=3,
)
def process_contract_dispatch_item_task(self, item_id):
    from celery.exceptions import MaxRetriesExceededError

    from .services import (
        StageARetryableError,
        mark_contract_dispatch_item_stage_a_failed,
        process_contract_dispatch_item,
    )

    try:
        return process_contract_dispatch_item(item_id)
    except StageARetryableError as exc:
        retry_idx = min(int(self.request.retries), len(_STAGE_A_RETRY_COUNTDOWNS) - 1)
        countdown = _STAGE_A_RETRY_COUNTDOWNS[retry_idx]
        try:
            raise self.retry(exc=exc, countdown=countdown) from None
        except MaxRetriesExceededError:
            mark_contract_dispatch_item_stage_a_failed(
                item_id,
                error_code="STAGE_A_MAX_RETRIES_EXCEEDED",
                error_message=f"合同准备阶段多次重试仍未成功：{exc}",
            )
            return {"status": "failed", "error_code": "STAGE_A_MAX_RETRIES_EXCEEDED"}


@shared_task(ignore_result=True, acks_late=True, reject_on_worker_lost=True)
def process_word_pdf_contract_followup_task(contract_id):
    from .services import process_word_pdf_contract_followup

    return process_word_pdf_contract_followup(contract_id)


@shared_task(
    ignore_result=True,
    queue="contract_signing",
    rate_limit="30/m",
    acks_late=True,
    reject_on_worker_lost=True,
)
def process_certificate_record_delivery_task(record_id, *, retry_of_attempt_id=None):
    """证明 PDF 渲染合成与飞书机器人单聊推送（隔离队列 contract_signing，绝不自动重试回执不明）。"""
    from .services import process_certificate_record_delivery

    return process_certificate_record_delivery(record_id, retry_of_attempt_id=retry_of_attempt_id)
