"""Durable, finite and idempotent delivery of immutable group approval facts."""

import logging
from datetime import timedelta
from decimal import Decimal

from modules.organization.services import lock_structure_mutation

from ..models import (
    AcceptanceBatch,
    AcceptanceBillingRequest,
    AcceptanceGroupHandoff,
    Project,
)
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
    from ninja.errors import HttpError

    raise HttpError(409, "历史审批交接已停用，请由 PMO 提交开票申请")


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
    # A delayed Celery message must never recreate retired finance instructions.
    return AcceptanceGroupHandoff.objects.filter(group_id=group_id, status="READY").exists()


def retry_acceptance_group_handoff(actor, group_id, data):
    from ninja.errors import HttpError

    _actor(actor)
    raise HttpError(409, "历史审批交接已停用，请由 PMO 提交开票申请")


def recover_acceptance_group_handoffs():
    return 0


def complete_zero_acceptance_group(actor, group_id, data):
    from ninja.errors import HttpError

    raise HttpError(409, "请通过 PMO 开票申请确认无需开票")
