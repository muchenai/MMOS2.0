from typing import Literal

from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .attendance_month_schemas import (
    AttendanceDuplicateInput,
    AttendanceDuplicateOut,
    AttendanceDuplicatePage,
    AttendanceMonthCapabilities,
    AttendanceMonthEffectivePage,
    AttendanceMonthOptionPage,
    AttendanceMonthOut,
    AttendanceMonthPage,
    AttendanceMonthRoster,
    AttendanceMonthSummaryPage,
    AttendanceMonthTargetPage,
    AttendanceScopeInput,
    AttendanceScopeOut,
    AttendanceScopePage,
)
from .attendance_month_write_schemas import AttendanceMonthEnsureInput

router = Router(tags=["attendance-months"])


@router.get(
    "/attendance/months/capabilities", response={200: AttendanceMonthCapabilities, **ERRORS}
)
def attendance_month_capabilities(request):
    return services.attendance_month_capabilities(request.auth)


@router.get("/attendance/months/owners", response={200: AttendanceMonthOptionPage, **ERRORS})
def attendance_month_owners(request, month: str, offset: int = 0, limit: int = 100):
    return services.attendance_month_owners(
        request.auth, dict(month=month, offset=offset, limit=limit)
    )


@router.get("/attendance/months/targets", response={200: AttendanceMonthTargetPage, **ERRORS})
def attendance_month_targets(request, owner_pm_id: int, month: str):
    return services.attendance_month_targets(
        request.auth, dict(owner_pm_id=owner_pm_id, month=month)
    )


@router.get("/attendance/months/roster", response={200: AttendanceMonthRoster, **ERRORS})
def attendance_month_roster(
    request, owner_pm_id: int, month: str, target_type: str, target_id: int
):
    return services.attendance_month_roster(
        request.auth,
        dict(owner_pm_id=owner_pm_id, month=month, target_type=target_type, target_id=target_id),
    )


@router.get("/attendance/months/summary", response={200: AttendanceMonthSummaryPage, **ERRORS})
def attendance_month_summary(
    request, month: str, owner_pm_id: int | None = None, offset: int = 0, limit: int = 20
):
    return services.attendance_month_summary(
        request.auth, dict(month=month, owner_pm_id=owner_pm_id, offset=offset, limit=limit)
    )


@router.get("/attendance/months/duplicates", response={200: AttendanceDuplicatePage, **ERRORS})
def attendance_month_duplicates(request, month: str, offset: int = 0, limit: int = 20):
    return services.attendance_month_duplicates(
        request.auth, dict(month=month, offset=offset, limit=limit)
    )


@router.post(
    "/attendance/months/duplicates/reconcile", response={200: AttendanceDuplicateOut, **ERRORS}
)
def reconcile_attendance_duplicate(request, payload: AttendanceDuplicateInput):
    return services.reconcile_attendance_duplicate(request.auth, payload.model_dump())


@router.get("/attendance/months", response={200: AttendanceMonthPage, **ERRORS})
def attendance_months(
    request, owner_pm_id: int | None = None, month: str = "", offset: int = 0, limit: int = 20
):
    return services.attendance_months(
        request.auth, dict(owner_pm_id=owner_pm_id, month=month, offset=offset, limit=limit)
    )


@router.post(
    "/attendance/months",
    response={200: AttendanceMonthOut, **ERRORS},
    operation_id="modules_annotation_attendance_month_api_ensure_month",
    tags=["pm-month-attendance"],
)
def ensure_month(request, payload: AttendanceMonthEnsureInput):
    return services.ensure_attendance_month(request.auth, payload.model_dump())


@router.get("/attendance/months/{month_id}", response={200: AttendanceMonthOut, **ERRORS})
def attendance_month_detail(request, month_id: int):
    return services.attendance_month_detail(request.auth, month_id)


@router.get(
    "/attendance/months/{month_id}/effective",
    response={200: AttendanceMonthEffectivePage, **ERRORS},
)
def attendance_month_effective(
    request,
    month_id: int,
    offset: int = 0,
    limit: int = 20,
    search: str = "",
    target_type: Literal["", "PROJECT", "DEPARTMENT"] = "",
    target_id: PositiveId | None = None,
):
    return services.attendance_month_effective(
        request.auth,
        month_id,
        dict(
            offset=offset, limit=limit, search=search, target_type=target_type, target_id=target_id
        ),
    )


@router.get("/attendance/scopes/options", response={200: AttendanceMonthOptionPage, **ERRORS})
def attendance_scope_options(
    request, kind: str, search: str = "", offset: int = 0, limit: int = 20
):
    return services.attendance_scope_options(
        request.auth, dict(kind=kind, search=search, offset=offset, limit=limit)
    )


@router.get("/attendance/scopes", response={200: AttendanceScopePage, **ERRORS})
def attendance_scopes(request, owner_pm_id: int | None = None, offset: int = 0, limit: int = 20):
    return services.attendance_scopes(
        request.auth, dict(owner_pm_id=owner_pm_id, offset=offset, limit=limit)
    )


@router.post("/attendance/scopes", response={200: AttendanceScopeOut, **ERRORS})
def create_attendance_scope(request, payload: AttendanceScopeInput):
    return services.save_attendance_scope(request.auth, payload.model_dump())


@router.put("/attendance/scopes/{scope_id}", response={200: AttendanceScopeOut, **ERRORS})
def update_attendance_scope(request, scope_id: int, payload: AttendanceScopeInput):
    return services.save_attendance_scope(request.auth, payload.model_dump(), scope_id)


@router.get(
    "/attendance/months/{month_id}/effective-targets",
    response={200: AttendanceMonthTargetPage, **ERRORS},
)
def attendance_month_effective_targets(request, month_id: int):
    return services.attendance_month_effective_targets(request.auth, month_id)
