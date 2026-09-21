from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from ..models import (
    RecommendationStatus,
    ResourceDispatchStatus,
    SecondmentStatus,
    TrialRecommendationRequest,
    TrialSecondmentRequest,
)


def _locked_dispatch_row(kind, object_id):
    if kind == "recommendation":
        return TrialRecommendationRequest.objects.select_for_update().get(pk=object_id)
    if kind == "secondment":
        return (
            TrialSecondmentRequest.objects.select_for_update()
            .select_related("person")
            .get(pk=object_id)
        )
    raise HttpError(422, "不支持的试标资源投递类型")


@transaction.atomic
def prepare_trial_resource_dispatch(kind, object_id):
    row = _locked_dispatch_row(kind, object_id)
    if row.dispatch_status not in {
        ResourceDispatchStatus.PENDING,
        ResourceDispatchStatus.FAILED,
    }:
        return None
    valid_statuses = (
        {RecommendationStatus.PENDING, RecommendationStatus.RUNNING}
        if kind == "recommendation"
        else {SecondmentStatus.PENDING}
    )
    if row.status not in valid_statuses:
        return None
    row.dispatch_status = ResourceDispatchStatus.SENDING
    row.attempt_count += 1
    row.error_code = ""
    row.save(update_fields=["dispatch_status", "attempt_count", "error_code", "updated_at"])
    payload = {
        "kind": kind,
        "object_id": row.pk,
        "idempotency_key": row.idempotency_key,
        "trial_id": row.trial_id,
    }
    if kind == "recommendation":
        payload["pool"] = row.pool
    else:
        payload.update(
            {
                "person_id": row.person_id,
                "employee_no": row.person.employee_no,
                "source_project_id": row.source_project_id,
            }
        )
    return payload


@transaction.atomic
def complete_trial_resource_dispatch(kind, object_id, provider, external_request_id):
    row = _locked_dispatch_row(kind, object_id)
    if row.dispatch_status == ResourceDispatchStatus.SENT:
        return
    if row.dispatch_status != ResourceDispatchStatus.SENDING:
        raise HttpError(409, "试标资源请求不在投递中")
    row.dispatch_status = ResourceDispatchStatus.SENT
    row.external_provider = provider
    row.external_request_id = external_request_id
    row.error_code = ""
    if kind == "recommendation" and row.status == RecommendationStatus.PENDING:
        row.status = RecommendationStatus.RUNNING
    row.version += 1
    row.save()


@transaction.atomic
def fail_trial_resource_dispatch(kind, object_id, error_code):
    row = _locked_dispatch_row(kind, object_id)
    if row.dispatch_status != ResourceDispatchStatus.SENDING:
        return
    row.dispatch_status = ResourceDispatchStatus.FAILED
    row.error_code = error_code[:64]
    row.last_error_at = timezone.now()
    row.version += 1
    row.save()


@transaction.atomic
def recoverable_trial_resource_dispatches(stale_before, limit):
    recovered = []
    for kind, model in (
        ("recommendation", TrialRecommendationRequest),
        ("secondment", TrialSecondmentRequest),
    ):
        remaining = limit - len(recovered)
        if remaining <= 0:
            break
        rows = list(
            model.objects.select_for_update(skip_locked=True)
            .filter(
                dispatch_status__in=[
                    ResourceDispatchStatus.PENDING,
                    ResourceDispatchStatus.SENDING,
                ],
                updated_at__lte=stale_before,
            )
            .order_by("updated_at", "pk")[:remaining]
        )
        for row in rows:
            if row.dispatch_status == ResourceDispatchStatus.SENDING:
                row.dispatch_status = ResourceDispatchStatus.PENDING
                row.version += 1
                row.save(update_fields=["dispatch_status", "version", "updated_at"])
            recovered.append((kind, row.pk))
    return recovered
