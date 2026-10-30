"""Operating dashboard endpoint declarations; authorization stays in services."""

from datetime import date

from ninja import Router

from erp_server.business import ERRORS

from . import services
from .operating_dashboard_schemas import (
    OperatingComparisonOut,
    OperatingExplanationsOut,
    OperatingPeriodComparisonOut,
    OperatingSummaryOut,
    OperatingTrendOut,
)

router = Router(tags=["operating-dashboard"])


@router.get("/explanations", response={200: OperatingExplanationsOut, **ERRORS})
def explanations(
    request,
    kind: str = "week",
    selected_date: date | None = None,
    custom_end: date | None = None,
    project_ids: str | None = None,
    pm_id: int | None = None,
    category: str = "all",
    metric: str | None = None,
    offset: int = 0,
    limit: int = 20,
):
    return services.operating_explanations(
        request.auth,
        kind=kind,
        selected_date=selected_date,
        custom_end=custom_end,
        project_ids=project_ids,
        pm_id=pm_id,
        category=category,
        metric=metric,
        offset=offset,
        limit=limit,
    )


@router.get("/summary", response={200: OperatingSummaryOut, **ERRORS})
def summary(
    request,
    kind: str = "week",
    selected_date: date | None = None,
    custom_end: date | None = None,
    project_ids: str | None = None,
    pm_id: int | None = None,
):
    return services.operating_summary(
        request.auth,
        kind=kind,
        selected_date=selected_date,
        custom_end=custom_end,
        project_ids=project_ids,
        pm_id=pm_id,
    )


@router.get("/trend", response={200: OperatingTrendOut, **ERRORS})
def trend(
    request,
    kind: str = "month",
    selected_date: date | None = None,
    custom_end: date | None = None,
    project_ids: str | None = None,
    pm_id: int | None = None,
    granularity: str = "day",
):
    return services.operating_trend(
        request.auth,
        kind=kind,
        selected_date=selected_date,
        custom_end=custom_end,
        project_ids=project_ids,
        pm_id=pm_id,
        granularity=granularity,
    )


@router.get("/comparison", response={200: OperatingComparisonOut, **ERRORS})
def comparison(
    request,
    kind: str = "week",
    selected_date: date | None = None,
    custom_end: date | None = None,
    project_ids: str | None = None,
    pm_id: int | None = None,
    mode: str = "default",
    selected_project_ids: str | None = None,
):
    return services.operating_comparison(
        request.auth,
        kind=kind,
        selected_date=selected_date,
        custom_end=custom_end,
        project_ids=project_ids,
        pm_id=pm_id,
        mode=mode,
        selected_project_ids=selected_project_ids,
    )


@router.get("/comparison-periods", response={200: OperatingPeriodComparisonOut, **ERRORS})
def comparison_periods(
    request,
    kind: str = "week",
    selected_date: date | None = None,
    custom_end: date | None = None,
    project_ids: str | None = None,
    pm_id: int | None = None,
):
    return services.operating_comparison_periods(
        request.auth,
        kind=kind,
        selected_date=selected_date,
        custom_end=custom_end,
        project_ids=project_ids,
        pm_id=pm_id,
    )
