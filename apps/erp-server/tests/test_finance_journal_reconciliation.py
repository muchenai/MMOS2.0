"""Bank income must survive receipt linking, amendments and reversals exactly once."""

from decimal import Decimal

import pytest
from ninja.errors import HttpError
from tests.legacy_invoice_helpers import seed_invoice
from tests.test_bank_imports import account as account
from tests.test_bank_imports import actor as actor
from tests.test_bank_imports import confirm, preview
from tests.test_finance_1030_cash import debts as debts
from tests.test_finance_1030_cash import finance as finance
from tests.test_finance_1030_cash import invoice_payload
from tests.test_quotation_adjustments import (
    amend,
    financial_project,
    invoice_data,
    refund_payload,
    resolve,
)
from tests.test_quotation_adjustments import settings_override as settings_override
from tests.test_settlements import reverse_payload

from modules.annotation import services
from modules.annotation.models import CashJournalEntry, SettlementInvoice, SettlementReceipt

pytestmark = pytest.mark.django_db


def test_closed_account_cannot_be_corrected(actor, account):
    paid = services.cash_create_entry(
        actor,
        dict(
            bank_account_id=account.pk,
            business_date="2026-11-01",
            summary="bank fee",
            expense="100.00",
            payer="bank",
            purpose="BANK_FEE",
            evidence_reference="fee",
            idempotency_key="bank-fee",
        ),
    )
    closed = services.bank_account_update(
        actor, account.pk, dict(version=account.version, status="CLOSED")
    )
    assert closed["status"] == "CLOSED"
    assert not services.cash_entry(actor, paid["id"])["can_correct"]
    with pytest.raises(HttpError) as exc:
        services.cash_correct_entry(
            actor,
            paid["id"],
            dict(
                version=paid["version"],
                reason="incorrect fee",
                evidence_reference="proof",
                idempotency_key="correct",
            ),
        )
    assert exc.value.status_code == 409
    assert services.bank_balances(actor)["total_balance"] == "0.00"


def test_invoice_receipt_uses_existing_income_or_explicit_new_payment(actor, account, debts):
    confirm(actor, preview(actor, account))
    original = CashJournalEntry.objects.get(bank_account=account)
    debt = debts[0]
    invoice_id = debt.invoice_allocation.invoice_id
    args = invoice_payload(
        debt,
        "10.00",
        bank_account_id=account.pk,
        received_on=original.business_date.isoformat(),
        payer=original.payer,
        summary=original.summary,
    )
    with pytest.raises(HttpError) as exc:
        services.register_invoice_receipt(actor, invoice_id, args)
    assert exc.value.status_code == 409
    selected = dict(args, cash_entry_id=original.pk, cash_entry_version=original.version)
    for invalid in [
        dict(cash_entry_version=original.version + 1),
        dict(bank_account_id=account.pk + 1),
        dict(confirm_new_income=True),
    ]:
        from django.http import Http404

        with pytest.raises((HttpError, Http404)):
            services.register_invoice_receipt(actor, invoice_id, selected | invalid)
    for _ in range(2):
        result = services.register_invoice_receipt(actor, invoice_id, selected)
        assert result["received_amount"] == "10.00"
    assert SettlementReceipt.objects.get(cash_entry=original).amount == Decimal("10.00")
    assert services.bank_balances(actor)["total_balance"] == "110.00"
    additional = invoice_payload(
        debt,
        "20.00",
        bank_account_id=account.pk,
        confirm_new_income=True,
        received_on=original.business_date.isoformat(),
        payer=original.payer,
        summary=original.summary,
    )
    assert (
        services.register_invoice_receipt(actor, invoice_id, additional)["received_amount"]
        == "20.00"
    )
    assert services.bank_balances(actor)["total_balance"] == "120.00"


