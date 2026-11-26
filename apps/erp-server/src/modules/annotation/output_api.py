from datetime import date

from ninja import Router
from ninja.errors import HttpError

from erp_server.business import ERRORS

from . import services
from .metric_people import PersonScope
from .output_schemas import (
    MetricDataIssuePage,
    OutputConfigurationInput,
    OutputConfigurationOut,
    OutputFactPage,
    OutputFactProjectPage,
    OutputJobDetail,
    OutputJobOut,
    OutputJobPage,
    OutputMappingPreview,
    OutputMetricBasisInput,
    OutputNoticePage,
    OutputNoticeRead,
    OutputProjectDetail,
    OutputProjectOptions,
    OutputSourceOptions,
    OutputSourceOptionsInput,
    OutputSourcePage,
    OutputSummaryOut,
    OutputSyncInput,
    OutputSyncReview,
    OutputWorkspacePage,
    ProjectMetricsOut,
    ProjectPersonTypeIssuePage,
)

router = Router(tags=["project-output-sources"])


@router.patch(
    "/projects/{project_id}/output-config/metric-basis",
    response={200: OutputConfigurationOut, **ERRORS},
)
def update_output_metric_basis(request, project_id: int, payload: OutputMetricBasisInput):
    return services.update_output_metric_basis(request.auth, project_id, payload.model_dump())


@router.get(
    "/projects/{project_id}/metrics/data-issues", response={200: MetricDataIssuePage, **ERRORS}
)
def project_metric_data_issues(
    request,
    project_id: int,
    month: str = "",
    attendance_month: str = "",
    date_from: date | None = None,
    date_to: date | None = None,
    confirmation_status: str = "",
    offset: int = 0,
    limit: int = 20,
    person_scope: PersonScope = "all",
):
    return services.project_metric_data_issues(
        request.auth,
        project_id,
        month=month,
        attendance_month=attendance_month,
        date_from=date_from,
        date_to=date_to,
        confirmation_status=confirmation_status,
        offset=offset,
        limit=limit,
        person_scope=person_scope,
    )


@router.post(
    "/projects/{project_id}/output-config/source-options",
    response={200: OutputSourceOptions, **ERRORS},
)
def output_source_options(request, project_id: int, payload: OutputSourceOptionsInput):
    return services.output_source_options(request.auth, project_id, payload.url)


@router.get("/output-projects/{project_id}", response={200: OutputProjectDetail, **ERRORS})
def output_project_detail(request, project_id: int):
    return services.output_project_detail(request.auth, project_id)


@router.post("/projects/{project_id}/output-sync-requests", response={200: OutputJobOut, **ERRORS})
def request_output_sync(request, project_id: int, payload: OutputSyncInput):
    return services.request_output_sync(request.auth, project_id, payload.model_dump())


@router.post("/output-sync-requests/{request_id}/review", response={200: OutputJobOut, **ERRORS})
def review_output_sync(request, request_id: int, payload: OutputSyncReview):
    return services.review_output_sync(request.auth, request_id, payload.model_dump())


@router.get("/output-notices", response={200: OutputNoticePage, **ERRORS})
def output_notices(request, offset: int = 0, limit: int = 20):
    return services.output_notices(request.auth, dict(offset=offset, limit=limit))


@router.post("/output-notices/{notice_id}/read", response={200: OutputNoticeRead, **ERRORS})
def read_output_notice(request, notice_id: int):
    return services.read_output_notice(request.auth, notice_id)


@router.get(
    "/projects/{project_id}/output-config", response={200: OutputConfigurationOut, **ERRORS}
)
def get_output_config(request, project_id: int):
    return services.project_output_configuration(request.auth, project_id)


@router.put(
    "/projects/{project_id}/output-config", response={200: OutputConfigurationOut, **ERRORS}
)
def put_output_config(request, project_id: int, payload: OutputConfigurationInput):
    return services.save_output_source(request.auth, project_id, payload.model_dump())


@router.get("/output-sources", response={200: OutputSourcePage, **ERRORS})
def list_output_sources(
    request, search: str = "", state: str = "", offset: int = 0, limit: int = 20
):
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")
    return services.output_sources(
        request.auth, search=search, state=state, offset=offset, limit=limit
    )


@router.get("/output-sources/project-options", response={200: OutputProjectOptions, **ERRORS})
def output_project_options(request, search: str = ""):
    return services.output_source_project_options(request.auth, search=search)


@router.get("/output-projects", response={200: OutputFactProjectPage, **ERRORS})
def output_fact_projects(request, search: str = "", offset: int = 0, limit: int = 20):
    return services.output_projects(request.auth, dict(search=search, offset=offset, limit=limit))


