from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import DecimalField, Exists, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from modules.audit.services import record_business_operation

from ..models import (
    AcceptanceBatch,
    AcceptanceBillingRequest,
    AcceptanceStatus,
    ProjectQuote,
    ProjectStatusHistory,
)
from ..models.settlement import (
    InvoiceAllocation,
    ReceiptAllocation,
    SettlementReceipt,
    SettlementReceivable,
)
from ..project_status import TERMINAL_PROJECT_STATUSES
from ..project_status import ProjectStatus as PS
from .acceptance_eligibility import allowed_acceptance_quote, can_create_acceptance
from .acceptance_read import (
    AcceptanceReadProjection,
    acceptance_amount_vetoes,
    acceptance_read_rows,
    redact_acceptance_originals,
)
from .acceptances import _result as acceptance_result
from .access import (
    project_for_actor,
    project_snapshot,
    visible_projects,
)
from .project_read_authorization import ProjectReadAuthorization
from .settlement_access import operation_allowed, operation_rows

ZERO = Decimal("0.00")
PENDING = [
    AcceptanceStatus.SUBMITTED,
    AcceptanceStatus.INTERNAL_APPROVED,
    AcceptanceStatus.NEEDS_CHANGES,
]
DELIVERY_PERMISSION_CODES = {
    "PAUSE": "annotation.pause_project_execution",
    "RESUME": "annotation.resume_project_execution",
}


def finance_project_filter(actor, *, authorization=None):
    return read_project_filter(
        actor, "annotation.view_settlement_summary", authorization=authorization
    )


def read_project_filter(actor, code, *, authorization=None):
    try:
        rows = operation_rows(
            actor,
            visible_projects(actor, authorization=authorization),
            code,
            "pm_id",
            authorization=authorization,
        )
    except PermissionDenied:
        return Q(pk__in=[])
    return Q(pk__in=rows.values("pk"))


def _sum(query, group):
    field = DecimalField(max_digits=18, decimal_places=2)
    values = query.order_by().values(group).annotate(total=Sum("amount")).values("total")
    return Coalesce(Subquery(values, output_field=field), Value(ZERO), output_field=field)


def annotated_progress(rows):
    from ..models import QuotationAdjustment, QuotationAdjustmentResolution

    outgoing = QuotationAdjustmentResolution.objects.filter(receipt__project_id=OuterRef("pk"))
    pending_adjustments = QuotationAdjustment.objects.filter(
        project_id=OuterRef("pk"), status="OPEN"
    )
    batches = AcceptanceBatch.objects.filter(project_id=OuterRef("pk")).exclude(status="VOIDED")
    invoices = InvoiceAllocation.objects.filter(
        batch__project_id=OuterRef("pk"), invoice__status="ISSUED"
    )
    allocated = ReceiptAllocation.objects.filter(
        receivable__project_id=OuterRef("pk"),
        status="POSTED",
        receipt__status="POSTED",
        receivable__invoice_allocation__invoice__status="ISSUED",
    )
    receivables = SettlementReceivable.objects.filter(
        project_id=OuterRef("pk"),
        invoice_allocation__invoice__status="ISSUED",
        due_date__lt=timezone.localdate(),
    )
    overdue_paid = allocated.filter(receivable__due_date__lt=timezone.localdate())
    receipts = SettlementReceipt.objects.filter(project_id=OuterRef("pk"), status="POSTED")
    return rows.annotate(
        settlement_declared=_sum(batches, "project_id"),
        settlement_accepted=_sum(batches.filter(status="ACCEPTED"), "project_id"),
        settlement_invoiced=_sum(invoices, "batch__project_id"),
        settlement_received=_sum(allocated, "receivable__project_id"),
        settlement_cash=_sum(receipts, "project_id") - _sum(outgoing, "receipt__project_id"),
        quotation_adjustment_pending=Exists(pending_adjustments),
        settlement_overdue_due=_sum(receivables, "project_id"),
        settlement_overdue_paid=_sum(overdue_paid, "receivable__project_id"),
    ).prefetch_related("acceptance_batches")


def _invoice_status(declared, invoiced):
    return (
        "NOT_APPLICABLE"
        if not declared
        else "UNINVOICED"
        if not invoiced
        else "INVOICED"
        if invoiced >= declared
        else "PARTIAL"
    )


def _receipt_status(invoiced, received):
    return (
        "NOT_APPLICABLE"
        if not invoiced
        else "UNPAID"
        if not received
        else "PAID"
        if received >= invoiced
        else "PARTIAL"
    )


def acceptance_label(batches):
    active = [b for b in batches if b.status != "VOIDED"]
    if not active:
        return "尚无验收批次"
    labels = {
        "DRAFT": "草稿",
        "SUBMITTED": "待内部审核",
        "INTERNAL_APPROVED": "待客户确认",
        "NEEDS_CHANGES": "待整改",
    }
    pending = [f"第{b.sequence}期{labels[b.status]}" for b in active if b.status in labels]
    accepted = sum(b.status == "ACCEPTED" for b in active)
    return "；".join(pending + [f"已通过{accepted}期"])


