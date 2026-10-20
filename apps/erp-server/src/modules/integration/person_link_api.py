"""Manual verified identity linking; every operation uses the Session actor."""

from ninja import Query, Router, Status

from erp_server.business import ERRORS, Error

from . import services
from .dto.person_link_http import (
    PersonLinkBatchOut,
    PersonLinkConfirmInput,
    PersonLinkHistoryOut,
    PersonLinkItemsOut,
    PersonLinkPageQuery,
    PersonLinkPeopleOut,
    PersonLinkPeopleQuery,
    PersonLinkPersonOut,
    PersonLinkPreviewInput,
)

router = Router()


@router.get("people", response={200: PersonLinkPeopleOut, **ERRORS})
def person_link_people(request, query: Query[PersonLinkPeopleQuery]):
    return services.person_link_people(request.auth, **query.model_dump())


@router.get("people/{person_id}/history", response={200: PersonLinkHistoryOut, **ERRORS})
def person_link_history(request, person_id: int, query: Query[PersonLinkPageQuery]):
    return services.person_link_history(request.auth, person_id, **query.model_dump())


@router.get("people/{person_id}", response={200: PersonLinkPersonOut, **ERRORS})
def person_link_status(request, person_id: int):
    return services.person_link_status(request.auth, person_id)


@router.post("previews", response={202: PersonLinkBatchOut, 400: Error, **ERRORS})
def create_person_link_preview(request, payload: PersonLinkPreviewInput):
    return Status(202, services.create_person_link_preview(request.auth, **payload.model_dump()))


@router.get("previews/{batch_id}/items", response={200: PersonLinkItemsOut, **ERRORS})
def person_link_preview_items(request, batch_id: int, query: Query[PersonLinkPageQuery]):
    return services.person_link_preview_items(request.auth, batch_id, **query.model_dump())


@router.post(
    "previews/{batch_id}/confirm", response={202: PersonLinkBatchOut, 400: Error, **ERRORS}
)
def confirm_person_link_preview(request, batch_id: int, payload: PersonLinkConfirmInput):
    return Status(
        202, services.confirm_person_link_preview(request.auth, batch_id, **payload.model_dump())
    )


@router.get("previews/{batch_id}", response={200: PersonLinkBatchOut, **ERRORS})
def person_link_preview_detail(request, batch_id: int):
    return services.person_link_preview_detail(request.auth, batch_id)