@router.get("/projects/{project_id}/output-records", response={200: OutputFactPage, **ERRORS})
def output_records(
    request,
    project_id: int,
    offset: int = 0,
    limit: int = 20,
    date_from: date | None = None,
    date_to: date | None = None,
    confirmation_status: str = "",
    work_type: str = "",
    person_key: str = "",
    logical_source_id: str = "",
    person_scope: PersonScope | None = None,
):
    return services.output_records(
        request.auth,
        project_id,
        dict(
            offset=offset,
            limit=limit,
            date_from=date_from,
            date_to=date_to,
            confirmation_status=confirmation_status,
            work_type=work_type,
            person_key=person_key,
            logical_source_id=logical_source_id,
            person_scope=person_scope,
        ),
    )


@router.get(
    "/projects/{project_id}/output-people/{person_key}/records",
    response={200: OutputFactPage, **ERRORS},
)
def output_person_records(
    request,
    project_id: int,
    person_key: str,
    offset: int = 0,
    limit: int = 20,
    date_from: date | None = None,
    date_to: date | None = None,
    confirmation_status: str = "",
    work_type: str = "",
    logical_source_id: str = "",
):
    return services.output_person_records(
        request.auth,
        project_id,
        person_key,
        dict(
            offset=offset,
            limit=limit,
            date_from=date_from,
            date_to=date_to,
            confirmation_status=confirmation_status,
            work_type=work_type,
            logical_source_id=logical_source_id,
        ),
        request=request,
    )


@router.get("/projects/{project_id}/output-jobs", response={200: OutputJobPage, **ERRORS})
def output_jobs(request, project_id: int, offset: int = 0, limit: int = 20, status: str = ""):
    return services.output_jobs(
        request.auth, project_id, dict(offset=offset, limit=limit, status=status)
    )


@router.get("/output-jobs/{job_id}", response={200: OutputJobDetail, **ERRORS})
def output_job_detail(
    request, job_id: int, offset: int = 0, limit: int = 20, category: str = "", field: str = ""
):
    return services.output_job_detail(
        request.auth, job_id, dict(offset=offset, limit=limit, category=category, field=field)
    )


@router.get("/projects/{project_id}/output-summary", response={200: OutputSummaryOut, **ERRORS})
def output_summary(
    request, project_id: int, date_from: date | None = None, date_to: date | None = None
):
    return services.output_summary(
        request.auth, project_id, dict(date_from=date_from, date_to=date_to)
    )


@router.get("/output-workspace", response={200: OutputWorkspacePage, **ERRORS})
def output_workspace(
    request,
    date_from: date | None = None,
    date_to: date | None = None,
    project_id: int | None = None,
    search: str = "",
    source_status: str = "",
    sync_status: str = "",
    offset: int = 0,
    limit: int = 20,
):
    return services.output_workspace(
        request.auth,
        dict(
            date_from=date_from,
            date_to=date_to,
            project_id=project_id,
            search=search,
            source_status=source_status,
            sync_status=sync_status,
            offset=offset,
            limit=limit,
        ),
    )


@router.post(
    "/projects/{project_id}/output-config/preview", response={200: OutputMappingPreview, **ERRORS}
)
def preview_output_config(request, project_id: int, payload: OutputConfigurationInput):
    return services.preview_output_source(request.auth, project_id, payload.model_dump())


@router.get("/projects/{project_id}/metrics", response={200: ProjectMetricsOut, **ERRORS})
def project_metrics(
    request,
    project_id: int,
    month: str = "",
    attendance_month: str = "",
    date_from: date | None = None,
    date_to: date | None = None,
    confirmation_status: str = "",
    person_scope: PersonScope = "all",
):
    return services.project_metrics(
        request.auth,
        project_id,
        month=month,
        attendance_month=attendance_month,
        date_from=date_from,
        date_to=date_to,
        confirmation_status=confirmation_status,
        person_scope=person_scope,
    )


@router.get(
    "/projects/{project_id}/metrics/person-type-issues",
    response={200: ProjectPersonTypeIssuePage, **ERRORS},
)
def project_person_type_issues(
    request,
    project_id: int,
    month: str = "",
    attendance_month: str = "",
    date_from: date | None = None,
    date_to: date | None = None,
    confirmation_status: str = "",
    offset: int = 0,
    limit: int = 20,
):
    return services.project_person_type_issues(
        request.auth,
        project_id,
        month=month,
        attendance_month=attendance_month,
        date_from=date_from,
        date_to=date_to,
        confirmation_status=confirmation_status,
        offset=offset,
        limit=limit,
    )
