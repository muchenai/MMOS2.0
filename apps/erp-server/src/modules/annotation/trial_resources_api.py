from typing import Literal

from ninja import Router

from erp_server.business import ERRORS

from . import services
from .dto import (
    RecommendationRequestInput,
    RecommendationRequestOut,
    SecondmentRequestInput,
    SecondmentRequestOut,
    TrialResourcesOut,
)

router = Router(tags=["annotation-trial-resources"])


@router.get("trials/{trial_id}/resources", response={200: TrialResourcesOut, **ERRORS})
def trial_resources(request, trial_id: int, kind: Literal["recommendation", "secondment"]):
    return services.trial_resources(request.auth, trial_id, kind)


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
