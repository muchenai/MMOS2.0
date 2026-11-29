"""Bounded recruitment maintenance through the HR public service boundary."""

from celery import shared_task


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
    from .services import queue_direct_contract_followups

    return queue_direct_contract_followups()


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
    from django.conf import settings

    from modules.iam.models import User

    from .use_cases.onboarding_anomalies import refresh_onboarding_anomalies

    owner_id = getattr(settings, "HR_ONBOARDING_BUSINESS_OWNER_USER_ID", None)
    owner = User.objects.filter(pk=owner_id, is_active=True).first() if owner_id else None
    if owner is None:
        return {"state": "SKIPPED", "reason": "未配置有效的人事业务负责人"}
    rows = refresh_onboarding_anomalies(owner)
    return {"state": "COMPLETED", "created": len(rows)}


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
