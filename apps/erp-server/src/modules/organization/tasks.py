"""公司、部门、岗位等组织结构的幂等 Celery 任务入口。"""

from celery import shared_task
from django.conf import settings
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.integration.services import HolidayCalendarError

from . import services


@shared_task(bind=True, max_retries=2, soft_time_limit=60, time_limit=90)
def refresh_company_holiday_calendar_task(self, company_id, year, idempotency_key):
    if not settings.HOLIDAY_CALENDAR_REFRESH_ENABLED:
        return {"status": "DISABLED"}
    try:
        return services.refresh_company_holiday_calendar(company_id, year, idempotency_key)
    except HolidayCalendarError as error:
        if error.retryable:
            raise self.retry(exc=RuntimeError(error.code), countdown=60) from None
        return {"status": "FAILED", "error_code": error.code}
    except (PermissionDenied, HttpError):
        return {"status": "FAILED", "error_code": "AUTHORIZATION_REVOKED"}
    except Exception:
        # Durable run status is the operator-facing error; do not log private exception data.
        return {"status": "FAILED", "error_code": "REFRESH_FAILED"}


@shared_task
def schedule_holiday_calendar_refresh_task():
    return services.schedule_holiday_calendar_refresh()
