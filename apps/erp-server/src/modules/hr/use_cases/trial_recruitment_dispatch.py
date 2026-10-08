from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from ..models import RecruitmentDemand


@transaction.atomic
def prepare_trial_recruitment_dispatch(object_id):
    row = RecruitmentDemand.objects.select_for_update().get(
        pk=object_id,
        demand_type__in=[
            RecruitmentDemand.DemandType.TRIAL,
            RecruitmentDemand.DemandType.EXECUTION,
        ],
    )
    if row.dispatch_status not in {
        RecruitmentDemand.DispatchStatus.PENDING,
        RecruitmentDemand.DispatchStatus.FAILED,
    }:
        return None
    row.dispatch_status = RecruitmentDemand.DispatchStatus.SENDING
    row.attempt_count += 1
    row.error_code = ""
    row.save(update_fields=["dispatch_status", "attempt_count", "error_code", "updated_at"])
    return {
        "kind": "recruitment",
        "demand_type": row.demand_type,
        "object_id": row.pk,
        "idempotency_key": row.idempotency_key,
        "project_id": row.project_id,
        "trial_id": row.trial_id,
        "application_id": row.initiation_application_id,
        "headcount": row.headcount,
        "requirement_text": row.requirement_text,
    }


@transaction.atomic
def complete_trial_recruitment_dispatch(object_id, provider, external_request_id):
    row = RecruitmentDemand.objects.select_for_update().get(
        pk=object_id,
        demand_type__in=[
            RecruitmentDemand.DemandType.TRIAL,
            RecruitmentDemand.DemandType.EXECUTION,
        ],
    )
    if row.dispatch_status == RecruitmentDemand.DispatchStatus.SENT:
        return
    if row.dispatch_status != RecruitmentDemand.DispatchStatus.SENDING:
        raise HttpError(409, "试标招聘需求不在投递中")
    row.dispatch_status = RecruitmentDemand.DispatchStatus.SENT
    row.external_provider = provider
    row.external_request_id = external_request_id
    row.error_code = ""
    row.version += 1
    row.save()


@transaction.atomic
def fail_trial_recruitment_dispatch(object_id, error_code):
    row = RecruitmentDemand.objects.select_for_update().get(
        pk=object_id,
        demand_type__in=[
            RecruitmentDemand.DemandType.TRIAL,
            RecruitmentDemand.DemandType.EXECUTION,
        ],
    )
    if row.dispatch_status != RecruitmentDemand.DispatchStatus.SENDING:
        return
    row.dispatch_status = RecruitmentDemand.DispatchStatus.FAILED
    row.error_code = error_code[:64]
    row.last_error_at = timezone.now()
    row.version += 1
    row.save()


@transaction.atomic
def recoverable_trial_recruitment_dispatches(stale_before, limit):
    rows = list(
        RecruitmentDemand.objects.select_for_update(skip_locked=True)
        .filter(
            demand_type__in=[
                RecruitmentDemand.DemandType.TRIAL,
                RecruitmentDemand.DemandType.EXECUTION,
            ],
            dispatch_status__in=[
                RecruitmentDemand.DispatchStatus.PENDING,
                RecruitmentDemand.DispatchStatus.SENDING,
            ],
            updated_at__lte=stale_before,
        )
        .order_by("updated_at", "pk")[:limit]
    )
    recovered = []
    for row in rows:
        if row.dispatch_status == RecruitmentDemand.DispatchStatus.SENDING:
            row.dispatch_status = RecruitmentDemand.DispatchStatus.PENDING
            row.version += 1
            row.save(update_fields=["dispatch_status", "version", "updated_at"])
        recovered.append(("recruitment", row.pk))
    return recovered
