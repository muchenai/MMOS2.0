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
def verify_onboarding_feishu_activation_task(onboarding_id):
    from .services import verify_onboarding_feishu_activation

    return verify_onboarding_feishu_activation(onboarding_id)


@shared_task(ignore_result=True)
def poll_onboarding_feishu_activation_task():
    from .services import poll_onboarding_feishu_activation

    return poll_onboarding_feishu_activation()
