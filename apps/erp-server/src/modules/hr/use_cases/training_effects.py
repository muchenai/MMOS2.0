"""Durable, leased effects. A later assessment supersedes earlier source writes."""

from datetime import timedelta
from uuid import uuid4

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from modules.audit.services import record_business_operation

from ..models import Candidate, CandidateTrainingWriteback

ATTEMPTS = 4


def _enqueue(pk):
    from ..tasks import write_candidate_training_task

    transaction.on_commit(
        lambda: write_candidate_training_task.apply_async(args=[pk], retry=False), robust=True
    )


def queue_training_writeback(candidate, values):
    source = candidate.formal_source
    last = candidate.training_writebacks.order_by("-revision").first()
    # The newer revision cancels earlier retries, so it must carry unsent checkout facts.
    if (
        last
        and last.state != "succeeded"
        and last.source == source.source
        and last.record_id == source.record_id
    ):
        values = {**last.values, **values}
    entry = CandidateTrainingWriteback.objects.create(
        candidate=candidate,
        revision=last.revision + 1 if last else 1,
        source=source.source,
        record_id=source.record_id,
        values=values,
    )
    candidate.training_writebacks.filter(
        state__in=["pending", "blocked", "failed"], revision__lt=entry.revision
    ).update(state="superseded")
    _enqueue(entry.pk)
    return entry


def _runnable(now):
    return (
        Q(state__in=["pending", "blocked"], next_attempt_at__isnull=True)
        | Q(state__in=["pending", "blocked"], next_attempt_at__lte=now)
        | Q(state="running", lease_until__lte=now)
    )


@transaction.atomic
def _claim(pk):
    row = (
        CandidateTrainingWriteback.objects.select_for_update()
        .filter(pk=pk)
        .filter(_runnable(timezone.now()))
        .first()
    )
    if row is None:
        return None
    if CandidateTrainingWriteback.objects.filter(
        candidate_id=row.candidate_id, revision__gt=row.revision
    ).exists():
        row.state = "superseded"
        row.error_code = ""
        row.lease_token = row.lease_until = None
        row.save()
        record_business_operation(
            actor=None,
            action="project_training.writeback",
            object_type="candidate_training_writeback",
            object_id=row.pk,
            after={
                "candidate_id": row.candidate_id,
                "version": row.revision,
                "state": row.state,
                "error_code": row.error_code,
            },
        )
        return None
    if row.attempt_count >= ATTEMPTS:
        row.state = "failed"
        row.error_code = "training_attempts_exhausted"
        row.lease_token = row.lease_until = None
    else:
        row.state = "running"
        row.attempt_count += 1
        row.lease_token = uuid4()
        row.lease_until = timezone.now() + timedelta(minutes=3)
    row.save()
    return row if row.state == "running" else None


def write_candidate_training(pk):
    from modules.integration.services import write_candidate_training_source

    claimed = _claim(pk)
    if claimed is None:
        return
    # Execute the Feishu HTTP write outside any DB transaction/row lock; lease_token
    # and revision checks fence stale completions during the short commit transaction.
    write_error = None
    try:
        write_candidate_training_source(claimed.source, claimed.record_id, claimed.values)
    except ValueError as exc:
        write_error = exc
    with transaction.atomic():
        Candidate.objects.select_for_update().get(pk=claimed.candidate_id)
        row = CandidateTrainingWriteback.objects.select_for_update().get(pk=pk)
        if (
            row.lease_token != claimed.lease_token
            or row.lease_until is None
            or row.lease_until <= timezone.now()
        ):
            return
        if CandidateTrainingWriteback.objects.filter(
            candidate_id=row.candidate_id, revision__gt=row.revision
        ).exists():
            row.state = "superseded"
            row.error_code = ""
        elif write_error is not None:
            code = str(write_error)
            row.error_code = (
                code
                if code.startswith("training_") and code.replace("_", "").isalnum()
                else "training_source_unavailable"
            )
            blocked = row.error_code in {
                "training_write_disabled",
                "training_mapping_unavailable",
                "training_configuration_changed",
            }
            row.state = (
                "blocked" if blocked else "pending" if row.attempt_count < ATTEMPTS else "failed"
            )
            row.next_attempt_at = timezone.now() + timedelta(minutes=5 if blocked else 1)
            if blocked:
                row.attempt_count -= 1
        else:
            row.state = "succeeded"
            row.error_code = ""
            row.completed_at = timezone.now()
        row.lease_token = row.lease_until = None
        row.save()
        record_business_operation(
            actor=None,
            action="project_training.writeback",
            object_type="candidate_training_writeback",
            object_id=row.pk,
            after={
                "candidate_id": row.candidate_id,
                "version": row.revision,
                "state": row.state,
                "error_code": row.error_code,
            },
        )


def recover_training_effects():
    ids = list(
        CandidateTrainingWriteback.objects.filter(_runnable(timezone.now()))
        .order_by("pk")
        .values_list("pk", flat=True)[:100]
    )
    for pk in ids:
        _enqueue(pk)
    return len(ids)
