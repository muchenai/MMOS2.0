from datetime import date

from ninja import Schema


class CalendarDayInput(Schema):
    company_id: int
    day: date
    is_working_day: bool
    version: int | None = None


class CalendarDayOut(CalendarDayInput):
    id: int


class CalendarDaysOut(Schema):
    items: list[CalendarDayOut]
    missing_days: list[date]
