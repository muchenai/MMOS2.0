from django.shortcuts import get_object_or_404

from ..models import TrialRecommendationRequest, TrialSecondmentRequest
from .trial_recommendations import apply_recommendation_result
from .trial_secondments import apply_secondment_result


def apply_external_recommendation_result(provider, external_request_id, result_key, payload):
    row = get_object_or_404(
        TrialRecommendationRequest,
        external_provider=provider,
        external_request_id=external_request_id,
    )
    return apply_recommendation_result(
        row.pk,
        {**payload, "result_key": result_key},
    )


def apply_external_secondment_result(provider, external_request_id, result_key, payload):
    row = get_object_or_404(
        TrialSecondmentRequest,
        external_provider=provider,
        external_request_id=external_request_id,
    )
    return apply_secondment_result(
        row.pk,
        {**payload, "result_key": result_key},
    )
