from ninja import Router, Schema
from pydantic import Field

from erp_server.business import ERRORS, StrictSchema

from . import services
from .attendance_month_schemas import AttendanceMonthOut
from .attendance_month_write_schemas import (
    AttendanceMonthCancelOut,
    AttendanceMonthChangeOut,
    AttendanceMonthConfirmInput,
    AttendanceMonthCreateInput,
    AttendanceMonthEditInput,
    AttendanceMonthFillInput,
    AttendanceMonthHistoryOut,
    AttendanceMonthRetryInput,
    AttendanceMonthReviewInput,
    AttendanceMonthVersionInput,
)

router = Router(tags=["pm-month-attendance"])


class AttendanceMonthEnsureInput(StrictSchema):
    owner_pm_id: int = Field(gt=0)
    month: str = Field(pattern=r"^\d{4}-\d{2}$")


class AttendanceMonthChangePage(Schema):
    total: int
    items: list[AttendanceMonthHistoryOut]


@router.post("/attendance/months", response={200: AttendanceMonthOut, **ERRORS})
def ensure_month(request, payload: AttendanceMonthEnsureInput):
    return services.ensure_attendance_month(request.auth, payload.model_dump())


@router.get(
    "/attendance/months/{month_id}/changes", response={200: AttendanceMonthChangePage, **ERRORS}
)
def changes(request, month_id: int, offset: int = 0, limit: int = 20):
    return services.attendance_month_changes(
        request.auth, month_id, {"offset": offset, "limit": limit}
    )


@router.post("/attendance/month-changes", response={200: AttendanceMonthChangeOut, **ERRORS})
def create(request, payload: AttendanceMonthCreateInput):
    return services.create_attendance_month_change(request.auth, payload.model_dump())


@router.get(
    "/attendance/month-changes/{change_id}", response={200: AttendanceMonthChangeOut, **ERRORS}
)
def detail(request, change_id: int):
    return services.attendance_month_change_detail(request.auth, change_id)


@router.post(
    "/attendance/month-changes/{change_id}/preview",
    response={200: AttendanceMonthChangeOut, **ERRORS},
)
def preview(request, change_id: int, payload: AttendanceMonthVersionInput):
    return services.preview_attendance_month_change(request.auth, change_id, payload.model_dump())


@router.post(
    "/attendance/month-changes/{change_id}/confirm",
    response={200: AttendanceMonthChangeOut, **ERRORS},
)
def confirm(request, change_id: int, payload: AttendanceMonthConfirmInput):
    return services.confirm_attendance_month_change(request.auth, change_id, payload.model_dump())


@router.post(
    "/attendance/month-changes/{change_id}/retry",
    response={200: AttendanceMonthChangeOut, **ERRORS},
)
def retry(request, change_id: int, payload: AttendanceMonthRetryInput):
    return services.retry_attendance_month_change(request.auth, change_id, payload.model_dump())


@router.post(
    "/attendance/month-changes/{change_id}/review",
    response={200: AttendanceMonthChangeOut, **ERRORS},
)
def review(request, change_id: int, payload: AttendanceMonthReviewInput):
    return services.review_attendance_month_change(request.auth, change_id, payload.model_dump())


@router.post(
    "/attendance/months/{month_id}/fill", response={200: AttendanceMonthChangeOut, **ERRORS}
)
def fill(request, month_id: int, payload: AttendanceMonthFillInput):
    return services.fill_attendance_month(request.auth, month_id, payload.model_dump())


@router.post(
    "/attendance/month-effective/{effective_id}/edit",
    response={200: AttendanceMonthChangeOut, **ERRORS},
)
def edit(request, effective_id: int, payload: AttendanceMonthEditInput):
    return services.edit_attendance_month_effective(
        request.auth, effective_id, payload.model_dump()
    )


@router.post(
    "/attendance/month-changes/{change_id}/cancel",
    response={200: AttendanceMonthCancelOut, **ERRORS},
)
def cancel(request, change_id: int, payload: AttendanceMonthRetryInput):
    return services.cancel_attendance_month_change(request.auth, change_id, payload.model_dump())
