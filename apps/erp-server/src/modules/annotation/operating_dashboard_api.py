"""Operating dashboard endpoint declarations; authorization stays in services."""

from datetime import date
from typing import Literal

from ninja import Router

from erp_server.business import ERRORS

from . import services
from .operating_dashboard_schemas import (
    OperatingComparisonOut,
    OperatingDashboardOut,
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
    group_ids: str | None = None,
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
        group_ids=group_ids,
        category=category,
        metric=metric,
        offset=offset,
        limit=limit,
    )


@router.get("/summary", response={200: OperatingSummaryOut, **ERRORS})
def summary(
    request,
    include_actual: bool = False,
    kind: str = "week",
    selected_date: date | None = None,
    custom_end: date | None = None,
    project_ids: str | None = None,
    pm_id: int | None = None,
    group_ids: str | None = None,
):
    return services.operating_summary(
        request.auth,
        include_actual=include_actual,
        kind=kind,
        selected_date=selected_date,
        custom_end=custom_end,
        project_ids=project_ids,
        pm_id=pm_id,
        group_ids=group_ids,
    )


@router.get("/trend", response={200: OperatingTrendOut, **ERRORS})
def trend(
    request,
    kind: str = "month",
    selected_date: date | None = None,
    custom_end: date | None = None,
    project_ids: str | None = None,
    pm_id: int | None = None,
    group_ids: str | None = None,
    granularity: str = "day",
):
    return services.operating_trend(
        request.auth,
        kind=kind,
        selected_date=selected_date,
        custom_end=custom_end,
        project_ids=project_ids,
        pm_id=pm_id,
        group_ids=group_ids,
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
    group_ids: str | None = None,
    mode: str = "default",
    selected_project_ids: str | None = None,
    metric: Literal["amount", "margin"] = "amount",
):
    return services.operating_comparison(
        request.auth,
        kind=kind,
        selected_date=selected_date,
        custom_end=custom_end,
        project_ids=project_ids,
        pm_id=pm_id,
        group_ids=group_ids,
        mode=mode,
        selected_project_ids=selected_project_ids,
        metric=metric,
    )


@router.get("/comparison-periods", response={200: OperatingPeriodComparisonOut, **ERRORS})
def comparison_periods(
    request,
    kind: str = "week",
    selected_date: date | None = None,
    custom_end: date | None = None,
    project_ids: str | None = None,
    pm_id: int | None = None,
    group_ids: str | None = None,
):
    return services.operating_comparison_periods(
        request.auth,
        kind=kind,
        selected_date=selected_date,
        custom_end=custom_end,
        project_ids=project_ids,
        pm_id=pm_id,
        group_ids=group_ids,
    )


@router.get("/dashboard/read", response={200: OperatingDashboardOut, **ERRORS})
def dashboard_read(
    request,
    include_actual: bool = False,
    kind: str = "week",
    selected_date: date | None = None,
    custom_end: date | None = None,
    project_ids: str | None = None,
    pm_id: int | None = None,
    group_ids: str | None = None,
    trend_project_ids: str | None = None,
    include_trend: bool = True,
    granularity: str = "day",
    mode: str = "default",
    selected_project_ids: str | None = None,
    margin_mode: str = "default",
    margin_selected_project_ids: str | None = None,
):
    return services.operating_dashboard_read(
        request.auth,
        include_actual=include_actual,
        kind=kind,
        selected_date=selected_date,
        custom_end=custom_end,
        project_ids=project_ids,
        pm_id=pm_id,
        group_ids=group_ids,
        trend_project_ids=trend_project_ids,
        include_trend=include_trend,
        granularity=granularity,
        mode=mode,
        selected_project_ids=selected_project_ids,
        margin_mode=margin_mode,
        margin_selected_project_ids=margin_selected_project_ids,
    )
