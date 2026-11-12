"""Durable company-scoped finance propagation with frozen issued invoices."""

from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam.services import require_finance_workspace

from ..models import AcceptanceBillingRequest, CompanyFinanceSync, CustomerCompany
from .acceptance_company import (
    billing_company_values,
    require_billing_company,
    require_frozen_company,
)
from .company_history import attributed_company_filter
from .customer_access import require_customer_operation
from .customer_companies import _audited_company_write

MAX_ATTEMPTS = 4
FINANCE_FIELDS = {
    "full_name",
    "taxpayer_id",
    "invoice_project_name",
    "tax_classification_code",
    "payment_terms_days",
}


def company_sync_status(company):
    if hasattr(company, "_sync_pending"):
        return {
            "sync_status": "FAILED"
            if company._sync_failed
            else "PENDING"
            if company._sync_pending
            else "COMPLETE",
            "sync_error": company._sync_error or "",
        }
    pending = company.finance_syncs.exclude(status="COMPLETE")
    failed = pending.filter(status="FAILED").order_by("pk").first()
    return {
        "sync_status": "FAILED" if failed else "PENDING" if pending.exists() else "COMPLETE",
        "sync_error": failed.error if failed else "",
    }


def dispatch_company_finance_sync(sync_id):
    from ..tasks import company_finance_sync_task

    try:
        company_finance_sync_task.delay(sync_id)
    except Exception:
        CompanyFinanceSync.objects.filter(pk=sync_id).exclude(status="COMPLETE").update(
            status="FAILED", error="同步任务投递失败，请重试"
        )


def schedule_company_finance_sync(actor, company, *, recalculate_dates):
    from ..models.settlement import SettlementInvoice, SettlementReceivable

    targets = [
        ("BILLING", pk)
        for pk in AcceptanceBillingRequest.objects.filter(
            attributed_company_filter(AcceptanceBillingRequest, company), status="PENDING"
        ).values_list("pk", flat=True)
    ]
    if recalculate_dates:
        targets.extend(
            ("RECEIVABLE", pk)
            for pk in SettlementReceivable.objects.filter(
                attributed_company_filter(
                    SettlementInvoice, company, prefix="invoice_allocation__invoice__"
                ),
                invoice_allocation__invoice__status="ISSUED",
            ).values_list("pk", flat=True)
        )
    for kind, target_id in targets:
        row, _ = CompanyFinanceSync.objects.get_or_create(
            company=company,
            company_version=company.version,
            target_type=kind,
            target_id=target_id,
            defaults={"actor": actor},
        )
        transaction.on_commit(lambda pk=row.pk: dispatch_company_finance_sync(pk), robust=True)


def _sync_billing(company, target_id):
    from ..models import AcceptanceApprovalGroup, AcceptanceGroupHandoff, ProjectWorkItem
    from ..models.settlement import InvoiceAllocation
    from .acceptance_billing import sync_single_billing_work
    from .acceptance_group_handoff import group_work_evidence

    request = (
        AcceptanceBillingRequest.objects.select_for_update()
        .filter(
            attributed_company_filter(AcceptanceBillingRequest, company),
            pk=target_id,
            status="PENDING",
        )
        .first()
    )
    if (
        request is None
        or InvoiceAllocation.objects.filter(
            batch_id=request.batch_id, invoice__status="ISSUED"
        ).exists()
    ):
        return
    require_billing_company(request, expected_company=company)
    values = billing_company_values(company)
    for field, value in values.items():
        setattr(request, field, value)
    request.save(update_fields=list(values))
    sync_single_billing_work(request)
    for handoff in AcceptanceGroupHandoff.objects.filter(
        attributed_company_filter(AcceptanceApprovalGroup, company, prefix="group__"),
        finance_work_item__isnull=False,
        group__members__batch_id=request.batch_id,
    ).select_related("group"):
        ProjectWorkItem.objects.filter(pk=handoff.finance_work_item_id).update(
            evidence=group_work_evidence(handoff.group)
        )