def project_progress(actor, project, *, authorization=None):
    if not hasattr(project, "settlement_declared"):
        project = annotated_progress(type(project).objects.filter(pk=project.pk)).get()
    batches = list(project.acceptance_batches.all())
    can_read = operation_allowed(
        actor, project, "annotation.view_settlement_summary", authorization=authorization
    )
    can_acceptance = operation_allowed(
        actor, project, "annotation.view_acceptance", authorization=authorization
    )
    can_invoice = operation_allowed(
        actor, project, "annotation.view_settlement_invoice", authorization=authorization
    )
    can_receipt = operation_allowed(
        actor, project, "annotation.view_settlement_receipt", authorization=authorization
    )
    can_receivable = operation_allowed(
        actor, project, "annotation.view_settlement_receivable", authorization=authorization
    )
    if project.commercial_workflow_version == 2:
        billing = AcceptanceBillingRequest.objects.filter(project_id=project.pk)
        invoice_status = (
            "PENDING"
            if (
                project._billing_pending
                if hasattr(project, "_billing_pending")
                else billing.filter(status="PENDING").exists()
            )
            else "COMPLETED"
            if (project._billing_any if hasattr(project, "_billing_any") else billing.exists())
            else "PARTIAL"
            if project.settlement_invoiced
            else "NOT_APPLICABLE"
        )
    else:
        invoice_status = (
            _invoice_status(project.settlement_declared, project.settlement_invoiced)
            if can_invoice
            else "HIDDEN"
        )
    return {
        "acceptance_summary": acceptance_label(sorted(batches, key=lambda b: b.sequence))
        if can_acceptance
        else "不可见",
        "invoice_status": (
            "ADJUSTMENT_PENDING"
            if project.quotation_adjustment_pending
            and (project.commercial_workflow_version != 2 or invoice_status != "COMPLETED")
            else invoice_status
        )
        if can_invoice
        else "HIDDEN",
        "receipt_status": (
            "ADJUSTMENT_PENDING"
            if project.quotation_adjustment_pending
            else _receipt_status(project.settlement_invoiced, project.settlement_received)
        )
        if can_receipt
        else "HIDDEN",
        "overdue_amount": max(
            ZERO, project.settlement_overdue_due - project.settlement_overdue_paid
        )
        if can_read and can_receipt and can_receivable
        else None,
    }


def lifecycle_actions(actor, project, *, authorization=None):
    from .project_maintenance import maintenance_actions

    return maintenance_actions(actor, project, authorization=authorization)


def execution_plan(project):
    if project.execution_plan:
        return project.execution_plan
    if project.commercial_workflow_version != 2:
        return ""
    if hasattr(project, "_approved_execution_plan"):
        return project._approved_execution_plan or ""
    return (
        ProjectQuote.objects.filter(project=project, status="SUCCEEDED", is_legacy=False)
        .order_by("-round")
        .values_list("project_plan", flat=True)
        .first()
        or ""
    )


