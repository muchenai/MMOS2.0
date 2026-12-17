from datetime import datetime
from uuid import UUID

from django.http import HttpResponse
from ninja import Query, Router, Schema, Status
from pydantic import Field

from erp_server.business import ERRORS, StrictSchema

from . import services
from .dto.file_preview import FilePreviewInfo

router = Router(tags=["project-incentives"])


class ProjectIncentiveSourceOut(Schema):
    id: int
    company_id: int
    company_name: str = ""
    app_id: str
    tenant_key: str
    tenant_name: str = ""
    approval_code: str
    generation: int
    enabled: bool
    activated_at: datetime | None
    poll_cursor: datetime | None
    last_poll_at: datetime | None
    last_error: str
    live_verified: bool


class ProjectIncentiveSourceInput(StrictSchema):
    company_id: int = Field(gt=0)
    tenant_key: str = Field(min_length=1, max_length=128)
    activated_at: datetime


class ProjectIncentiveSourceUpdate(StrictSchema):
    generation: int = Field(gt=0)
    enabled: bool
    activated_at: datetime


class ProjectIncentiveCompanyOption(Schema):
    id: int
    name: str


class ProjectIncentiveTenantOption(Schema):
    tenant_key: str
    name: str = ""


class ProjectIncentiveSourceOptions(Schema):
    companies: list[ProjectIncentiveCompanyOption]
    tenant_keys: list[str]
    tenants: list[ProjectIncentiveTenantOption] = Field(default_factory=list)


@router.get("/options", response={200: ProjectIncentiveSourceOptions, **ERRORS})
def source_options(request):
    return services.project_incentive_source_options(request.auth)


class ProjectIncentiveJobOut(Schema):
    id: int
    source_id: int
    source_company_name: str = ""
    source_tenant_key: str = ""
    source_tenant_name: str = ""
    instance_code: str
    serial_number: str = ""
    source_project_name: str = ""
    state: str
    source_status: str
    attempt_count: int
    error_code: str
    updated_at: datetime


class ProjectIncentiveJobPage(Schema):
    items: list[ProjectIncentiveJobOut]
    total: int


class ProjectIncentiveJobQuery(StrictSchema):
    source_id: int | None = Field(default=None, gt=0)
    only_incomplete: bool = False
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class ProjectIncentiveRetryInput(StrictSchema):
    request_id: UUID


class ProjectIncentiveBackfillInput(StrictSchema):
    start_at: datetime
    end_at: datetime


class ProjectIncentiveBackfillOut(Schema):
    id: int
    source_id: int
    generation: int
    start_at: datetime
    end_at: datetime
    state: str
    error_code: str
    expires_at: datetime
    confirmed_at: datetime | None
    instance_count: int
    warning: str


@router.post(
    "/sources/{source_id}/backfills/preview", response={202: ProjectIncentiveBackfillOut, **ERRORS}
)
def backfill_preview(request, source_id: int, payload: ProjectIncentiveBackfillInput):
    return Status(
        202,
        services.create_project_incentive_backfill_preview(
            request.auth, source_id, payload.start_at, payload.end_at
        ),
    )


@router.get("/backfills/{preview_id}", response={200: ProjectIncentiveBackfillOut, **ERRORS})
def backfill_detail(request, preview_id: int):
    return services.project_incentive_backfill_preview(request.auth, preview_id)


@router.post(
    "/backfills/{preview_id}/confirm", response={202: ProjectIncentiveBackfillOut, **ERRORS}
)
def backfill_confirm(request, preview_id: int, payload: ProjectIncentiveRetryInput):
    return Status(
        202,
        services.confirm_project_incentive_backfill(request.auth, preview_id, payload.request_id),
    )


@router.get("/sources", response={200: list[ProjectIncentiveSourceOut], **ERRORS})
def sources(request):
    return services.project_incentive_sources(request.auth)


@router.post("/sources", response={201: ProjectIncentiveSourceOut, **ERRORS})
def create_source(request, payload: ProjectIncentiveSourceInput):
    return Status(201, services.create_project_incentive_source(request.auth, payload.model_dump()))


@router.patch("/sources/{source_id}", response={200: ProjectIncentiveSourceOut, **ERRORS})
def update_source(request, source_id: int, payload: ProjectIncentiveSourceUpdate):
    return services.update_project_incentive_source(request.auth, source_id, payload.model_dump())


@router.get("/jobs", response={200: ProjectIncentiveJobPage, **ERRORS})
def jobs(request, query: Query[ProjectIncentiveJobQuery]):
    return services.project_incentive_jobs(request.auth, **query.model_dump())


@router.post("/jobs/{job_id}/retry", response={202: ProjectIncentiveJobOut, **ERRORS})
def retry(request, job_id: int, payload: ProjectIncentiveRetryInput):
    return Status(
        202, services.retry_project_incentive_job(request.auth, job_id, payload.request_id)
    )


@router.get("/plans/{plan_id}/attachments/{attachment_id}", response={200: bytes, **ERRORS})
def attachment(request, plan_id: int, attachment_id: int):
    return services.project_incentive_attachment_download(request.auth, plan_id, attachment_id)


@router.get(
    "/plans/{plan_id}/attachments/{attachment_id}/info", response={200: FilePreviewInfo, **ERRORS}
)
def attachment_info(request, response: HttpResponse, plan_id: int, attachment_id: int):
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return services.project_incentive_attachment_info(request.auth, plan_id, attachment_id)


@router.get(
    "/plans/{plan_id}/attachments/{attachment_id}/preview",
    response=ERRORS,
    openapi_extra={
        "responses": {
            200: {
                "content": {
                    content_type: {"schema": {"type": "string", "format": "binary"}}
                    for content_type in ("image/png", "image/jpeg", "image/webp", "application/pdf")
                }
            }
        }
    },
)
def attachment_preview(request, plan_id: int, attachment_id: int):
    return services.project_incentive_attachment_download(
        request.auth, plan_id, attachment_id, preview=True
    )
