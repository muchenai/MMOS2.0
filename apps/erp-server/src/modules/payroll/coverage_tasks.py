"""Celery 的公开任务；服务端从配置和数据库重新取证，不接收客户端提供的收件人。"""

from celery import shared_task
from ninja.errors import HttpError


@shared_task(name="payroll.coverage.daily", ignore_result=False)
def daily():
    from . import services

    result = {}
    for kind in ("FUND", "LIABILITY"):
        try:
            result[kind] = services.coverage.scan(kind)
        except HttpError as exc:
            result[kind] = {"status": "BLOCKED", "error": str(exc)}
    return result


@shared_task(name="payroll.coverage.notify", ignore_result=False)
def notify(notice_id):
    from . import services

    return services.coverage.deliver_notice(notice_id)


@shared_task(bind=True, name="payroll.coverage.archive", max_retries=2)
def archive(self, evidence_id):
    from . import services

    if not services.coverage.archive_evidence(evidence_id):
        raise self.retry(exc=RuntimeError("coverage_storage_unavailable"), countdown=30)
    return "READY"
