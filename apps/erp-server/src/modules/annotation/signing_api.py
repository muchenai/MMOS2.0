from typing import Literal

from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .schemas import Limit, Offset
from .signing_schemas import ProjectSigningOut, ProjectSigningTodoPage, ProjectSigningUpdate

router = Router()


@router.get("projects/{project_id}/signing", response={200: ProjectSigningOut, **ERRORS})
def project_signing(request, project_id: PositiveId):
    return services.project_signing(request.auth, project_id)


@router.put("projects/{project_id}/signing", response={200: ProjectSigningOut, **ERRORS})
def project_signing_update(request, project_id: PositiveId, payload: ProjectSigningUpdate):
    return services.update_project_signing(request.auth, project_id, payload.model_dump())


@router.get("project-signing-todos", response={200: ProjectSigningTodoPage, **ERRORS})
def project_signing_todos(
    request,
    status: Literal["OPEN", "DONE", "CANCELLED"] = "OPEN",
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 20,
):
    return services.signing_todos(
        request.auth, status=status, search=search, offset=offset, limit=limit
    )
