from django.db import transaction
from django.shortcuts import get_object_or_404

from erp_server.business import validated
from modules.hr import services as hr_services

from ..dto import TrialRecruitmentInput
from ..models import ProjectInitiationRequest
from .trial_resource_access import lock_active_trial, require_trial_resource_editor


@transaction.atomic
def create_trial_recruitment_request(actor, trial_id, data):
    require_trial_resource_editor(actor, "request_trial_recruitment")
    payload = validated(TrialRecruitmentInput, data)
    project, trial = lock_active_trial(actor, trial_id, "request_trial_recruitment")
    application = get_object_or_404(ProjectInitiationRequest, project=project)
    return hr_services.create_trial_recruitment(
        actor=actor,
        project_id=project.pk,
        trial_id=trial.pk,
        application_id=application.pk,
        command=payload,
    )
