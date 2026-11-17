from datetime import date
from typing import Annotated, Literal

from django.core.exceptions import PermissionDenied
from ninja import Query, Router
from pydantic import Field

from erp_server.business import ERRORS
from modules.iam.services import business_permissions_enabled

from . import services
from .schemas import (
    AssignmentSubmissionOut,
    CompanyAssignmentHistoryPage,
    CompanyAssignmentInput,
    CompanyAssignmentOptions,
    CompanyAssignmentPreview,
    CompanyAssignmentSubmitInput,
    HistoricalPersonCheck,
    HistoricalPersonInput,
    HistoricalPersonPreview,
    HistoricalPersonResult,
    HistoricalPersonSubmit,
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
from .work_location_schemas import (
    OnboardingWorkLocationApplyInput,
    OnboardingWorkLocationInput,
    OnboardingWorkLocationOut,
)

router = Router(tags=["hr"])

from .recruitment_api import router as recruitment_router  # noqa: E402

router.add_router("/recruitment-requests", recruitment_router)


@router.get(
    "onboarding/{onboarding_id}/work-location", response={200: OnboardingWorkLocationOut, **ERRORS}
)
def onboarding_work_location(request, onboarding_id: int):
    return services.onboarding_work_location(request.auth, onboarding_id)


@router.put(
    "onboarding/{onboarding_id}/work-location", response={200: OnboardingWorkLocationOut, **ERRORS}
)
def save_onboarding_work_location(
    request, onboarding_id: int, payload: OnboardingWorkLocationInput
):
    return services.save_onboarding_work_location(request.auth, onboarding_id, payload.model_dump())


@router.post(
    "onboarding/{onboarding_id}/work-location/apply",
    response={200: OnboardingWorkLocationOut, **ERRORS},
)
def apply_onboarding_work_location(
    request, onboarding_id: int, payload: OnboardingWorkLocationApplyInput
):
    return services.apply_onboarding_work_location(
        request.auth, onboarding_id, payload.model_dump()
    )


@router.get(
    "people/{person_id}/onboarding-work-locations",
    response={200: list[OnboardingWorkLocationOut], **ERRORS},
)
def person_onboarding_work_locations(request, person_id: int):
    return services.person_onboarding_work_locations(request.auth, person_id)


@router.get("people/{person_id}", response={200: PersonDetail, **ERRORS})
def person_detail(request, person_id: int):
    return services.person_detail(request.auth, person_id)


@router.get("personnel-changes", response={200: PersonnelChangesPage, **ERRORS})
def personnel_changes(request, query: Query[PersonnelChangeQuery]):
    return services.personnel_changes_page(request.auth, **query.model_dump())


@router.get("personnel-changes/{change_id}", response={200: PersonnelChangeDetail, **ERRORS})
def personnel_change_detail(request, change_id: int):
    return services.personnel_change_detail(request.auth, change_id)


@router.get("people", response={200: PeoplePage, **ERRORS}, exclude_unset=True)
def people(
    request,
    search: str = "",
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
    employment_status: Literal["EMPLOYED", "LEAVING", "LEFT"] | None = None,
    probation_status: Literal["UNKNOWN", "PROBATION", "REGULAR"] | None = None,
    department_id: Annotated[int, Field(gt=0)] | None = None,
    position_id: Annotated[int, Field(gt=0)] | None = None,
    work_location_id: Annotated[int, Field(gt=0)] | None = None,
    employment_type: Annotated[str, Field(min_length=1, max_length=32)] | None = None,
    include_filter_options: bool = False,
    hire_from: date | None = None,
    hire_to: date | None = None,
):
    return services.people_page(
        request.auth,
        search=search,
        offset=offset,
        limit=limit,
        employment_status=employment_status,
        probation_status=probation_status,
        department_id=department_id,
        position_id=position_id,
        work_location_id=work_location_id,
        employment_type=employment_type,
        include_filter_options=include_filter_options,
        hire_from=hire_from,
        hire_to=hire_to,
    )


@router.get("historical-person-check", response={200: HistoricalPersonCheck, **ERRORS})
def historical_person_check(
    request, employee_no: Annotated[str, Field(pattern=r"^MCE[0-9]+$", max_length=64)]
):
    return services.historical_person_check(request.auth, employee_no)


@router.post("historical-people/preview", response={200: HistoricalPersonPreview, **ERRORS})
def preview_historical_person(request, payload: HistoricalPersonInput):
    return services.preview_historical_person(request.auth, payload)


@router.post("historical-people", response={200: HistoricalPersonResult, **ERRORS})
def apply_historical_person(request, payload: HistoricalPersonSubmit):
    return services.apply_historical_person(request.auth, payload)


@router.post("people", response={200: PersonOut, **ERRORS})
def create_person(request, payload: PersonInput):
    # 新版主库通过受控入职和历史补录流程建档。
    if business_permissions_enabled():
        raise PermissionDenied
    return services.save_person(request.auth, payload.model_dump())


@router.patch("people/{person_id}", response={200: PersonOut, **ERRORS})
def update_person(request, person_id: int, payload: PersonUpdateInput):
    if business_permissions_enabled():
        raise PermissionDenied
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
