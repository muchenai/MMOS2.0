"""Durable, independently retryable customer financial projections."""

from django.db import transaction
from django.db.models import Exists, OuterRef, Q, Subquery
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam.services import require_finance_workspace

from ..models.customer_finance_sync import CustomerFinanceSync
from .finance_projection import finance_read


def customer_sync_rows(rows):
    pending = CustomerFinanceSync.objects.filter(customer_id=OuterRef("pk")).exclude(
        status="COMPLETE"
    )
    failed = pending.filter(status="FAILED").order_by("pk")
    return rows.annotate(
        _sync_failed=Exists(failed),
        _sync_pending=Exists(pending),
        _sync_error=Subquery(failed.values("error")[:1]),
    )


def customer_sync_result(customer):
    if hasattr(customer, "_sync_failed"):
        customer.sync_status = (
            "FAILED"
            if customer._sync_failed
            else "PENDING"
            if customer._sync_pending
            else "COMPLETE"
        )
        customer.sync_error = customer._sync_error or ""
        return customer
    pending = customer.finance_syncs.exclude(status="COMPLETE")
    failed = pending.filter(status="FAILED").order_by("pk").first()
    customer.sync_status = "FAILED" if failed else "PENDING" if pending.exists() else "COMPLETE"
    customer.sync_error = failed.error if failed else ""
    return customer


def dispatch_customer_finance_sync(sync_id):
    from ..tasks import customer_finance_sync_task

    try:
        customer_finance_sync_task.delay(sync_id)
    except Exception:
        CustomerFinanceSync.objects.filter(pk=sync_id).exclude(status="COMPLETE").update(
            status="FAILED", error="同步任务投递失败，请重试"
        )


def schedule_customer_finance_sync(actor, customer, *, recalculate_dates):
    from ..models.billing_requests import AcceptanceBillingRequest
    from ..models.settlement import SettlementReceivable

    targets = [
        ("BILLING", pk)
        for pk in AcceptanceBillingRequest.objects.filter(
            customer=customer, company__isnull=True, status="PENDING"
        ).values_list("pk", flat=True)
    ]
    if recalculate_dates:
        targets.extend(
            ("RECEIVABLE", pk)
            for pk in SettlementReceivable.objects.filter(
                Q(invoice_allocation__invoice__group__customer=customer)
                | Q(invoice_allocation__invoice__group__isnull=True, project__customer=customer),
                invoice_allocation__invoice__status="ISSUED",
                invoice_allocation__invoice__company__isnull=True,
            ).values_list("pk", flat=True)
        )
    for kind, target_id in targets:
        row, _ = CustomerFinanceSync.objects.get_or_create(
            customer=customer,
            customer_version=customer.version,
            target_type=kind,
            target_id=target_id,
            defaults={"actor": actor},
        )
        transaction.on_commit(lambda pk=row.pk: dispatch_customer_finance_sync(pk), robust=True)


def _sync_billing(customer, target_id):
    from ..models import AcceptanceGroupHandoff, ProjectWorkItem
    from ..models.billing_requests import AcceptanceBillingRequest
    from .acceptance_billing import sync_single_billing_work
    from .acceptance_group_handoff import group_work_evidence

    request = (
        AcceptanceBillingRequest.objects.select_for_update()
        .filter(pk=target_id, customer=customer, company__isnull=True, status="PENDING")
        .first()
    )
    if request is None:
        return
    fields = (
        "customer_full_name",
        "taxpayer_id",
        "invoice_project_name",
        "tax_classification_code",
    )
    for field in fields:
        setattr(request, field, getattr(customer, field))
    request.save(update_fields=fields)
    sync_single_billing_work(request)
    for handoff in AcceptanceGroupHandoff.objects.filter(
        group__customer=customer,
        finance_work_item__isnull=False,
        group__members__batch_id=request.batch_id,
    ).select_related("group"):
        ProjectWorkItem.objects.filter(pk=handoff.finance_work_item_id).update(
            evidence=group_work_evidence(handoff.group)
        )


def process_customer_finance_sync(sync_id):
    from ..models import Customer
    from .catalog import _recalculate_open_receivable_dates

    with transaction.atomic():
        pointer = CustomerFinanceSync.objects.filter(pk=sync_id).first()
        if pointer is None:
            return True
        customer = Customer.objects.select_for_update().get(pk=pointer.customer_id)
        row = (
            CustomerFinanceSync.objects.select_for_update().select_related("actor").get(pk=sync_id)
        )
        if row.status == "COMPLETE":
            return True
        row.attempts += 1
        try:
            with transaction.atomic():
                if row.target_type == "BILLING":
                    _sync_billing(customer, row.target_id)
                else:
                    _recalculate_open_receivable_dates(
                        row.actor, customer, receivable_id=row.target_id
                    )
        except Exception as exc:
            row.status = "FAILED"
            row.error = (
                str(exc)[:200]
                if isinstance(exc, HttpError)
                else f"财务对象同步失败（{type(exc).__name__}），请重试"
            )
        else:
            row.status = "COMPLETE"
            row.error = ""
        row.save(update_fields=["status", "error", "attempts", "updated_at"])
        record_business_operation(
            actor=row.actor,
            action="customer.finance_sync",
            object_type="customer",
            object_id=customer.pk,
            after={
                "target_type": row.target_type,
                "target_id": row.target_id,
                "status": row.status,
                "error": row.error,
            },
        )
        return row.status == "COMPLETE"


@finance_read("customer", refresh=True)
@transaction.atomic
def retry_customer_finance_sync(actor, customer_id):
    from django.shortcuts import get_object_or_404

    from ..models import Customer
    from .catalog import require_customer_admin

    require_customer_admin(actor)
    require_finance_workspace(actor)
    customer = get_object_or_404(Customer.objects.select_for_update(), pk=customer_id)
    for row in customer.finance_syncs.exclude(status="COMPLETE"):
        transaction.on_commit(lambda pk=row.pk: dispatch_customer_finance_sync(pk), robust=True)
    record_business_operation(
        actor=actor,
        action="customer.finance_sync_retried",
        object_type="customer",
        object_id=customer.pk,
        after={},
    )
    return customer_sync_result(customer)
