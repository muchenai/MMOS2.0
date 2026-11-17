"""Historical invoice fixtures, never an alternate production write command.

Read, reversal, receipt and quotation tests need facts issued before cutover.
The retired API remains exercised separately and must return 409. These helpers
do not claim to verify invoice authorization, validation or idempotency.
"""

from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from erp_server.business import validated
from modules.annotation.invoice_money import invoice_detail_values
from modules.annotation.models import (
    AcceptanceApprovalGroup,
    AcceptanceBatch,
    AcceptanceBillingRequest,
)
from modules.annotation.models.settlement import (
    InvoiceAllocation,
    SettlementInvoice,
    SettlementReceivable,
)
from modules.annotation.settlement_schemas import (
    SettlementGroupInvoiceCreate,
    SettlementInvoiceCreate,
)
from modules.annotation.use_cases.settlements import _audit, _hash, _invoice_write_result


@transaction.atomic
def seed_invoice(actor, data):
    grouped = "group_id" in data
    data = validated(SettlementGroupInvoiceCreate if grouped else SettlementInvoiceCreate, data)
    source = (
        AcceptanceApprovalGroup.objects.get(pk=data["group_id"])
        if grouped
        else AcceptanceBatch.objects.get(pk=data["allocations"][0]["batch_id"])
    )
    company = source.company if source.company_id else None
    from modules.annotation.use_cases.customer_companies import company_snapshot

    invoice = SettlementInvoice.objects.create(
        company=company,
        company_snapshot=company_snapshot(company) if company else {},
        project_id=None if grouped else data["project_id"],
        group_id=data["group_id"] if grouped else None,
        actor=actor,
        invoice_no=data["invoice_no"],
        issued_on=data["issued_on"],
        amount=data["amount"],
        invoice_file_id=data["invoice_file_id"],
        evidence_url=data.get("evidence_url", ""),
        idempotency_key=data["idempotency_key"],
        request_hash=_hash(data),
        confirmed_by=actor,
        confirmed_at=timezone.now(),
        **invoice_detail_values(data),
    )
    for line in data["allocations"]:
        batch = AcceptanceBatch.objects.select_related("project__customer").get(pk=line["batch_id"])
        buyer = getattr(batch, "billing_request", None) or batch.project.customer
        allocation = InvoiceAllocation.objects.create(
            invoice=invoice,
            batch=batch,
            amount=line["amount"],
            **{
                key: getattr(buyer, key)
                for key in (
                    "customer_full_name",
                    "taxpayer_id",
                    "invoice_project_name",
                    "tax_classification_code",
                )
            },
        )
        terms = company.payment_terms_days if company else batch.project.customer.payment_terms_days
        SettlementReceivable.objects.create(
            project=batch.project,
            batch=batch,
            invoice_allocation=allocation,
            amount=line["amount"],
            due_date=data["issued_on"] + timedelta(days=terms) if terms is not None else None,
        )
        from modules.annotation.use_cases.acceptance_billing import sync_billing_completion

        sync_billing_completion(batch)
    if grouped:
        AcceptanceBillingRequest.objects.filter(
            batch__approval_group_member__group_id=data["group_id"], amount=Decimal("0.00")
        ).update(status="COMPLETED", completed_at=timezone.now(), completed_by=actor)
        from modules.annotation.use_cases.group_invoices import sync_group_invoice_work

        sync_group_invoice_work(data["group_id"])
    _audit(actor, invoice, "settlement.invoice_created")
    return _invoice_write_result(actor, invoice)


def seed_client_invoice(client, data):
    from django.contrib.auth import get_user_model

    return seed_invoice(get_user_model().objects.get(pk=client.session["_auth_user_id"]), data)
