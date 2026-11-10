"""Scoped minimum candidates for invoice registration and receipt allocation."""

from django.db.models import DecimalField, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from ..models.acceptance import AcceptanceBatch
from ..models.settlement import InvoiceAllocation, ReceiptAllocation, SettlementReceivable
from .access import visible_projects
from .billing_closure import financial_status_filter
from .finance_projection import FinanceProjection, require_search
from .project_read_authorization import ProjectReadAuthorization
from .settlement_access import operation_rows
from .settlements import ZERO, _actor


def _project(actor, project_id, action, offset, limit):
    if project_id <= 0 or offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "项目、分页参数无效")
    authorization = ProjectReadAuthorization(actor)
    rows = operation_rows(
        actor,
        visible_projects(actor, authorization=authorization),
        "annotation." + action,
        "pm_id",
        authorization=authorization,
    )
    return get_object_or_404(rows, pk=project_id)


def _amount(query, group):
    money = DecimalField(max_digits=18, decimal_places=2)
    total = query.order_by().values(group).annotate(total=Sum("amount")).values("total")
    return Coalesce(Subquery(total, output_field=money), Value(ZERO), output_field=money)


def _sequence(text):
    # A PositiveIntegerField uses PostgreSQL's signed 32-bit integer range.
    if not text.isdecimal() or len(text) > 10:
        return None
    sequence = int(text)
    return sequence if sequence <= 2147483647 else None


def settlement_invoice_options(actor, *, project_id, search="", offset=0, limit=50):
    actor = _actor(actor)
    projection = FinanceProjection(actor)
    project = _project(actor, project_id, "create_settlement_invoice", offset, limit)
    projection.project_owners[project.pk] = project.pm_id
    if search.strip():
        require_search(
            actor, "invoice", ("batch_title",), project_id=project_id, context=projection.context
        )
    rows = AcceptanceBatch.objects.filter(
        financial_status_filter("project__"), project=project, status="ACCEPTED"
    )
    billed = InvoiceAllocation.objects.filter(batch_id=OuterRef("pk"), invoice__status="ISSUED")
    money = DecimalField(max_digits=18, decimal_places=2)
    rows = rows.annotate(
        allocated_amount=_amount(billed, "batch_id"),
        target_amount=Coalesce(
            "billing_request__current_target_amount", "amount", output_field=money
        ),
    ).filter(allocated_amount=ZERO, target_amount__gt=0)
    if search.strip():
        query = Q(title__icontains=search.strip())
        sequence = _sequence(search.strip())
        if sequence is not None:
            query |= Q(sequence=sequence)
        rows = rows.filter(query)
    rows = rows.order_by("sequence", "pk")
    return {
        "count": rows.count(),
        "field_access": projection.access("invoice", (project.pm_id,)),
        "items": [
            projection.row(
                "invoice",
                {
                    "id": row.pk,
                    "sequence": row.sequence,
                    "title": row.title,
                    "available_amount": str(row.target_amount),
                },
                inherited=(project.pm_id,),
            )
            for row in rows[offset : offset + limit]
        ],
    }


def settlement_allocation_options(actor, *, project_id, search="", offset=0, limit=50):
    actor = _actor(actor)
    projection = FinanceProjection(actor)
    project = _project(actor, project_id, "allocate_settlement_receipt", offset, limit)
    projection.project_owners[project.pk] = project.pm_id
    if search.strip():
        require_search(
            actor,
            "receivable",
            ("batch_title", "invoice_no"),
            project_id=project_id,
            context=projection.context,
        )
    rows = SettlementReceivable.objects.filter(
        financial_status_filter("project__"),
        project=project,
        invoice_allocation__invoice__status="ISSUED",
    ).select_related("batch", "invoice_allocation__invoice")
    paid = ReceiptAllocation.objects.filter(
        receivable_id=OuterRef("pk"), status="POSTED", receipt__status="POSTED"
    )
    rows = rows.annotate(paid_amount=_amount(paid, "receivable_id")).filter(
        amount__gt=F("paid_amount")
    )
    if search.strip():
        query = Q(batch__title__icontains=search.strip()) | Q(
            invoice_allocation__invoice__invoice_no__icontains=search.strip()
        )
        sequence = _sequence(search.strip())
        if sequence is not None:
            query |= Q(batch__sequence=sequence)
        rows = rows.filter(query)
    rows = rows.order_by("pk")
    access = projection.access("receivable", (project.pm_id,))
    return {
        "count": rows.count(),
        "field_access": access,
        "items": [
            {
                "id": row.pk,
                "field_access": access,
                "label": (
                    f"{row.invoice_allocation.invoice.invoice_no} · "
                    f"第{row.batch.sequence}期 {row.batch.title}"
                )
                if all(access[key]["read"] == "full" for key in ("invoice_no", "batch_title"))
                else None,
                "outstanding_amount": str(row.amount - row.paid_amount)
                if access["outstanding_amount"]["read"] == "full"
                else None,
            }
            for row in rows[offset : offset + limit]
        ],
    }
