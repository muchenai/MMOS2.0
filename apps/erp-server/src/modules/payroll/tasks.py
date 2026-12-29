"""薪资计算、复核和结果的幂等 Celery 任务入口。"""

from celery import shared_task
from django.conf import settings
from django.db import OperationalError

from . import coverage_tasks as coverage_tasks
from .payslips_tasks import render_payroll_export as render_payroll_export


@shared_task(
    bind=True,
    max_retries=2,
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    ignore_result=True,
)
def deliver_close_notice(self, notice_id):
    from . import services

    if services.deliver_close_notice(notice_id):
        raise self.retry(countdown=60 * (self.request.retries + 1))


@shared_task(autoretry_for=(OperationalError,), max_retries=2, retry_backoff=True)
def scan_close_preflight():
    from . import services

    return services.scan_close_preflight()


@shared_task(autoretry_for=(OperationalError,), max_retries=2, retry_backoff=True)
def recover_close_notices():
    from . import services

    return services.recover_close_notices()


@shared_task(autoretry_for=(OperationalError,), retry_backoff=True, max_retries=2)
def schedule_funding_notices():
    from . import services

    return services.funding.on_eighth()


@shared_task(autoretry_for=(OperationalError,), retry_backoff=True, max_retries=2)
def recover_funding_notices():
    from . import services

    return services.funding.recover()


@shared_task(
    bind=True,
    max_retries=settings.PAYROLL_FUNDING_NOTICE_ATTEMPTS - 1,
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    ignore_result=True,
)
def deliver_funding_notice(self, notice_id):
    from . import services

    if services.funding.deliver(notice_id):
        raise self.retry(
            countdown=settings.PAYROLL_FUNDING_RETRY_SECONDS * (self.request.retries + 1)
        )


@shared_task(
    bind=True,
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    max_retries=2,
    ignore_result=True,
)
def render_tax_filing(self, job_id):
    from . import services

    if services.tax_filings.render_job(job_id):
        raise self.retry(countdown=10 * (self.request.retries + 1))


@shared_task(autoretry_for=(OperationalError,), retry_backoff=True, max_retries=2)
def sweep_expired_special_cost_plans():
    """F06 每日 00:10 (Asia/Shanghai) 巡检已到期特殊成本方案，回退常规标准或转职能取消。"""
    from . import services

    return services.sweep_expired_special_cost_plans()
