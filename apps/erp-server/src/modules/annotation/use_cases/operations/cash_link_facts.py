"""Permission-aware source labels are read projections, never saved cash facts."""

from contextlib import suppress

from django.core.exceptions import PermissionDenied

from ...models.settlement import SettlementReceivable
from ..group_invoices import group_invoice_rows
from ..project_read_authorization import ProjectReadAuthorization
from ..settlement_access import operation_rows


def _positive_id(value):
    return value if type(value) is int and value > 0 else None


def _allocations(entry):
    yield from entry["allocations"]
    for revision in entry.get("history", []):
        yield from revision["snapshot"]["allocations"]


def _receivable_facts(actor, identities):
    try:
        authorization = ProjectReadAuthorization(actor)
        invoices = group_invoice_rows(actor, authorization=authorization).values("pk")
        rows = operation_rows(
            actor,
            SettlementReceivable.objects.filter(
                pk__in=identities, invoice_allocation__invoice_id__in=invoices
            ),
            "annotation.view_settlement_receivable",
            "project__pm_id",
            authorization=authorization,
        ).select_related("project", "batch", "invoice_allocation__invoice")
        return {
            row.pk: {
                "kind": "INVOICE",
                "label": row.invoice_allocation.invoice.invoice_no,
                "detail_path": f"/invoices/{row.invoice_allocation.invoice_id}",
                "project_name": row.project.project_name,
                "project_code": row.project.project_code,
                "acceptance_no": row.batch.acceptance_no or "",
                "approval_type": "",
            }
            for row in rows
        }
    except PermissionDenied:
        return {}


def enrich_cash_links(actor, entries):
    """Resolve all current/history targets once, after the cash read is authorized."""
    allocations = [line for entry in entries for line in _allocations(entry)]
    receivables, approvals = set(), set()
    for line in allocations:
        receivable = _positive_id(line.get("receivable_id"))
        approval = _positive_id(line.get("finance_approval_id"))
        if receivable and not approval:
            receivables.add(receivable)
        elif approval and not receivable:
            approvals.add(approval)
        # Never trust a previously serialized label or infer a target from free text.
        line["business"] = None
    invoice_facts = _receivable_facts(actor, receivables) if receivables else {}
    approval_facts = {}
    if approvals:
        from modules.integration.services import finance_approval_link_facts

        with suppress(PermissionDenied):
            approval_facts = finance_approval_link_facts(actor, approvals)
    for line in allocations:
        receivable = _positive_id(line.get("receivable_id"))
        approval = _positive_id(line.get("finance_approval_id"))
        if receivable and not approval:
            line["business"] = invoice_facts.get(receivable)
        elif approval and not receivable:
            line["business"] = approval_facts.get(approval)
    return entries
