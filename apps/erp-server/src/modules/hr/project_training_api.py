"""Thin routes for the independent checkout identity and authorized HR actions."""

from datetime import date
from typing import Annotated
from uuid import UUID

from django.http import HttpResponseRedirect
from django.middleware.csrf import get_token
from ninja import Router
from ninja.errors import HttpError
from ninja.utils import check_csrf
from pydantic import Field

from erp_server.business import ERRORS, Error

from . import services
from .project_training_schemas import (
    ArrivalCandidatePage,
    CheckoutResolveInput,
    PersonalTrainingCheckout,
    ProjectCandidatePage,
    ProjectTrainingAssessment,
    ProjectTrainingDetail,
    ProjectTrainingOut,
    TrainingCheckoutInput,
    TrainingCheckoutPage,
    TrainingCheckoutRow,
    TrainingCheckoutSession,
    TrainingPolicy,
    TrainingPolicyInput,
    TrainingPolicyListOut,
)

router = Router(tags=["project-training"])


@router.get(
    "training-checkout/session", auth=None, response={200: TrainingCheckoutSession, **ERRORS}
)
def training_checkout_session(request):
    get_token(request)
    return services.training_checkout_session(request)


@router.get("training-checkout/oauth/start", auth=None, response={503: Error, **ERRORS})
def training_checkout_oauth_start(request):
    return HttpResponseRedirect(services.start_checkout_oauth(request))


@router.get("training-checkout/oauth/callback", auth=None, response={503: Error, **ERRORS})
def training_checkout_oauth_callback(request, state: str = "", code: str = "", error: str = ""):
    try:
        path = services.complete_checkout_oauth(request, state=state, code=code, error=error)
    except HttpError:
        path = "/training-checkout?error=authorization_failed"
    return HttpResponseRedirect(path)


@router.post("training-checkout", auth=None, response={200: PersonalTrainingCheckout, **ERRORS})
def submit_training_checkout(request, payload: TrainingCheckoutInput):
    if check_csrf(request):
        raise HttpError(403, "签退会话校验失败，请刷新后重试")
    return services.submit_personal_training_checkout(request, **payload.model_dump())


@router.put("training-checkout", auth=None, response={200: PersonalTrainingCheckout, **ERRORS})
def update_training_checkout(request, payload: TrainingCheckoutInput):
    if check_csrf(request):
        raise HttpError(403, "签退会话校验失败，请刷新后重试")
    return services.update_personal_training_checkout(request, **payload.model_dump())


@router.post(
    "training-checkout/reset", auth=None, response={200: TrainingCheckoutSession, **ERRORS}
)
def reset_training_checkout_session(request):
    if check_csrf(request):
        raise HttpError(403, "签退会话校验失败，请刷新后重试")
    return services.reset_personal_training_checkout_session(request)


@router.get("training-checkouts", response={200: TrainingCheckoutPage, **ERRORS})
def training_checkouts(
    request,
    page: Annotated[int, Field(ge=1)] = 1,
    page_size: Annotated[int, Field(ge=1, le=100)] = 20,
    q: str = "",
    submitted_from: date | None = None,
    submitted_to: date | None = None,
    intention: str = "",
    match_state: str = "",
    project: str = "",
    training_location: str = "",
):
    return services.training_checkout_page(
        request.auth,
        page=page,
        page_size=page_size,
        q=q,
        submitted_from=submitted_from,
        submitted_to=submitted_to,
        intention=intention,
        match_state=match_state,
        project=project,
        training_location=training_location,
    )


@router.post(
    "training-checkouts/{checkout_id}/resolve", response={200: TrainingCheckoutRow, **ERRORS}
)
def resolve_training_checkout(request, checkout_id: UUID, payload: CheckoutResolveInput):
    return services.resolve_training_checkout(request.auth, checkout_id, **payload.model_dump())


@router.get("candidate-arrivals", response={200: ArrivalCandidatePage, **ERRORS})
def candidate_arrivals(
    request,
    day: date | None = None,
    unsigned: bool = False,
    q: str = "",
    project: str = "",
    recruiter: str = "",
    first_day_status: str = "",
):
    return services.arrival_candidate_page(
        request.auth,
        day=day,
        unsigned=unsigned,
        q=q,
        project=project,
        recruiter=recruiter,
        first_day_status=first_day_status,
    )


@router.get("project-training-policies", response={200: TrainingPolicyListOut, **ERRORS})
def training_policies(request, search: str = ""):
    return services.training_policies(request.auth, search=search)


@router.get("project-training-policies/{project_id}", response={200: TrainingPolicy, **ERRORS})
def training_policy(request, project_id: int):
    return services.training_policy(request.auth, project_id)


@router.put("project-training-policies/{project_id}", response={200: TrainingPolicy, **ERRORS})
def save_training_policy(request, project_id: int, payload: TrainingPolicyInput):
    return services.save_training_policy(request.auth, project_id, **payload.model_dump())


@router.post(
    "candidates/{candidate_id}/project-assessment", response={200: ProjectTrainingOut, **ERRORS}
)
def assess_project_training(request, candidate_id: int, payload: ProjectTrainingAssessment):
    return services.assess_project_training(request.auth, candidate_id, **payload.model_dump())


@router.get(
    "candidates/{candidate_id}/project-training", response={200: ProjectTrainingDetail, **ERRORS}
)
def project_training_detail(request, candidate_id: int):
    return services.project_training_detail(request.auth, candidate_id)


@router.post(
    "candidates/{candidate_id}/training-calendar/retry",
    response={200: ProjectTrainingOut, **ERRORS},
)
def repair_training_schedule(request, candidate_id: int):
    return services.repair_training_schedule(request.auth, candidate_id)


@router.post(
    "candidates/{candidate_id}/training-writeback/retry",
    response={200: ProjectTrainingOut | None, **ERRORS},
)
def retry_training_writeback(request, candidate_id: int):
    return services.retry_training_writeback(request.auth, candidate_id)


@router.get(
    "projects/{project_id}/candidates",
    response={200: ProjectCandidatePage, **ERRORS},
    operation_id="projectCandidates",
)
def project_candidates(
    request,
    project_id: int,
    q: str = "",
    status: str = "",
    page: Annotated[int, Field(ge=1)] = 1,
    page_size: Annotated[int, Field(ge=1, le=100)] = 20,
):
    return services.project_candidates(
        request.auth, project_id, q=q, status=status, page=page, page_size=page_size
    )
