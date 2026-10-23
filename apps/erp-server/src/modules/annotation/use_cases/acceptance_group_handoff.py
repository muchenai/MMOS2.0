"""Durable, finite and idempotent delivery of immutable group approval facts."""

import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from erp_server.business import validated
from modules.organization.services import lock_structure_mutation

from ..acceptance_schemas import AcceptanceGroupRetry, AcceptanceZeroComplete
from ..models import (
    AcceptanceApprovalGroup,
    AcceptanceBatch,
    AcceptanceBillingRequest,
    AcceptanceGroupHandoff,
    AcceptanceGroupHandoffAttempt,
    Project,
    ProjectWorkItem,
)
from .acceptance_groups import acceptance_group_detail, group_members, require_group_access
from .acceptance_v2 import _actor

logger = logging.getLogger(__name__)
MAX_AUTOMATIC_ATTEMPTS = 5
RETRY_DELAY = timedelta(minutes=5)


def enqueue_group_handoff(group_id):
    try:
        from ..tasks import process_acceptance_group_handoff_task

        process_acceptance_group_handoff_task.delay(group_id)
    except Exception:
        logger.warning("acceptance_group_enqueue_failed group_id=%s", group_id)


def lock_group_projects(group):
    lock_structure_mutation()
    ids = sorted(set(group.members.values_list("batch__project_id", flat=True)))
    list(Project.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
    list(
        AcceptanceBatch.objects.select_for_update()
        .filter(approval_group_member__group=group)
        .order_by("pk")
    )


def materialize_group_handoff(group, handoff):
    members = group_members(group)
    for member in members:
        snapshot = member.snapshot
        AcceptanceBillingRequest.objects.get_or_create(
            batch_id=member.batch_id,
            defaults={
                "project_id": snapshot["project_id"],
                "customer_id": snapshot["customer_id"],
                "pm_id": snapshot["pm_id"],
                "project_code": snapshot["project_code"],
                "project_name": snapshot["project_name"],
                "customer_name": snapshot["customer_name"],
                "pm_name": snapshot["pm_name"],
                "acceptance_no": snapshot["acceptance_no"],
                "amount": member.amount,
                "is_final": snapshot["is_final"],
                "period_start": date.fromisoformat(snapshot["period_start"]),
                "period_end": date.fromisoformat(snapshot["period_end"]),
                "approved_at": datetime.fromisoformat(snapshot["approved_at"]),
                "evidence_file_id": snapshot["evidence_file_id"],
                "source_event_id": member.source_event_id,
                "created_by_id": group.approved_by_id,
            },
        )
    work, _ = ProjectWorkItem.objects.get_or_create(
        source_key=f"acceptance-group:{group.pk}:finance",
        defaults={
            "project_id": min(member.batch.project_id for member in members),
            "kind": "ACCEPTANCE_GROUP_FINANCE",
            "audience": "FINANCE",
            "title": f"验收合并开票 · 组 {group.pk}",
            "evidence": {"approval_group_id": group.pk},
        },
    )
    return work


def process_group_handoff(group_id, *, actor=None, idempotency_key=None):
    try:
        return _process_group_handoff(group_id, actor=actor, idempotency_key=idempotency_key)
    except Exception:
        # DB outages cannot erase the already committed PENDING row. The sweep repairs it.
        logger.warning("acceptance_group_handoff_failed group_id=%s code=HANDOFF_FAILED", group_id)
        return False


@transaction.atomic
def _process_group_handoff(group_id, *, actor=None, idempotency_key=None):
    group = get_object_or_404(AcceptanceApprovalGroup, pk=group_id)
    lock_group_projects(group)
    handoff = AcceptanceGroupHandoff.objects.select_for_update().get(group=group)
    if actor is not None:
        actor = _actor(actor)
        require_group_access(
            actor, group_members(group), operation="annotation.retry_acceptance_billing"
        )
    if handoff.status == "READY":
        return True
    if idempotency_key and handoff.history.filter(idempotency_key=idempotency_key).exists():
        return False
    now = timezone.now()
    if actor is None and (
        handoff.attempts >= MAX_AUTOMATIC_ATTEMPTS
        or (handoff.next_attempt_at and handoff.next_attempt_at > now)
    ):
        return False
    key = idempotency_key or uuid4().hex
    handoff.attempts += 1
    try:
        with transaction.atomic():
            work = materialize_group_handoff(group, handoff)
        handoff.finance_work_item = work
        handoff.status = "READY"
        handoff.error_code = ""
        handoff.next_attempt_at = None
        if handoff.exception_work_item_id:
            ProjectWorkItem.objects.filter(pk=handoff.exception_work_item_id).update(
                status="DONE", completed_at=now
            )
        AcceptanceBatch.objects.filter(approval_group_member__group=group).update(
            billing_error_code=""
        )
    except Exception:
        handoff.status = "FAILED"
        handoff.error_code = "HANDOFF_FAILED"
        handoff.next_attempt_at = (
            now + RETRY_DELAY if handoff.attempts < MAX_AUTOMATIC_ATTEMPTS else None
        )
        work, _ = ProjectWorkItem.objects.get_or_create(
            source_key=f"acceptance-group:{group.pk}:exception",
            defaults={
                "project_id": group.members.order_by("batch__project_id").first().batch.project_id,
                "kind": "ACCEPTANCE_GROUP_EXCEPTION",
                "audience": "PMO",
                "title": f"验收财务交接异常 · 组 {group.pk}",
                "evidence": {"approval_group_id": group.pk},
            },
        )
        handoff.exception_work_item = work
        AcceptanceBatch.objects.filter(approval_group_member__group=group).update(
            billing_error_code="HANDOFF_FAILED"
        )
        logger.warning("acceptance_group_delivery_failed group_id=%s code=HANDOFF_FAILED", group.pk)
    handoff.save()
    AcceptanceGroupHandoffAttempt.objects.create(
        handoff=handoff,
        actor=actor,
        idempotency_key=key,
        status=handoff.status,
        error_code=handoff.error_code,
    )
    return handoff.status == "READY"


def retry_acceptance_group_handoff(actor, group_id, data):
    actor = _actor(actor)
    payload = validated(AcceptanceGroupRetry, data)
    # Explicit user retries reauthorize under the locks; worker projection uses saved facts.
    _process_group_handoff(group_id, actor=actor, idempotency_key=payload["idempotency_key"])
    return acceptance_group_detail(actor, group_id)


def recover_acceptance_group_handoffs():
    rows = (
        AcceptanceGroupHandoff.objects.exclude(status="READY")
        .filter(attempts__lt=MAX_AUTOMATIC_ATTEMPTS)
        .filter(Q(next_attempt_at__isnull=True) | Q(next_attempt_at__lte=timezone.now()))
    )
    ids = list(rows.order_by("pk").values_list("group_id", flat=True)[:100])
    return sum(process_group_handoff(pk) for pk in ids)


@transaction.atomic
def complete_zero_acceptance_group(actor, group_id, data):
    from ninja.errors import HttpError

    from .acceptance_billing import _complete_zero_request

    actor = _actor(actor)
    payload = validated(AcceptanceZeroComplete, data)
    group = get_object_or_404(AcceptanceApprovalGroup, pk=group_id)
    lock_group_projects(group)
    members = group_members(group)
    require_group_access(actor, members, finance=True)
    require_group_access(actor, members, operation="annotation.create_settlement_invoice")
    handoff = AcceptanceGroupHandoff.objects.select_for_update().get(group=group)
    requests = [getattr(member.batch, "billing_request", None) for member in members]
    if handoff.status != "READY" or any(
        request is None
        or (
            request.current_target_amount
            if request.current_target_amount is not None
            else request.amount
        )
        != Decimal("0.00")
        for request in requests
    ):
        raise HttpError(409, "仅全组零金额事项可确认无需开票")
    for request in requests:
        if request.status != "COMPLETED":
            _complete_zero_request(actor, request.pk, payload)
    ProjectWorkItem.objects.filter(pk=handoff.finance_work_item_id).update(
        status="DONE", completed_at=timezone.now()
    )
    return acceptance_group_detail(actor, group_id, finance=True)
