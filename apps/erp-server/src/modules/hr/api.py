from typing import Annotated

from ninja import Router
from pydantic import Field

from erp_server.business import ERRORS

from . import services
from .schemas import (
    AssignmentHistoryPage,
    AssignmentInput,
    AssignmentOptions,
    AssignmentOut,
    PeoplePage,
    PersonInput,
    PersonOut,
    PersonUpdateInput,
)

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
def update_person(request, person_id: int, payload: PersonUpdateInput):
    return services.save_person(
        request.auth, payload.model_dump(exclude_unset=True), person_id=person_id
    )


@router.get("assignment-options", response={200: AssignmentOptions, **ERRORS})
def assignment_options(request, organization_id: int | None = None):
    return services.assignment_options(request.auth, organization_id=organization_id)


@router.post("people/{person_id}/assignments", response={200: AssignmentOut, **ERRORS})
def change_assignment(request, person_id: int, payload: AssignmentInput):
    return services.change_primary_assignment(
        request.auth,
        person_id,
        payload.organization_id,
        payload.position_id,
        payload.manager_id,
        payload.reason,
    )


@router.get("people/{person_id}/assignments", response={200: AssignmentHistoryPage, **ERRORS})
def get_assignment_history(request, person_id: int):
    rows = services.assignment_history(request.auth, person_id)
    return {
        "items": [
            {
                **{key: value for key, value in row.items() if "__" not in key},
                "organization_name": row["organization__organization_name"],
                "position_name": row["position__position_name"],
                "manager_name": row["manager__name"],
            }
            for row in rows
        ]
    }
