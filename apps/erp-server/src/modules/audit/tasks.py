from celery import shared_task

from . import services


@shared_task(bind=True, max_retries=3, ignore_result=True)
def deliver_operation_card(self, pk):
    status = services.deliver_card(pk)
    if status == "FAILED" and self.request.retries < self.max_retries:
        raise self.retry(countdown=60 * 2**self.request.retries)
    return status


@shared_task(ignore_result=True)
def recover_operation_cards():
    services.recover_deliveries()