def _sync_receivable(actor, company, target_id):
    from ..models.settlement import ReceiptAllocation, SettlementInvoice, SettlementReceivable

    row = (
        SettlementReceivable.objects.select_for_update(of=("self",))
        .select_related("invoice_allocation__invoice__billing_application")
        .filter(
            attributed_company_filter(
                SettlementInvoice, company, prefix="invoice_allocation__invoice__"
            ),
            pk=target_id,
            invoice_allocation__invoice__status="ISSUED",
        )
        .first()
    )
    if row is None:
        return
    if require_frozen_company(row.invoice_allocation.invoice).pk != company.pk:
        raise HttpError(409, "发票主体归属冲突")
    paid = ReceiptAllocation.objects.filter(
        receivable=row, status="POSTED", receipt__status="POSTED"
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    if paid >= row.amount:
        return
    invoice = row.invoice_allocation.invoice
    application = invoice.billing_application
    terms = (
        invoice.company_snapshot.get("payment_terms_days")
        if application is not None and application.company_confirmed_at is not None
        else company.payment_terms_days
    )
    try:
        due = invoice.issued_on + timedelta(days=terms) if terms is not None else None
    except OverflowError:
        raise HttpError(422, "账期导致预计回款日期超出可用范围") from None
    if row.due_date != due:
        record_business_operation(
            actor=actor,
            action="settlement.receivable_due_date_recalculated",
            object_type="settlement_receivable",
            object_id=row.pk,
            before={"due_date": row.due_date},
            after={"due_date": due},
        )
        row.due_date = due
        row.save(update_fields=["due_date"])


def process_company_finance_sync(sync_id):
    with transaction.atomic():
        pointer = CompanyFinanceSync.objects.filter(pk=sync_id).first()
        if pointer is None:
            return True
        company = CustomerCompany.objects.select_for_update().get(pk=pointer.company_id)
        row = CompanyFinanceSync.objects.select_for_update().select_related("actor").get(pk=sync_id)
        if row.status == "COMPLETE":
            return True
        if row.attempts >= MAX_ATTEMPTS:
            return False
        row.attempts += 1
        newer = CompanyFinanceSync.objects.filter(
            company=company,
            target_type=row.target_type,
            target_id=row.target_id,
            company_version__gt=row.company_version,
        ).exists()
        try:
            with transaction.atomic():
                if not newer:
                    if row.target_type == "BILLING":
                        _sync_billing(company, row.target_id)
                    else:
                        _sync_receivable(row.actor, company, row.target_id)
        except Exception as exc:
            row.status = "FAILED"
            row.error = (
                str(exc)[:200]
                if isinstance(exc, HttpError)
                else f"财务对象同步失败（{type(exc).__name__}），请重试"
            )
        else:
            row.status = "COMPLETE"
            row.error = "已由更新版本同步任务接管" if newer else ""
        if row.status == "COMPLETE" and not newer:
            CompanyFinanceSync.objects.filter(
                company=company,
                target_type=row.target_type,
                target_id=row.target_id,
                company_version__lt=row.company_version,
            ).exclude(status="COMPLETE").update(
                status="COMPLETE",
                error="已由更新版本同步任务完成",
                updated_at=timezone.now(),
            )
        row.save(update_fields=["status", "error", "attempts", "updated_at"])
        record_business_operation(
            actor=row.actor,
            action="company.finance_sync",
            object_type="customer_company",
            object_id=company.pk,
            after={
                "target_type": row.target_type,
                "target_id": row.target_id,
                "status": row.status,
                "error": row.error,
                "version": company.version,
            },
        )
        return row.status == "COMPLETE"


@_audited_company_write
@transaction.atomic
def retry_company_finance_sync(actor, company_id):
    from .customer_companies import _result

    require_customer_operation(actor, "edit_customer", require_view=True)
    require_finance_workspace(actor)
    company = get_object_or_404(CustomerCompany.objects.select_for_update(), pk=company_id)
    for row in company.finance_syncs.exclude(status="COMPLETE"):
        row.attempts = 0
        row.status = "PENDING"
        row.error = ""
        row.save(update_fields=["attempts", "status", "error", "updated_at"])
        transaction.on_commit(lambda pk=row.pk: dispatch_company_finance_sync(pk), robust=True)
    record_business_operation(
        actor=actor,
        action="company.finance_sync_retried",
        object_type="customer_company",
        object_id=company.pk,
        after={},
    )
    return _result(actor, company)
