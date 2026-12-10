from typing import Literal

from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .schemas import Limit, Offset
from .startup_schemas import (
    ProjectStartupOut,
    ProjectWorkItemPage,
    StartupDocumentsInput,
    StartupLinkInput,
)

router = Router()


@router.get("projects/{project_id}/startup", response={200: ProjectStartupOut, **ERRORS})
def startup(request, project_id: PositiveId):
    return services.project_startup(request.auth, project_id)


@router.post("projects/{project_id}/startup/links", response={200: ProjectStartupOut, **ERRORS})
def submit_link(request, project_id: PositiveId, payload: StartupLinkInput):
    return services.submit_project_startup_link(request.auth, project_id, payload.model_dump())


@router.post("projects/{project_id}/startup/documents", response={200: ProjectStartupOut, **ERRORS})
def submit_documents(request, project_id: PositiveId, payload: StartupDocumentsInput):
    return services.submit_project_startup_documents(request.auth, project_id, payload.model_dump())


@router.post("projects/{project_id}/startup/retry", response={200: ProjectStartupOut, **ERRORS})
def retry_startup(request, project_id: PositiveId):
    return services.retry_project_startup(request.auth, project_id)


@router.get("project-work-items", response={200: ProjectWorkItemPage, **ERRORS})
def work_items(
    request,
    offset: Offset = 0,
    limit: Limit = 20,
    pending_startup: bool = False,
    category: Literal["ALL", "PROJECT", "PROJECT_PENDING", "INVOICE_PENDING"] = "ALL",
    search: str = "",
    kind: str = "",
    exclude_acceptance_task: bool = False,
):
    return services.project_work_items(
        request.auth,
        offset=offset,
        limit=limit,
        pending_startup=pending_startup,
        category=category,
        search=search,
        kind=kind,
        exclude_acceptance_task=exclude_acceptance_task,
    )
