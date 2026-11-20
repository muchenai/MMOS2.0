from ninja import Router

from erp_server.business import ERRORS

from . import services
from .attendance_batch_schemas import (
    AttendanceBatchConfirmInput,
    AttendanceBatchInput,
    AttendanceBatchOut,
    AttendanceBatchPage,
    AttendanceBatchPreviewInput,
    AttendanceBatchRowPage,
)
from .attendance_clock_schemas import (
    AttendanceTestClockInput,
    AttendanceTestClockResetInput,
    AttendanceTestClockStatus,
)
from .attendance_schemas import (
    AttendanceCapabilities,
    AttendanceDetail,
    AttendanceEffectivePage,
    AttendanceHistoryPage,
    AttendanceInput,
    AttendanceProjectPage,
    AttendanceReviewInput,
    AttendanceRosterOut,
    AttendanceRowEditInput,
    AttendanceRowPage,
    AttendanceSubmissionOut,
    AttendanceWorkspacePage,
)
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


@router.post("/attendance/batches", response={200: AttendanceBatchOut, **ERRORS})
def create_attendance_batch(request, payload: AttendanceBatchInput):
    return services.create_attendance_batch(request.auth, payload.model_dump())


@router.get("/attendance/batches", response={200: AttendanceBatchPage, **ERRORS})
def list_attendance_batches(request, offset: int = 0, limit: int = 20):
    return services.list_attendance_batches(request.auth, dict(offset=offset, limit=limit))


@router.get("/attendance/batches/{batch_id}", response={200: AttendanceBatchOut, **ERRORS})
def attendance_batch_detail(request, batch_id: int):
    return services.attendance_batch_detail(request.auth, batch_id)


@router.get("/attendance/batches/{batch_id}/rows", response={200: AttendanceBatchRowPage, **ERRORS})
def attendance_batch_rows(
    request,
    batch_id: int,
    project_id: int | None = None,
    offset: int = 0,
    limit: int = 20,
    errors_only: bool = False,
):
    return services.attendance_batch_rows(
        request.auth,
        batch_id,
        dict(
            project_id=project_id,
            offset=offset,
            limit=limit,
            errors_only=errors_only,
        ),
    )


@router.post("/attendance/batches/{batch_id}/preview", response={200: AttendanceBatchOut, **ERRORS})
def preview_attendance_batch(request, batch_id: int, payload: AttendanceBatchPreviewInput):
    return services.preview_attendance_batch(request.auth, batch_id, payload.model_dump())


@router.post("/attendance/batches/{batch_id}/confirm", response={200: AttendanceBatchOut, **ERRORS})
def confirm_attendance_batch(request, batch_id: int, payload: AttendanceBatchConfirmInput):
    return services.confirm_attendance_batch(request.auth, batch_id, payload.model_dump())


@router.get("/attendance/capabilities", response={200: AttendanceCapabilities, **ERRORS})
def attendance_capabilities(request):
    return services.monthly_attendance_capabilities(request.auth)


@router.get("/attendance/projects", response={200: AttendanceProjectPage, **ERRORS})
def attendance_projects(request, search: str = "", offset: int = 0, limit: int = 20):
    return services.monthly_attendance_projects(
        request.auth, dict(search=search, offset=offset, limit=limit)
    )


@router.get(
    "/attendance/projects/{project_id}/roster", response={200: AttendanceRosterOut, **ERRORS}
)
def attendance_roster(request, project_id: int, month: str = ""):
    return services.monthly_attendance_roster(request.auth, project_id, month or None)


@router.post("/attendance/submissions", response={200: AttendanceSubmissionOut, **ERRORS})
def submit_attendance(request, payload: AttendanceInput):
    return services.submit_monthly_attendance(request.auth, payload.model_dump())


@router.get("/attendance/submissions/{submission_id}", response={200: AttendanceDetail, **ERRORS})
def attendance_detail(request, submission_id: int):
    return services.monthly_attendance_detail(request.auth, submission_id)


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


@router.get(
    "/attendance/projects/{project_id}/history", response={200: AttendanceHistoryPage, **ERRORS}
)
def attendance_history(
    request, project_id: int, month: str, offset: int = 0, limit: int = 20, person_key: str = ""
):
    return services.monthly_attendance_history(
        request.auth, project_id, month, dict(offset=offset, limit=limit, person_key=person_key)
    )


@router.get(
    "/attendance/submissions/{submission_id}/rows", response={200: AttendanceRowPage, **ERRORS}
)
def attendance_rows(
    request, submission_id: int, offset: int = 0, limit: int = 20, errors_only: bool = False
):
    return services.monthly_attendance_rows(
        request.auth, submission_id, dict(offset=offset, limit=limit, errors_only=errors_only)
    )


@router.post("/attendance/rows/{row_id}/edit", response={200: AttendanceSubmissionOut, **ERRORS})
def edit_attendance_row(request, row_id: int, payload: AttendanceRowEditInput):
    return services.submit_attendance_row_edit(request.auth, row_id, payload.model_dump())


@router.post(
    "/attendance/submissions/{submission_id}/review",
    response={200: AttendanceSubmissionOut, **ERRORS},
)
def review_attendance(request, submission_id: int, payload: AttendanceReviewInput):
    return services.review_monthly_attendance(request.auth, submission_id, payload.model_dump())


@router.get(
    "/attendance/review-requests/{submission_id}/rows", response={200: AttendanceRowPage, **ERRORS}
)
def attendance_review_rows(
    request, submission_id: int, offset: int = 0, limit: int = 20, errors_only: bool = False
):
    return services.attendance_review_request_rows(
        request.auth, submission_id, dict(offset=offset, limit=limit, errors_only=errors_only)
    )


@router.get("/attendance/submissions", response={200: AttendanceWorkspacePage, **ERRORS})
def attendance_submissions(
    request,
    project_id: int | None = None,
    month: str = "",
    search: str = "",
    read_status: str = "",
    approval_status: str = "",
    effective_status: str = "",
    offset: int = 0,
    limit: int = 20,
):
    return services.monthly_attendance_submissions(
        request.auth,
        dict(
            project_id=project_id,
            month=month,
            search=search,
            read_status=read_status,
            approval_status=approval_status,
            effective_status=effective_status,
            offset=offset,
            limit=limit,
        ),
    )
