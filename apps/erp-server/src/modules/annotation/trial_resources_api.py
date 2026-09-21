from ninja import Router

from erp_server.business import ERRORS

from . import services
from .dto import (
    RecommendationRequestInput,
    RecommendationRequestOut,
    SecondmentRequestInput,
    SecondmentRequestOut,
    TrialRecruitmentInput,
    TrialRecruitmentOut,
)

router = Router(tags=["annotation-trial-resources"])


@router.post(
    "trials/{trial_id}/resource-recommendations",
    response={200: RecommendationRequestOut, **ERRORS},
)
def create_recommendation_request(request, trial_id: int, payload: RecommendationRequestInput):
    return services.create_recommendation_request(request.auth, trial_id, payload.model_dump())


@router.post(
    "trials/{trial_id}/secondment-requests",
    response={200: SecondmentRequestOut, **ERRORS},
)
def create_secondment_request(request, trial_id: int, payload: SecondmentRequestInput):
    return services.create_secondment_request(request.auth, trial_id, payload.model_dump())


@router.post(
    "trials/{trial_id}/recruitment-demands",
    response={200: TrialRecruitmentOut, **ERRORS},
)
def create_trial_recruitment_request(request, trial_id: int, payload: TrialRecruitmentInput):
    return services.create_trial_recruitment_request(request.auth, trial_id, payload.model_dump())
