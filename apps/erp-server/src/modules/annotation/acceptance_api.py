from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .acceptance_schemas import (
    AcceptanceAction,
    AcceptanceConfirm,
    AcceptanceCreate,
    AcceptanceOut,
    AcceptancePage,
    AcceptanceReview,
    AcceptanceUpdate,
    AcceptanceVoid,
)
from .models.acceptance import AcceptanceStatus
from .schemas import Limit, Offset

router = Router(tags=["annotation-acceptances"])


@router.get("acceptances", response={200: AcceptancePage, **ERRORS})
def acceptance_list(
    request,
    search: str = "",
    project_id: PositiveId | None = None,
    status: AcceptanceStatus | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.acceptance_list(
        request.auth,
        search=search,
        project_id=project_id,
        status=status,
        offset=offset,
        limit=limit,
    )


@router.get("acceptances/{acceptance_id}", response={200: AcceptanceOut, **ERRORS})
def acceptance_detail(request, acceptance_id: PositiveId):
    return services.acceptance_detail(request.auth, acceptance_id)


@router.post("acceptances", response={200: AcceptanceOut, **ERRORS})
def acceptance_create(request, payload: AcceptanceCreate):
    return services.acceptance_create(request.auth, payload.model_dump())


@router.patch("acceptances/{acceptance_id}", response={200: AcceptanceOut, **ERRORS})
def acceptance_update(request, acceptance_id: PositiveId, payload: AcceptanceUpdate):
    return services.acceptance_update(request.auth, acceptance_id, payload.model_dump())


@router.post("acceptances/{acceptance_id}/submit", response={200: AcceptanceOut, **ERRORS})
def acceptance_submit(request, acceptance_id: PositiveId, payload: AcceptanceAction):
    return services.acceptance_submit(request.auth, acceptance_id, payload.model_dump())


@router.post("acceptances/{acceptance_id}/review", response={200: AcceptanceOut, **ERRORS})
def acceptance_review(request, acceptance_id: PositiveId, payload: AcceptanceReview):
    return services.acceptance_review(request.auth, acceptance_id, payload.model_dump())


@router.post("acceptances/{acceptance_id}/confirm", response={200: AcceptanceOut, **ERRORS})
def acceptance_confirm(request, acceptance_id: PositiveId, payload: AcceptanceConfirm):
    return services.acceptance_confirm(request.auth, acceptance_id, payload.model_dump())


@router.post("acceptances/{acceptance_id}/void", response={200: AcceptanceOut, **ERRORS})
def acceptance_void(request, acceptance_id: PositiveId, payload: AcceptanceVoid):
    return services.acceptance_void(request.auth, acceptance_id, payload.model_dump())
