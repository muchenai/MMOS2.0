from typing import Annotated

from ninja import Query, Router
from pydantic import Field

from erp_server.business import ERRORS

from . import services
from .schemas import (
    AssignmentSubmissionOut,
    CompanyAssignmentHistoryPage,
    CompanyAssignmentInput,
    CompanyAssignmentOptions,
    CompanyAssignmentPreview,
    CompanyAssignmentSubmitInput,
    PeoplePage,
    PersonDetail,
    PersonInput,
    PersonnelChangeDetail,
    PersonnelChangeQuery,
    PersonnelChangesPage,
    PersonOut,
    PersonUpdateInput,
)
from .types import AssignmentCommand

router = Router(tags=["hr"])

from .recruitment_api import router as recruitment_router  # noqa: E402

router.add_router("/recruitment-requests", recruitment_router)


@router.get("people/{person_id}", response={200: PersonDetail, **ERRORS})
def person_detail(request, person_id: int):
    return services.person_detail(request.auth, person_id)


@router.get("personnel-changes", response={200: PersonnelChangesPage, **ERRORS})
def personnel_changes(request, query: Query[PersonnelChangeQuery]):
    return services.personnel_changes_page(request.auth, **query.model_dump())


@router.get("personnel-changes/{change_id}", response={200: PersonnelChangeDetail, **ERRORS})
def personnel_change_detail(request, change_id: int):
    return services.personnel_change_detail(request.auth, change_id)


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


@router.get("assignment-options", response={200: CompanyAssignmentOptions, **ERRORS})
def assignment_options(
    request,
    person_id: Annotated[int, Field(gt=0)],
    search: Annotated[str, Field(max_length=128)] = "",
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
):
    return services.assignment_options(request.auth, person_id, search=search, limit=limit)


@router.post(
    "people/{person_id}/assignments/preview", response={200: CompanyAssignmentPreview, **ERRORS}
)
def preview_assignment(request, person_id: int, payload: CompanyAssignmentInput):
    return services.preview_assignment(
        request.auth, person_id, AssignmentCommand(**payload.model_dump())
    )


@router.post("people/{person_id}/assignments", response={200: AssignmentSubmissionOut, **ERRORS})
def change_assignment(request, person_id: int, payload: CompanyAssignmentSubmitInput):
    return services.submit_assignment(
        request.auth,
        person_id,
        AssignmentCommand(**payload.model_dump(exclude={"preview_token"})),
        preview_token=payload.preview_token,
    )


@router.get(
    "people/{person_id}/assignments", response={200: CompanyAssignmentHistoryPage, **ERRORS}
)
def get_assignment_history(request, person_id: int):
    return services.assignment_history(request.auth, person_id)
