"""Synthetic invoices for the owned 10.30 cash acceptance database only."""

import json
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.utils import timezone
from subproject_fixture import validate_fixture


def seed(fixtures):
    validate_fixture(settings.DATABASES["default"]["NAME"], fixtures)
    from modules.annotation.models import Customer, Project, ProjectRequirement
    from modules.annotation.models.acceptance import AcceptanceBatch
    from modules.annotation.models.settlement import (
        InvoiceAllocation,
        SettlementInvoice,
        SettlementReceivable,
    )
    from modules.integration.models import FinanceApprovalRecord

    identities = json.loads(fixtures.read_text(encoding="utf-8"))
    customer = Customer.objects.get(customer_code="SYNTH-V1")
    actor_id = identities["permission_admin"]["user_id"]
    invoices = []
    for index, amount in enumerate((Decimal("6000.00"), Decimal("4000.00")), start=1):
        requirement = ProjectRequirement.objects.create(
            name=f"合成现金需求{index}",
            customer=customer,
            status="AVAILABLE",
            is_legacy=False,
        )
        project = Project.objects.create(
            project_code=f"SYNTH-CASH-{index}",
            project_name=f"合成现金项目{index}",
            customer=customer,
            requirement=requirement,
            pm_id=identities["pm1"]["person_id"],
            commercial_workflow_version=1,
            status="OPERATING",
            is_legacy=False,
        )
        batch = AcceptanceBatch.objects.create(
            project=project,
            sequence=1,
            title=f"合成现金验收{index}",
            delivery_scope="隔离验收",
            amount=amount,
            status="ACCEPTED",
            recorded_by_id=actor_id,
        )
        invoice = SettlementInvoice.objects.create(
            project=project,
            amount=amount,
            actor_id=actor_id,
            evidence_url="https://example.invalid/synthetic",
            idempotency_key=f"synthetic-cash-invoice-{index}",
            request_hash=str(index) * 64,
            invoice_no=f"SYNTH-CASH-INVOICE-{index}",
            issued_on=date(2026, 10, 1),
            confirmed_at=timezone.now(),
            confirmed_by_id=actor_id,
        )
        line = InvoiceAllocation.objects.create(invoice=invoice, batch=batch, amount=amount)
        receivable = SettlementReceivable.objects.create(
            project=project, batch=batch, invoice_allocation=line, amount=amount
        )
        invoices.append({"id": invoice.pk, "receivable_id": receivable.pk})
    loan = FinanceApprovalRecord.objects.get(source_instance_code="SYNTHETIC-LOAN_REQUEST-1")
    identities["finance_cash"] = {"invoices": invoices, "loan_id": loan.pk}
    fixtures.write_text(json.dumps(identities), encoding="utf-8")