@pytest.mark.parametrize("method", ["REFUND", "TRANSFER_ADVANCE"])
def test_real_bank_receipt_can_be_reallocated_after_price_drop(actor, account, debts, method):
    pmo, _, reviewer, project, quote, batch, _, invoice, _ = financial_project(paid=False)
    confirm(actor, preview(actor, account, amount="100.00"))
    entry = CashJournalEntry.objects.get(bank_account=account)
    paid = services.cash_append_allocations(
        actor,
        entry.pk,
        dict(
            version=entry.version,
            idempotency_key="link",
            allocations=[
                dict(receivable_id=invoice["allocations"][0]["receivable_id"], amount="100.00")
            ],
        ),
    )
    receipt = SettlementReceipt.objects.get(cash_entry=entry)
    line = receipt.allocations.get()
    with pytest.raises(HttpError):
        services.settlement_reverse_allocation(actor, line.pk, reverse_payload(line.version))
    fix = amend(pmo, project, quote, batch, "80.00")
    context = services.settlement_receipt_detail(actor, receipt.pk)
    assert context["allocations"][0]["can_reverse"]
    result = services.settlement_reverse_allocation(actor, line.pk, reverse_payload(line.version))
    assert result["unallocated_amount"] == "100.00"
    assert result["allocations"][0]["status"] == "REVERSED"
    with pytest.raises(HttpError):
        services.settlement_reverse_allocation(actor, line.pk, reverse_payload(line.version))
    entry.refresh_from_db()
    assert entry.version == paid["version"] + 1
    assert not entry.allocations.filter(is_active=True).exists()
    assert entry.income == Decimal("100.00") and entry.status == "ACTIVE"
    assert not services.cash_entry(actor, entry.pk)["can_refund"]
    with pytest.raises(HttpError) as exc:
        services.cash_append_allocations(
            actor,
            entry.pk,
            dict(
                version=entry.version,
                idempotency_key="another-project",
                allocations=[dict(receivable_id=debts[0].pk, amount="1.00")],
            ),
        )
    assert exc.value.status_code == 409
    command = refund_payload(fix, receipt.pk, "20.00", "real-refund")
    if method == "REFUND":
        command["bank_account_id"] = account.pk
    else:
        target = debts[0].project
        target.customer = project.customer
        target.save(update_fields=["customer"])
        command.update(method=method, bank_account_id=None, target_project_id=target.pk)
    # Reusing 90 on the same project leaves just 10, even though the original
    # quotation still shows a 20 excess. Neither resolution may spend that 90.
    services.cash_append_allocations(
        actor,
        entry.pk,
        dict(
            version=entry.version,
            idempotency_key="partial-relink",
            allocations=[dict(receivable_id=line.receivable_id, amount="90.00")],
        ),
    )
    result = services.settlement_receipt_detail(actor, receipt.pk)
    assert result["unallocated_amount"] == "10.00"
    with pytest.raises(HttpError) as exc:
        services.quotation_adjustment_resolve(actor, fix.pk, command)
    assert exc.value.status_code == 409
    assert not fix.resolutions.exists()
    second = receipt.allocations.get(status="POSTED")
    services.settlement_reverse_allocation(actor, second.pk, reverse_payload(second.version))
    entry.refresh_from_db()
    doc = SettlementInvoice.objects.get(pk=invoice["id"])
    services.settlement_reverse_invoice(actor, doc.pk, reverse_payload(doc.version))
    replacement = seed_invoice(reviewer, invoice_data(project, batch, "80.00", "replacement"))
    services.cash_append_allocations(
        actor,
        entry.pk,
        dict(
            version=entry.version,
            idempotency_key="relink",
            allocations=[
                dict(receivable_id=replacement["allocations"][0]["receivable_id"], amount="80.00")
            ],
        ),
    )
    receipt.refresh_from_db()
    assert receipt.amount == Decimal("100.00")
    services.quotation_adjustment_resolve(actor, fix.pk, command)
    assert services.cash_entry(actor, entry.pk)["unallocated_amount"] == "0.00"
    entry.refresh_from_db()
    with pytest.raises(HttpError, match="剩余未关联金额"):
        services.cash_append_allocations(
            actor,
            entry.pk,
            dict(
                version=entry.version,
                idempotency_key="cannot-reuse-resolved-cash",
                allocations=[dict(receivable_id=debts[0].pk, amount="1.00")],
            ),
        )
    expected = "180.00" if method == "REFUND" else "200.00"
    assert services.bank_balances(actor)["total_balance"] == expected
    assert resolve(pmo, fix).status_code == 200
    fix.refresh_from_db()
    assert fix.status == "RESOLVED"


