"""Receipt cash attributable to one batch, independent of approval snapshots."""

from decimal import Decimal

from ..models import QuotationAdjustmentResolution
from ..models.settlement import ReceiptAllocation

ZERO = Decimal("0.00")


def cash_by_receipt(batch_id, allocations, resolutions):
    """Reconstruct cash attribution from allocations, reversals and actual outflows.

    Allocation reversal releases allocation capacity, not bank cash. A shared
    receipt's other batches retain their cash attribution after this batch refunds.
    The caller must additionally enforce the receipt's shared unallocated balance.
    """
    lineages = {}
    receipt_amounts = {}
    for line in allocations:
        if line["receivable__batch_id"] != batch_id or line["receipt__status"] != "POSTED":
            continue
        events = lineages.setdefault(line["receipt_id"], [])
        events.append((line["created_at"], 0, line["amount"]))
        if line["status"] == "REVERSED":
            events.append((line["reversed_at"] or line["created_at"], 1, -line["amount"]))
        receipt_amounts[line["receipt_id"]] = line["receipt__amount"]
    for item in resolutions:
        if item["adjustment__batch_id"] == batch_id and item["receipt_id"] in lineages:
            lineages[item["receipt_id"]].append((item["created_at"], 2, item["amount"]))
    result = {}
    for receipt_id, original_amount in receipt_amounts.items():
        cash = running = ZERO
        for _, kind, amount in sorted(lineages[receipt_id]):
            if kind == 2:
                cash = max(cash - amount, ZERO)
            else:
                running += amount
                if kind == 0:
                    # Reuse already attributed cash first. After an outflow,
                    # running can exceed cash: only this new allocation's amount
                    # may add attribution, never that entire historical gap.
                    additional = min(amount, max(running - cash, ZERO))
                    cash = min(cash + additional, original_amount)
        result[receipt_id] = cash
    return result


def current_cash_by_receipt(project_id, batch_id):
    """Read current allocation/outgoing facts while the caller holds project lock."""
    allocations = list(
        ReceiptAllocation.objects.filter(
            receipt__project_id=project_id, receivable__batch_id=batch_id
        ).values(
            "receipt_id",
            "receivable__batch_id",
            "amount",
            "status",
            "created_at",
            "reversed_at",
            "receipt__amount",
            "receipt__status",
        )
    )
    resolutions = list(
        QuotationAdjustmentResolution.objects.filter(
            adjustment__batch_id=batch_id, receipt__project_id=project_id
        ).values("receipt_id", "adjustment__batch_id", "amount", "created_at")
    )
    return cash_by_receipt(batch_id, allocations, resolutions)
