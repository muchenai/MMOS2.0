"""Permission-aware source labels are read projections, never saved cash facts."""

from contextlib import suppress

from django.core.exceptions import PermissionDenied

from modules.iam.services import user_display_names

from ...models.settlement import SettlementReceivable
from ..finance_projection import FinanceProjection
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
        projection = FinanceProjection(actor)
        cash = projection.access("cash")
        facts = {}
        for row in rows:
            invoice = projection.access("invoice", (row.project.pm_id,))
            receivable = projection.access("receivable", (row.project.pm_id,))
            facts[row.pk] = {
                "kind": "INVOICE",
                "label": row.invoice_allocation.invoice.invoice_no
                if invoice["invoice_no"]["read"] == "full" and cash["invoice_no"]["read"] == "full"
                else None,
                "detail_path": f"/invoices/{row.invoice_allocation.invoice_id}"
                if invoice["invoice_no"]["read"] == "full" and cash["invoice_no"]["read"] == "full"
                else None,
                "project_name": row.project.project_name
                if receivable["project_name"]["read"] == "full"
                else None,
                "project_code": row.project.project_code
                if invoice["project_code"]["read"] == "full"
                else None,
                "acceptance_no": row.batch.acceptance_no or ""
                if invoice["acceptance_no"]["read"] == "full"
                else None,
                "approval_type": "",
            }
        return facts
    except PermissionDenied:
        return {}


def enrich_cash_links(actor, entries):
    """Resolve all current/history targets once, after the cash read is authorized."""
    # Resolve names in one batch, including copied historical snapshots. Never
    # persist these labels or infer a Person from matching numeric IDs/usernames.
    snapshots = [
        snapshot
        for entry in entries
        for snapshot in [entry, *(revision["snapshot"] for revision in entry.get("history", []))]
    ]
    names = user_display_names(_positive_id(row.get("recorded_actor")) for row in snapshots)
    for row in snapshots:
        identity = _positive_id(row.get("recorded_actor"))
        row["recorded_actor_name"] = names.get(identity, "姓名未维护")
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
            access = FinanceProjection(actor).access("finance_approval")
            for facts in approval_facts.values():
                for key in ("project_name", "project_code", "approval_type"):
                    if access[key]["read"] != "full":
                        facts[key] = None
                if not all(
                    access[key]["read"] == "full"
                    for key in ("approval_type", "source_instance_code")
                ):
                    facts["label"] = facts["detail_path"] = None
    for line in allocations:
        receivable = _positive_id(line.get("receivable_id"))
        approval = _positive_id(line.get("finance_approval_id"))
        if receivable and not approval:
            line["business"] = invoice_facts.get(receivable)
        elif approval and not receivable:
            line["business"] = approval_facts.get(approval)
    return entries
