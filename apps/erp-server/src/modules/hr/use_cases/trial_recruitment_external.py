from django.shortcuts import get_object_or_404

from erp_server.business import PositiveId, StrictSchema, validated

from ..models import RecruitmentDemand
from .trial_recruitment import confirm_trial_recruitment_person


class ExternalRecruitmentPersonPayload(StrictSchema):
    person_id: PositiveId


def confirm_external_trial_recruitment_person(provider, external_request_id, result_key, payload):
    normalized = validated(ExternalRecruitmentPersonPayload, payload)
    row = get_object_or_404(
        RecruitmentDemand,
        demand_type__in=[
            RecruitmentDemand.DemandType.TRIAL,
            RecruitmentDemand.DemandType.EXECUTION,
        ],
        external_provider=provider,
        external_request_id=external_request_id,
    )
    return confirm_trial_recruitment_person(
        demand_id=row.pk,
        command={"person_id": normalized["person_id"], "result_key": result_key},
    )
