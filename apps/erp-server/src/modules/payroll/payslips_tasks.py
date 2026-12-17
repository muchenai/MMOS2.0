"""任务参数只有领域任务 ID；Celery 返回值和异常不包含薪资内容。"""

from celery import shared_task


@shared_task(
    bind=True,
    max_retries=2,
    acks_late=True,
    ignore_result=True,
    name="payroll.render_payroll_export",
)
def render_payroll_export(self, job_id: int):
    from . import services

    if services.payslips.render_job(job_id):
        raise self.retry(countdown=10 * (1 + self.request.retries))
