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
    from .acceptance_company import (
        CompanySubjectConflict,
        billing_company_values,
        require_billing_company,
        require_frozen_company,
        resolved_company_facts,
    )

    members = group_members(group)
    company = require_frozen_company(group)
    for member in members:
        member_company = require_frozen_company(member.batch, member.batch.project)
        if member_company.pk != company.pk:
            raise CompanySubjectConflict("验收组公司主体归属冲突，请先完成来源核对")
    for member in members:
        snapshot = member.snapshot
        request, _ = AcceptanceBillingRequest.objects.get_or_create(
            batch_id=member.batch_id,
            defaults={
                "project_id": snapshot["project_id"],
                "customer_id": company.customer_id,
                "pm_id": snapshot["pm_id"],
                "project_code": snapshot["project_code"],
                "project_name": snapshot["project_name"],
                "customer_name": snapshot["customer_name"],
                "company": company,
                "company_snapshot": resolved_company_facts(member.batch)[1],
                **billing_company_values(company),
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
        require_billing_company(request, expected_company=company)
    work, _ = ProjectWorkItem.objects.get_or_create(
        source_key=f"acceptance-group:{group.pk}:finance",
        defaults={
            "project_id": min(member.batch.project_id for member in members),
            "kind": "ACCEPTANCE_GROUP_FINANCE",
            "audience": "FINANCE",
            "title": f"验收合并开票 · 组 {group.pk}",
            "evidence": group_work_evidence(group),
        },
    )
    return work


def group_work_evidence(group, *, requests=None, confirmed=None):
    """The finance work item carries the invoice facts finance must act on.

    A single member group is simply the same-customer group with one entry, so the one
    acceptance case uses exactly this path instead of a parallel one.
    """
    from ..models.settlement import InvoiceAllocation
    from .acceptance_company import resolved_company_facts
    from .invoice_details import invoice_work_values

    if requests is None:
        requests = list(
            AcceptanceBillingRequest.objects.filter(batch__approval_group_member__group=group)
            .select_related("customer", "company")
            .order_by("batch_id")
        )
    if confirmed is None:
        confirmed = {
            line.batch_id: line
            for line in InvoiceAllocation.objects.filter(
                batch_id__in=[row.batch_id for row in requests], invoice__status="ISSUED"
            ).select_related("invoice")
        }
    group_company, group_snapshot = resolved_company_facts(group)
    subjects = {row.pk: resolved_company_facts(row) for row in requests}
    entries = [
        {
            **invoice_work_values(
                confirmed[row.batch_id].invoice if row.batch_id in confirmed else None
            ),
            "company_id": subjects[row.pk][0].pk if subjects[row.pk][0] else None,
            "company_snapshot": subjects[row.pk][1],
            "company_current_status": subjects[row.pk][0].status if subjects[row.pk][0] else None,
            "billing_request_id": row.pk,
            "batch_id": row.batch_id,
            "project_code": row.project_code,
            "project_name": row.project_name,
            "acceptance_no": row.acceptance_no,
            "amount": str(row.amount),
            "current_target_amount": str(
                row.current_target_amount if row.current_target_amount is not None else row.amount
            ),
            "customer_name": row.customer_name,
            "customer_full_name": confirmed.get(row.batch_id, row).customer_full_name,
            "taxpayer_id": confirmed.get(row.batch_id, row).taxpayer_id,
            "invoice_project_name": confirmed.get(row.batch_id, row).invoice_project_name,
            "tax_classification_code": confirmed.get(row.batch_id, row).tax_classification_code,
            "payment_terms_days": (
                confirmed[row.batch_id].invoice.company_snapshot.get("payment_terms_days")
                if row.batch_id in confirmed
                else subjects[row.pk][0].payment_terms_days
                if subjects[row.pk][0]
                else None
            ),
            "pm_name": row.pm_name,
            "status": row.status,
        }
        for row in requests
    ]
    return {
        "company_id": group_company.pk if group_company else None,
        "company_snapshot": group_snapshot,
        "approval_group_id": group.pk,
        "customer_id": group.customer_id,
        "total_amount": str(group.total_amount),
        "current_target_total_amount": str(
            sum(
                (
                    row.current_target_amount
                    if row.current_target_amount is not None
                    else row.amount
                    for row in requests
                ),
                Decimal("0.00"),
            )
        ),
        "member_count": len(entries),
        "members": entries,
    }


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
    except Exception as exc:
        from .acceptance_company import CompanySubjectConflict

        handoff.status = "FAILED"
        handoff.error_code = (
            "COMPANY_REVIEW_REQUIRED"
            if isinstance(exc, CompanySubjectConflict)
            else "HANDOFF_FAILED"
        )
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
            billing_error_code=handoff.error_code
        )
        logger.warning(
            "acceptance_group_delivery_failed group_id=%s code=%s", group.pk, handoff.error_code
        )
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

    from modules.iam.services import require_finance_fields, require_finance_workspace

    from .acceptance_billing import _complete_zero_request
    from .acceptance_groups import _read_acceptance_group_detail
    from .finance_projection import FinanceProjection, require_payload

    require_finance_workspace(actor)
    actor = _actor(actor)
    payload = validated(AcceptanceZeroComplete, data)
    group = get_object_or_404(AcceptanceApprovalGroup, pk=group_id)
    lock_group_projects(group)
    members = group_members(group)
    handoff = AcceptanceGroupHandoff.objects.select_for_update().get(group=group)
    locked_requests = {
        row.batch_id: row
        for row in AcceptanceBillingRequest.objects.select_for_update()
        .select_related("customer", "batch")
        .filter(batch_id__in=[member.batch_id for member in members])
        .order_by("pk")
    }
    # One fresh field context after mutation locks; project ownership comes from
    # the actual locked members, not a per-member lookup or request snapshot.
    context = require_finance_workspace(actor)
    require_group_access(actor, members, finance=True)
    require_group_access(actor, members, operation="annotation.create_settlement_invoice")
    owners = {member.batch.project.pm_id for member in members}
    require_payload(actor, "invoice", data, owners=owners, context=context)
    for owner in owners:
        require_finance_fields(
            actor, "invoice", ("amount",), action="view", owner_person_id=owner, context=context
        )
    requests = [locked_requests.get(member.batch_id) for member in members]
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
    for member, request in zip(members, requests, strict=True):
        if request.status != "COMPLETED":
            _complete_zero_request(
                actor, request, project=member.batch.project, reason=payload["reason"]
            )
    from .group_invoices import sync_group_invoice_work

    sync_group_invoice_work(group_id)
    value = _read_acceptance_group_detail(actor, group_id, finance=True)
    return FinanceProjection(actor, context=context, value=value).result("invoice", value)
