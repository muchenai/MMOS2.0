from datetime import date

from ninja import Router

from erp_server.business import ERRORS

from . import services
from .calendar_schemas import CalendarDayInput, CalendarDayOut, CalendarDaysOut

router = Router(tags=["company-calendar"])


@router.get("", response={200: CalendarDaysOut, **ERRORS})
def calendar_days(request, company_id: int, date_from: date, date_to: date):
    return services.list_calendar_days(
        request.auth, company_id=company_id, date_from=date_from, date_to=date_to
    )


@router.put("", response={200: CalendarDayOut, **ERRORS})
def save_calendar_day(request, payload: CalendarDayInput):
    return services.save_calendar_day(request.auth, **payload.model_dump())
