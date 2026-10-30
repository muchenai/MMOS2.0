"""Synthetic historical fixtures, never an alternate production payment command.

Old quotation and closure tests need pre-existing receipt facts. The public old
write endpoints are intentionally blocked; these helpers only arrange database
fixtures so those tests can continue to verify their original read/quote scope.
They do not establish successful authorization or idempotency of an old API.
"""

from django.utils import timezone

from modules.annotation.models.settlement import ReceiptAllocation, SettlementReceipt
from modules.annotation.use_cases.settlements import _hash, _receipt_write_result


def seed_receipt(actor, data):
    row = SettlementReceipt.objects.create(
        project_id=data["project_id"],
        received_on=data["received_on"],
        actor=actor,
        amount=data["amount"],
        reference=data["reference"],
        evidence_url=data.get("evidence_url", ""),
        idempotency_key=data["idempotency_key"],
        request_hash=_hash(data),
    )
    for line in data.get("allocations", []):
        ReceiptAllocation.objects.create(
            receipt=row,
            receivable_id=line["receivable_id"],
            amount=line["amount"],
            actor=actor,
        )
    row.refresh_from_db()
    return _receipt_write_result(actor, row)


def seed_allocation(actor, receipt_id, data):
    row = SettlementReceipt.objects.get(pk=receipt_id)
    for line in data["allocations"]:
        ReceiptAllocation.objects.create(
            receipt=row,
            receivable_id=line["receivable_id"],
            amount=line["amount"],
            actor=actor,
        )
    row.version += 1
    row.save(update_fields=["version"])
    return _receipt_write_result(actor, row)


def seed_reversed_receipt(actor, receipt_id, data):
    row = SettlementReceipt.objects.get(pk=receipt_id)
    row.status = "REVERSED"
    row.version += 1
    row.reason = data["reason"]
    row.reversal_evidence_url = data.get("evidence_url", "")
    row.reversed_by = actor
    row.reversed_at = timezone.now()
    row.save()
    return _receipt_write_result(actor, row)


def seed_reversed_allocation(actor, allocation_id, data):
    row = ReceiptAllocation.objects.get(pk=allocation_id)
    row.status = "REVERSED"
    row.version += 1
    row.reason = data["reason"]
    row.evidence_url = data.get("evidence_url", "")
    row.reversed_by = actor
    row.reversed_at = timezone.now()
    row.save()
    receipt = row.receipt
    receipt.version += 1
    receipt.save(update_fields=["version"])
    return _receipt_write_result(actor, receipt)
