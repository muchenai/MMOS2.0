from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from tests.test_operating_groups import tree as group_tree

from modules.annotation.models import (
    AcceptanceBatch,
    InvoiceAllocation,
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceipt,
    SettlementReceivable,
)
from modules.annotation.use_cases.operations.periods import DateRange
from modules.annotation.use_cases.operations.settlement_periods import (
    allocate_net_amount,
    income_facts,
)

tree = group_tree


def test_allocate_invoice_rounding_and_untrusted_net():
    lines = [
        SimpleNamespace(pk=i, amount=Decimal(value))
        for i, value in enumerate(("33.33", "33.33", "33.34"), 1)
    ]
    invoice = SimpleNamespace(
        amount=Decimal("100"),
        net_amount=Decimal("94.34"),
        tax_rate=Decimal(6),
        is_tax_inclusive=True,
        is_tax_inclusive_verified=True,
    )
    amounts, issue = allocate_net_amount(invoice, lines)
    assert not issue and list(amounts.values()) == list(map(Decimal, ("31.44", "31.44", "31.46")))
    invoice.is_tax_inclusive_verified = False
    assert allocate_net_amount(invoice, lines) == ({}, "missing:invoice_net_amount")
    assert allocate_net_amount(invoice, lines[:2]) == ({}, "inconsistent:invoice_allocations")


@pytest.mark.django_db
def test_income_dates_include_shanghai_midnight_and_reverse_original_period(tree):
    november, december, january = date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)
    at = datetime(2026, 10, 31, 16, 0, tzinfo=UTC)
    batch = AcceptanceBatch.objects.create(
        project=tree.child,
        sequence=1,
        title="测试验收",
        workflow_version=2,
        status="ACCEPTED",
        approved_at=at,
        amount=106000,
        tax_basis="INCLUSIVE",
        tax_amount=6000,
        tax_confirmed_at=at,
        tax_confirmed_by=tree.actor,
        recorded_by=tree.actor,
    )
    invoice = SettlementInvoice.objects.create(
        project=tree.child,
        issued_on=december,
        actor=tree.actor,
        amount=106000,
        invoice_no="period-test",
        idempotency_key="period-test",
        net_amount=100000,
        tax_rate=6,
        is_tax_inclusive=True,
        is_tax_inclusive_verified=True,
    )
    line = InvoiceAllocation.objects.create(invoice=invoice, batch=batch, amount=106000)
    receivable = SettlementReceivable.objects.create(
        project=tree.child, batch=batch, invoice_allocation=line, amount=106000
    )
    receipt = SettlementReceipt.objects.create(
        project=tree.child,
        amount=60000,
        received_on=january,
        actor=tree.actor,
        reference="period-test",
        idempotency_key="period-test",
    )
    ReceiptAllocation.objects.create(
        receivable=receivable, receipt=receipt, actor=tree.actor, amount=60000
    )

    def read():
        return income_facts([tree.child.pk], DateRange(november, january))

    data = read()
    assert (data[tree.child.pk, november].acceptance, data[tree.child.pk, november].output) == (
        100000,
        0,
    )
    assert (
        data[tree.child.pk, december].output,
        data[tree.child.pk, december].invoiced,
        data[tree.child.pk, december].acceptance,
    ) == (100000, 106000, 0)
    assert data[tree.child.pk, january].received == 60000
    SettlementInvoice.objects.filter(pk=invoice.pk).update(status="REVERSED")
    data = read()
    assert data[tree.child.pk, december].output == data[tree.child.pk, january].received == 0
    assert data[tree.child.pk, november].acceptance == 100000


@pytest.mark.django_db
def test_income_facts_keeps_exclusive_net_equal_amount_and_supports_zero_inclusive(tree):
    november = date(2026, 11, 1)
    at = datetime(2026, 11, 5, 10, 0, tzinfo=UTC)
    AcceptanceBatch.objects.create(
        project=tree.child,
        sequence=1,
        title="不含税手填税额批次",
        workflow_version=2,
        status="ACCEPTED",
        approved_at=at,
        amount=Decimal("100000.00"),
        tax_basis="EXCLUSIVE",
        tax_amount=Decimal("6000.00"),
        tax_confirmed_at=at,
        tax_confirmed_by=tree.actor,
        recorded_by=tree.actor,
    )
    AcceptanceBatch.objects.create(
        project=tree.child,
        sequence=2,
        title="零元含税批次",
        workflow_version=2,
        status="ACCEPTED",
        approved_at=at,
        amount=Decimal("0.00"),
        tax_basis="INCLUSIVE",
        tax_amount=Decimal("0.00"),
        tax_confirmed_at=at,
        tax_confirmed_by=tree.actor,
        recorded_by=tree.actor,
    )

    data = income_facts([tree.child.pk], DateRange(november, date(2026, 11, 30)))
    facts = data[tree.child.pk, november]
    assert facts.acceptance == Decimal("100000.00")
    assert "missing:acceptance_tax" not in facts.issues["acceptance"]
    assert [(b["tax_basis"], b["tax_amount"], b["net_amount"]) for b in facts.batches] == [
        ("EXCLUSIVE", "6000.00", "100000.00"),
        ("INCLUSIVE", "0.00", "0.00"),
    ]
