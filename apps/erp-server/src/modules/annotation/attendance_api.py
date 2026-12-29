from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .attendance_clock_schemas import (
    AttendanceTestClockInput,
    AttendanceTestClockResetInput,
    AttendanceTestClockStatus,
)
from .attendance_schemas import AttendanceEffectivePage, ProjectMemberAttendancePage
from .metric_people import PersonScope

router = Router(tags=["monthly-attendance"])


@router.get("/attendance/test-clock", response={200: AttendanceTestClockStatus, **ERRORS})
def attendance_test_clock_status(request):
    return services.attendance_test_clock_status(request.auth)


@router.put("/attendance/test-clock", response={200: AttendanceTestClockStatus, **ERRORS})
def set_attendance_test_clock(request, payload: AttendanceTestClockInput):
    return services.set_attendance_test_clock(request.auth, payload.model_dump())


@router.post("/attendance/test-clock/reset", response={200: AttendanceTestClockStatus, **ERRORS})
def reset_attendance_test_clock(request, payload: AttendanceTestClockResetInput):
    return services.reset_attendance_test_clock(request.auth, payload.model_dump())


@router.get(
    "/projects/{project_id}/member-attendance",
    response={200: ProjectMemberAttendancePage, **ERRORS},
)
def project_member_attendance(
    request, project_id: PositiveId, month: str, offset: int = 0, limit: int = 20
):
    return services.project_member_attendance(
        request.auth, project_id, month, offset=offset, limit=limit
    )


@router.get(
    "/attendance/projects/{project_id}/effective", response={200: AttendanceEffectivePage, **ERRORS}
)
def effective_attendance(
    request,
    project_id: int,
    month: str,
    offset: int = 0,
    limit: int = 20,
    person_key: str = "",
    role: str = "",
    person_scope: PersonScope | None = None,
):
    return services.effective_project_attendance(
        request.auth,
        project_id,
        month,
        dict(
            offset=offset, limit=limit, person_key=person_key, role=role, person_scope=person_scope
        ),
    )
