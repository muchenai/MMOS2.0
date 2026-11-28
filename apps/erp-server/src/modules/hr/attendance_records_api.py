from datetime import date, datetime
from typing import Annotated, Literal

from ninja import Router, Schema
from pydantic import Field

from erp_server.business import ERRORS
from modules.integration.dto.approval_display import ApprovalDisplayPage

from . import services
from .schemas import PersonAttendanceDay

router = Router(tags=["person-attendance"])


class AttendanceReadError(Schema):
    month: str
    error_code: str


class PersonDailyRecords(Schema):
    date_from: date
    date_to: date
    state: Literal["AVAILABLE", "NOT_CONNECTED", "FAILED"]
    read_at: datetime | None
    daily: list[PersonAttendanceDay]
    read_errors: list[AttendanceReadError]


@router.get(
    "people/{person_id}/attendance-approvals", response={200: ApprovalDisplayPage, **ERRORS}
)
def attendance_approval_records(
    request,
    person_id: int,
    kind: Literal["LEAVE", "OVERTIME"],
    date_from: date,
    date_to: date,
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=100)] = 20,
):
    return services.attendance_approval_records(
        request.auth,
        person_id,
        kind=kind,
        date_from=date_from,
        date_to=date_to,
        offset=offset,
        limit=limit,
    )


@router.get("people/{person_id}/attendance-days", response={200: PersonDailyRecords, **ERRORS})
def attendance_daily_records(request, person_id: int, date_from: date, date_to: date):
    return services.attendance_daily_records(
        request.auth, person_id, date_from=date_from, date_to=date_to
    )
