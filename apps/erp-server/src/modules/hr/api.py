from typing import Annotated

from ninja import Router
from pydantic import Field

from erp_server.business import ERRORS

from . import services
from .schemas import PeoplePage, PersonInput, PersonOut

router = Router(tags=["hr"])


@router.get("people", response={200: PeoplePage, **ERRORS})
def people(
    request,
    search: str = "",
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
):
    return services.people_page(request.auth, search=search, offset=offset, limit=limit)


@router.post("people", response={200: PersonOut, **ERRORS})
def create_person(request, payload: PersonInput):
    return services.save_person(request.auth, payload.model_dump())


@router.patch("people/{person_id}", response={200: PersonOut, **ERRORS})
def update_person(request, person_id: int, payload: PersonInput):
    return services.save_person(request.auth, payload.model_dump(), person_id=person_id)
