"""Django Ninja boundary; all operations use annotation's public services."""

from datetime import date
from typing import Literal

from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .operating_dashboard_api import router as dashboard_router
from .operating_dashboard_schemas import OperatingWeeklyGroupsPage
from .operating_unsubmitted_api import router as unsubmitted_router
from .operations_schemas import (
    OperatingCapabilities,
    OperatingCommentUpdate,
    OperatingManagerPage,
    OperatingProjectPage,
    OperatingReportCreate,
    OperatingReportOut,
    OperatingReportPage,
    OperatingReportUpdate,
    OperatingWorkItemPage,
)
from .schemas import Limit, Offset

router = Router(tags=["operations"])


@router.get("/issues", response={200: OperatingWorkItemPage, **ERRORS})
def operating_issues(
    request,
    pm_id: PositiveId | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
    scope: Literal["mine", "supervision"] = "mine",
):
    return services.operating_issues(
        request.auth, pm_id=pm_id, offset=offset, limit=limit, scope=scope
    )


@router.get("/managers", response={200: OperatingManagerPage, **ERRORS})
def operating_managers(request):
    return {
        "items": [
            {"pm_id": row["pm_id"], "pm_name": row["pm__name"]}
            for row in services.operating_supervision_managers(request.auth)
        ]
    }


@router.get("/capabilities", response={200: OperatingCapabilities, **ERRORS})
def operating_capabilities(request):
    return services.operating_capabilities(request.auth)


@router.get("/projects", response={200: OperatingProjectPage, **ERRORS})
def operating_projects(
    request,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 100,
    start: date | None = None,
    end: date | None = None,
):
    return services.operating_projects(
        request.auth, search=search, offset=offset, limit=limit, start=start, end=end
    )


@router.get("/reports", response={200: OperatingReportPage, **ERRORS})
def operating_reports(
    request,
    project_id: PositiveId | None = None,
    pm_id: PositiveId | None = None,
    start: date | None = None,
    end: date | None = None,
    search: str = "",
    calculation_status: Literal["PENDING", "RUNNING", "SUCCEEDED", "FAILED"] | None = None,
    has_issues: bool = False,
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.operating_report_page(
        request.auth,
        project_id=project_id,
        pm_id=pm_id,
        start=start,
        end=end,
        search=search,
        calculation_status=calculation_status,
        has_issues=has_issues,
        offset=offset,
        limit=limit,
    )


@router.get("/reports/weekly-groups", response={200: OperatingWeeklyGroupsPage, **ERRORS})
def operating_weekly_groups(
    request,
    start: date | None = None,
    end: date | None = None,
    pm_id: PositiveId | None = None,
    project_ids: str | None = None,
    group_ids: str | None = None,
    offset: Offset = 0,
    limit: Limit = 12,
):
    return services.operating_weekly_groups(
        request.auth,
        start=start,
        end=end,
        pm_id=pm_id,
        project_ids=project_ids,
        group_ids=group_ids,
        offset=offset,
        limit=limit,
    )


@router.get("/reports/{report_id}", response={200: OperatingReportOut, **ERRORS})
def operating_report_detail(request, report_id: PositiveId):
    return services.operating_report_detail(request.auth, report_id)


@router.post("/reports", response={200: OperatingReportOut, **ERRORS})
def create_operating_report(request, payload: OperatingReportCreate):
    return services.create_operating_report(request.auth, payload.model_dump())


@router.patch("/reports/{report_id}", response={200: OperatingReportOut, **ERRORS})
def update_operating_report(request, report_id: PositiveId, payload: OperatingReportUpdate):
    return services.update_operating_report(
        request.auth, report_id, payload.model_dump(exclude_unset=True)
    )


@router.patch("/reports/{report_id}/comment", response={200: OperatingReportOut, **ERRORS})
def comment_operating_report(request, report_id: PositiveId, payload: OperatingCommentUpdate):
    return services.comment_operating_report(request.auth, report_id, payload.model_dump())


router.add_router("", dashboard_router)

router.add_router("", unsubmitted_router)
