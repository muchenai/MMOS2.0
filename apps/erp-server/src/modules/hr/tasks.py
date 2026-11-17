"""Bounded recruitment maintenance through the HR public service boundary."""

from celery import shared_task


@shared_task(ignore_result=True)
def dispatch_recruitment_delivery_task(job_id):
    from .services import dispatch_recruitment_delivery

    return dispatch_recruitment_delivery(job_id)


@shared_task(ignore_result=True)
def maintain_recruitment_requests_task():
    from .services import expire_recruitment_requests, recover_recruitment_deliveries

    expire_recruitment_requests()
    return recover_recruitment_deliveries()
