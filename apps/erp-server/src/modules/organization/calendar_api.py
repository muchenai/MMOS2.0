from datetime import date

from ninja import Router

from erp_server.business import ERRORS

from . import services
from .calendar_schemas import (
    CalendarAnnualApplyInput,
    CalendarAnnualApplyOut,
    CalendarAnnualPreviewInput,
    CalendarAnnualPreviewOut,
    CalendarDayInput,
    CalendarDayOut,
    CalendarDaysBatchInput,
    CalendarDaysBatchOut,
    CalendarDaysOut,
    CalendarStatutoryPaidInput,
    CalendarStatutoryPaidOut,
    CalendarSyncPolicyInput,
    CalendarSyncPolicyOut,
)

router = Router(tags=["company-calendar"])


@router.get("", response={200: CalendarDaysOut, **ERRORS})
def calendar_days(request, company_id: int, date_from: date, date_to: date):
    return services.list_calendar_days(
        request.auth, company_id=company_id, date_from=date_from, date_to=date_to
    )


@router.put("", response={200: CalendarDayOut, **ERRORS})
def save_calendar_day(request, payload: CalendarDayInput):
    return services.save_calendar_day(request.auth, **payload.model_dump())


@router.put("/batch", response={200: CalendarDaysBatchOut, **ERRORS})
def save_calendar_days_batch(request, payload: CalendarDaysBatchInput):
    return services.save_calendar_days_batch(request.auth, **payload.model_dump())


@router.post("/annual/preview", response={200: CalendarAnnualPreviewOut, **ERRORS})
def preview_holiday_calendar(request, payload: CalendarAnnualPreviewInput):
    return services.preview_holiday_calendar(request.auth, **payload.model_dump())


@router.post("/annual/apply", response={200: CalendarAnnualApplyOut, **ERRORS})
def apply_holiday_calendar(request, payload: CalendarAnnualApplyInput):
    return services.apply_holiday_calendar(request.auth, **payload.model_dump())


@router.get("/sync-policy", response={200: CalendarSyncPolicyOut, **ERRORS})
def calendar_sync_policy(request, company_id: int):
    return services.calendar_sync_policy(request.auth, company_id=company_id)


@router.put("/sync-policy", response={200: CalendarSyncPolicyOut, **ERRORS})
def save_calendar_sync_policy(request, payload: CalendarSyncPolicyInput):
    return services.save_calendar_sync_policy(request.auth, **payload.model_dump())


@router.get("/statutory-paid", response={200: CalendarStatutoryPaidOut, **ERRORS})
def get_statutory_paid_holidays(request, company_id: int, month: str):
    return services.get_statutory_paid_holidays(request.auth, company_id=company_id, month=month)


@router.put("/statutory-paid", response={200: CalendarStatutoryPaidOut, **ERRORS})
def save_statutory_paid_holidays(request, payload: CalendarStatutoryPaidInput):
    return services.save_statutory_paid_holidays(request.auth, **payload.model_dump())