@pytest.mark.parametrize("match", ["partial", "other-date", "other-account"])
def test_partial_invoice_receipt_checks_same_day_and_account(actor, account, debts, match):
    from tests.test_finance_1030_cash import default_cash_account

    confirm(actor, preview(actor, account, amount="100.00"))
    original = CashJournalEntry.objects.get(bank_account=account)
    args = invoice_payload(
        debts[0],
        "80.00",
        bank_account_id=default_cash_account().pk if match == "other-account" else account.pk,
        received_on="2026-11-02" if match == "other-date" else original.business_date.isoformat(),
        payer=original.payer,
        summary=original.summary,
    )
    invoice_id = debts[0].invoice_allocation.invoice_id
    if match == "partial":
        with pytest.raises(HttpError) as exc:
            services.register_invoice_receipt(actor, invoice_id, args)
        assert exc.value.status_code == 409
        args.update(cash_entry_id=original.pk, cash_entry_version=original.version)
    assert services.register_invoice_receipt(actor, invoice_id, args)["received_amount"] == "80.00"
    assert CashJournalEntry.objects.count() == (1 if match == "partial" else 2)


def test_existing_split_credits_cover_one_invoice(actor, account, debts):
    for key, amount in [("first", "10.00"), ("second", "20.00")]:
        confirm(
            actor, preview(actor, account, key=key, reference=key, amount=amount), key="post-" + key
        )
    debt = debts[0]
    invoice_id = debt.invoice_allocation.invoice_id
    args = invoice_payload(
        debt,
        "30.00",
        bank_account_id=account.pk,
        received_on="2026-11-01",
        payer="测试方",
        summary="测试",
    )
    with pytest.raises(HttpError, match="已有可分配收入"):
        services.register_invoice_receipt(actor, invoice_id, args)
    assert services.bank_balances(actor)["total_balance"] == "130.00"
    assert not SettlementReceipt.objects.exists()


def test_target_advance_reversal_leaves_bank_facts_intact(actor):
    pmo, _, reviewer, project, quote, batch, _, invoice, _ = financial_project(paid=False)
    receipt = SettlementReceipt.objects.create(
        project=project,
        amount="100.00",
        actor=reviewer,
        evidence_url="https://example.com/transfer",
        reason="预收",
        received_on=invoice["issued_on"],
        reference="INTERNAL:review",
        idempotency_key="quotation-transfer:review",
        request_hash="review",
        source_kind="INTERNAL_TRANSFER",
    )
    services.settlement_allocate_receipt(
        actor,
        receipt.pk,
        dict(
            version=receipt.version,
            allocations=[
                dict(receivable_id=invoice["allocations"][0]["receivable_id"], amount="100.00")
            ],
        ),
    )
    line = receipt.allocations.get()
    with pytest.raises(HttpError):
        services.settlement_reverse_allocation(actor, line.pk, reverse_payload(line.version))
    amend(pmo, project, quote, batch, "80.00")
    assert services.settlement_receipt_detail(actor, receipt.pk)["allocations"][0]["can_reverse"]
    result = services.settlement_reverse_allocation(actor, line.pk, reverse_payload(line.version))
    assert result["unallocated_amount"] == "100.00" and result["status"] == "POSTED"
    assert not receipt.allocations.filter(status="POSTED").exists()
    assert not CashJournalEntry.objects.exists()
    line.refresh_from_db()
    with pytest.raises(HttpError):
        services.settlement_reverse_allocation(actor, line.pk, reverse_payload(line.version))
