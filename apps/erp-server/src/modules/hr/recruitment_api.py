from datetime import date

from ninja import Router

from erp_server.business import ERRORS

from . import services
from .recruitment_schemas import (
    RecruitmentAssign,
    RecruitmentAssignmentBatch,
    RecruitmentOptions,
    RecruitmentReassign,
    RecruitmentRequestOut,
    RecruitmentRequestPage,
    RecruitmentResubmit,
    RecruitmentReview,
    RecruitmentSubmit,
)

router = Router(tags=["recruitment"])


@router.get(
    "/options",
    response={200: RecruitmentOptions, **ERRORS},
    operation_id="recruitmentRequestOptions",
)
def options(request, project_id: int | None = None, trial_id: int | None = None):
    return services.recruitment_request_options(
        request.auth, project_id=project_id, trial_id=trial_id
    )


@router.get(
    "", response={200: RecruitmentRequestPage, **ERRORS}, operation_id="recruitmentRequestList"
)
def list_requests(
    request,
    project_id: int | None = None,
    status: str = "",
    delivery_status: str = "",
    search: str = "",
    hr_person_id: int | None = None,
    submitted_from: date | None = None,
    submitted_to: date | None = None,
    offset: int = 0,
    limit: int = 50,
):
    return services.recruitment_requests_page(
        request.auth,
        project_id=project_id,
        status=status,
        delivery_status=delivery_status,
        search=search,
        hr_person_id=hr_person_id,
        submitted_from=submitted_from,
        submitted_to=submitted_to,
        offset=offset,
        limit=limit,
    )


@router.post(
    "", response={200: RecruitmentRequestOut, **ERRORS}, operation_id="recruitmentRequestCreate"
)
def create_request(request, payload: RecruitmentSubmit):
    return services.submit_recruitment_request(request.auth, payload.model_dump())


@router.post(
    "/assign",
    response={200: RecruitmentAssignmentBatch, **ERRORS},
    operation_id="recruitmentRequestAssign",
)
def assign(request, payload: RecruitmentAssign):
    return services.assign_recruitment_requests(request.auth, payload.model_dump())


@router.get(
    "/{request_id}",
    response={200: RecruitmentRequestOut, **ERRORS},
    operation_id="recruitmentRequestDetail",
)
def detail(request, request_id: int, project_id: int | None = None):
    return services.recruitment_request_detail(request.auth, request_id, project_id=project_id)


@router.post(
    "/{request_id}/resubmit",
    response={200: RecruitmentRequestOut, **ERRORS},
    operation_id="recruitmentRequestResubmit",
)
def resubmit(request, request_id: int, payload: RecruitmentResubmit):
    return services.resubmit_recruitment_request(request.auth, request_id, payload.model_dump())


@router.post(
    "/{request_id}/review",
    response={200: RecruitmentRequestOut, **ERRORS},
    operation_id="recruitmentRequestReview",
)
def review(request, request_id: int, payload: RecruitmentReview):
    return services.review_recruitment_request(request.auth, request_id, payload.model_dump())


@router.post(
    "/{request_id}/reassign",
    response={200: RecruitmentRequestOut, **ERRORS},
    operation_id="recruitmentRequestReassign",
)
def reassign(request, request_id: int, payload: RecruitmentReassign):
    return services.reassign_recruitment_request(request.auth, request_id, payload.model_dump())


@router.post(
    "/{request_id}/retry",
    response={200: RecruitmentRequestOut, **ERRORS},
    operation_id="recruitmentRequestRetry",
)
def retry(request, request_id: int, delivery_id: int | None = None):
    return services.retry_recruitment_request(request.auth, request_id, delivery_id=delivery_id)