def project_settlement_summary(actor, project_id, *, authorization=None):
    authorization = authorization if authorization is not None else ProjectReadAuthorization(actor)
    project = project_for_actor(actor, project_id, authorization=authorization)
    granular = authorization.granular
    can_read = operation_allowed(
        actor, project, "annotation.view_settlement_summary", authorization=authorization
    )
    if granular and not can_read:
        raise PermissionDenied
    blocked = acceptance_amount_vetoes(project, authorization)
    show_value = can_read and "view_operating_value" not in blocked
    show_invoice = can_read and "view_settlement_invoice" not in blocked
    show_receipt = can_read and "view_settlement_receipt" not in blocked
    project = annotated_progress(
        type(project).objects.filter(pk=project.pk).select_related("customer", "pm")
    ).get()
    progress = project_progress(actor, project, authorization=authorization)
    can_acceptance = operation_allowed(
        actor, project, "annotation.view_acceptance", authorization=authorization
    )
    can_invoice = operation_allowed(
        actor, project, "annotation.view_settlement_invoice", authorization=authorization
    )
    can_receipt = operation_allowed(
        actor, project, "annotation.view_settlement_receipt", authorization=authorization
    )
    can_receivable = operation_allowed(
        actor, project, "annotation.view_settlement_receivable", authorization=authorization
    )
    batches = list(acceptance_read_rows(project.acceptance_batches.all())) if can_acceptance else []
    for batch in batches:
        batch.project = project
    projection = AcceptanceReadProjection(batches, authorization, projects=[project])
    from .settlements import settlement_batch_totals

    totals = settlement_batch_totals(project) if can_read else {}
    result_batches = []
    for b in sorted(batches, key=lambda b: b.sequence):
        row = acceptance_result(actor, b, projection=projection)
        amounts = totals.get(b.pk, {})
        invoiced = Decimal(str(amounts.get("invoiced_amount", 0)))
        received = Decimal(str(amounts.get("received_amount", 0)))
        row.update(
            invoiced_amount=invoiced if show_invoice else None,
            received_amount=received if show_receipt else None,
            outstanding_amount=amounts.get("outstanding_amount", ZERO)
            if show_invoice and show_receipt
            else None,
            overdue_amount=amounts.get("overdue_amount", ZERO)
            if show_invoice and show_receipt and can_receipt and can_receivable
            else None,
        )
        if "view_operating_value" in blocked:
            row["amount"] = None
        if b.workflow_version == 1:
            row.update(
                invoice_status=_invoice_status(b.amount if b.status != "VOIDED" else ZERO, invoiced)
                if can_invoice and can_read
                else "HIDDEN",
                receipt_status=_receipt_status(invoiced, received)
                if can_receipt and can_read
                else "HIDDEN",
            )
        result_batches.append(redact_acceptance_originals(row, blocked))
    source = projection.source(project) if project.commercial_workflow_version == 2 else {}
    if source and not allowed_acceptance_quote(actor, project, authorization, standing=can_read):
        source = {**source, "unit_price": None, "pricing_method": None}
    if not (show_invoice and show_receipt):
        progress["overdue_amount"] = None
    return dict(
        project_id=project.pk,
        project_status=project.status,
        project_version=project.version,
        execution_plan=execution_plan(project) if not blocked else "",
        quotation_adjustment_pending=project.quotation_adjustment_pending if can_read else False,
        currency="CNY",
        can_view_finance=can_read,
        batches=result_batches,
        can_create_acceptance=can_create_acceptance(actor, project, authorization=authorization),
        lifecycle_actions=lifecycle_actions(actor, project, authorization=authorization),
        acceptance_source=source,
        accepted_amount=project.settlement_accepted if show_value else None,
        invoiced_amount=project.settlement_invoiced if show_invoice else None,
        received_amount=project.settlement_received if show_receipt else None,
        outstanding_amount=project.settlement_invoiced - project.settlement_received
        if show_invoice and show_receipt
        else None,
        unallocated_amount=project.settlement_cash - project.settlement_received
        if show_receipt
        else None,
        **progress,
    )


def _transition(actor, project, target, reason, evidence):
    before = project_snapshot(project)
    previous = project.status
    project.status = target
    project.version += 1
    if target == PS.OPERATING and not project.started_on:
        project.started_on = timezone.localdate()
    if target == PS.CLOSED:
        project.ended_on = project.ended_on or timezone.localdate()
    elif target == PS.DELIVERY_COMPLETED:
        project.ended_on = (
            None if project.commercial_workflow_version == 2 else timezone.localdate()
        )
    if project.started_on and project.ended_on and project.ended_on < project.started_on:
        project.started_on = project.ended_on
    project.save(update_fields=["status", "version", "started_on", "ended_on", "updated_at"])
    from ..services import sync_project_quotation_work, sync_project_signing_work

    sync_project_signing_work(project)
    sync_project_quotation_work(project)
    history = ProjectStatusHistory.objects.create(
        project=project,
        from_status=previous,
        to_status=target,
        changed_by_id=actor.pk,
        reason=reason,
    )
    if target in TERMINAL_PROJECT_STATUSES:
        from ..models import ProjectWorkItem
        from ..services import end_project_members

        ProjectWorkItem.objects.filter(
            project=project, kind="STARTUP_MANAGEMENT", status="OPEN"
        ).update(status="RETIRED", evidence={"status_history_id": history.pk})

        end_project_members(
            actor=actor,
            project_id=project.pk,
            effective_at=timezone.now(),
            source=f"project_status:{previous}->{target}",
        )
    if target == PS.CLOSED:
        if project.flow_revision >= 7:
            from .project_reminders import finish_terminal_execution_reminders

            finish_terminal_execution_reminders(project, history_id=history.pk)
        from modules.hr.services import handoff_project_onboarding_items

        handoff_project_onboarding_items(
            actor,
            project_id=project.pk,
            trigger="PROJECT_ENDED",
            previous_pm_id=project.pm_id,
        )
    record_business_operation(
        actor=actor,
        action="project.delivery",
        object_type="project",
        object_id=project.pk,
        before=before,
        after=project_snapshot(project) | {"evidence": evidence},
        reason=reason,
    )
    from .feishu_project_master_sync import schedule_project_feishu_master_sync

    schedule_project_feishu_master_sync(project.pk)
    return history


def _delivery_result(actor, project):
    # Created after mutation, never reused by a lock-side authorization check.
    authorization = ProjectReadAuthorization(actor)
    if not authorization.granular:
        return project_settlement_summary(actor, project.pk, authorization=authorization)
    return dict(
        project_id=project.pk,
        project_status=project.status,
        project_version=project.version,
        lifecycle_actions=lifecycle_actions(actor, project, authorization=authorization),
    )


@transaction.atomic
def project_delivery_action(actor, project_id, data):
    from .project_maintenance import record_project_maintenance

    return record_project_maintenance(actor, project_id, data)
