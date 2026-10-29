"""Read-only invoice facts; approval snapshots and cash facts retain separate owners."""

from decimal import Decimal

from django.db.models import DecimalField, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from ..models.settlement import InvoiceAllocation, ReceiptAllocation
from .settlement_access import operation_allowed

ZERO = Decimal("0.00")


def invoice_work_values(invoice=None):
    """Only a saved invoice supplies invoice-level facts; OCR has no source yet."""
    result = {"invoice_serial_number": "", "invoice_type": "", "ocr_remark": ""}
    for field in ("quantity", "unit_price", "tax_rate"):
        value = getattr(invoice, field, None)
        result[field] = str(value) if value is not None else None
    result["is_tax_inclusive"] = (
        invoice.is_tax_inclusive
        if invoice is not None and invoice.is_tax_inclusive_verified
        else None
    )
    if invoice is not None:
        result["invoice_serial_number"] = invoice.invoice_serial_number
        result["invoice_type"] = invoice.invoice_type
    return result


def invoice_detail_lines():
    paid = (
        ReceiptAllocation.objects.filter(
            receivable__invoice_allocation_id=OuterRef("pk"),
            status="POSTED",
            receipt__status="POSTED",
        )
        .order_by()
        .values("receivable__invoice_allocation_id")
        .annotate(total=Sum("amount"))
        .values("total")
    )
    money = DecimalField(max_digits=18, decimal_places=2)
    return (
        InvoiceAllocation.objects.select_related(
            "batch__project__parent",
            "batch__project__mentor_pm",
            "receivable",
            "batch__billing_request__source_event",
            "batch__approval_group_member",
        )
        .annotate(
            detail_received_amount=Coalesce(
                Subquery(paid, output_field=money),
                Value(ZERO),
                output_field=money,
            )
        )
        .order_by("pk")
    )


def _source(line):
    batch = line.batch
    member = getattr(batch, "approval_group_member", None)
    if member is not None:
        return member.snapshot
    request = getattr(batch, "billing_request", None)
    if request is not None:
        return request.source_event.after.get("billing_snapshot", {})
    return {}


def _line_facts(actor, line, authorization, *, invoice_status):
    batch = line.batch
    project = batch.project
    source = _source(line)
    billing = getattr(batch, "billing_request", None)
    receivable = getattr(line, "receivable", None)
    can_view = operation_allowed(
        actor,
        project,
        "annotation.view_settlement_receivable",
        authorization=authorization,
    )
    received = line.detail_received_amount if can_view and receivable is not None else None
    return {
        "id": line.pk,
        "batch_id": line.batch_id,
        "batch_title": batch.title,
        "project_id": project.pk,
        "project_code": source.get("project_code", project.project_code),
        "project_name": source.get("project_name", project.project_name),
        "amount": str(line.amount),
        "due_date": receivable.due_date if receivable else None,
        "receivable_id": receivable.pk if receivable else None,
        "customer_full_name": line.customer_full_name,
        "taxpayer_id": line.taxpayer_id,
        "invoice_project_name": line.invoice_project_name,
        "tax_classification_code": line.tax_classification_code,
        "acceptance_no": source.get("acceptance_no", billing.acceptance_no if billing else ""),
        "is_final": source.get("is_final", billing.is_final if billing else batch.is_final),
        "period_start": source.get("period_start", billing.period_start if billing else None),
        "period_end": source.get("period_end", billing.period_end if billing else None),
        "approved_at": source.get("approved_at", billing.approved_at if billing else None),
        "quantity_description": source.get("quantity_description", ""),
        "evidence_file_id": source.get(
            "evidence_file_id", billing.evidence_file_id if billing else None
        ),
        "acceptance_file_id": source.get("acceptance_file_id"),
        "acceptance_url": source.get("acceptance_url", ""),
        "ocr_remark": "",
        "pm_name": source.get("pm_name", billing.pm_name if billing else ""),
        "previous_pm_name": "",
        "mentor_pm_name": project.mentor_pm.name if project.mentor_pm_id else "",
        "parent_project_name": project.parent.project_name if project.parent_id else "",
        "project_started_on": project.started_on,
        "project_ended_on": project.ended_on,
        "received_amount": str(received) if received is not None else None,
        "outstanding_amount": str(line.amount - received)
        if received is not None and invoice_status == "ISSUED"
        else None,
    }


def invoice_read_facts(actor, invoice, lines, authorization, *, names=None):
    from modules.iam.services import user_display_names

    details = [
        _line_facts(actor, line, authorization, invoice_status=invoice.status) for line in lines
    ]
    can_view = bool(details) and all(line["received_amount"] is not None for line in details)
    received = (
        sum((Decimal(line["received_amount"]) for line in details), ZERO) if can_view else None
    )
    if names is None:
        names = user_display_names([invoice.confirmed_by_id])
    status = None
    if received is not None and invoice.status == "ISSUED":
        status = "UNPAID" if received == 0 else "PAID" if received >= invoice.amount else "PARTIAL"
    return {
        "allocations": details,
        "confirmed_by_name": names.get(invoice.confirmed_by_id, ""),
        "can_view_receipts": can_view,
        "received_amount": str(received) if received is not None else None,
        "outstanding_amount": str(invoice.amount - received)
        if received is not None and invoice.status == "ISSUED"
        else None,
        "receipt_status": status,
    }
