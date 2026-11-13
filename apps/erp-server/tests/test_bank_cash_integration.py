"""Every actual-cash path carries its selected company bank account."""

from datetime import date

import pytest
from ninja.errors import HttpError
from tests.test_bank_accounts import opened
from tests.test_cash_adjustments import miscellaneous
from tests.test_finance_1030_cash import debts as debts
from tests.test_finance_1030_cash import finance as finance
from tests.test_finance_1030_cash import invoice_payload

from modules.annotation import services
from modules.annotation.models.cash_journal import CashJournalEntry

pytestmark = pytest.mark.django_db


def active_account(actor):
    row = opened(actor, amount="1000.00")
    services.bank_balances_activate(
        actor,
        dict(
            opening_date="2026-01-01",
            version=0,
            reason="启用",
            evidence_reference="test",
            idempotency_key="activate",
        ),
    )
    return row


def test_manual_and_actual_refund_require_account_and_preserve_it(finance):
    account = active_account(finance)
    with pytest.raises(HttpError):
        services.cash_create_entry(finance, miscellaneous(bank_account_id=None))
    row = services.cash_create_entry(finance, miscellaneous(bank_account_id=account["id"]))
    command = dict(
        version=1,
        kind="REFUND",
        business_date=date(2026, 1, 3),
        amount="20.00",
        summary="退回",
        reason="退回",
        evidence_reference="test",
        idempotency_key="refund",
    )
    with pytest.raises(HttpError):
        services.cash_refund_entry(finance, row["id"], command)
    result = services.cash_refund_entry(
        finance, row["id"], dict(command, bank_account_id=account["id"])
    )
    assert result["bank_account_id"] == account["id"]
    assert services.bank_balances(finance)["total_balance"] == "970.00"


def test_invoice_receipt_carries_account_without_second_cash(finance, debts):
    account = active_account(finance)
    debt = debts[0]
    invoice = debt.invoice_allocation.invoice
    command = invoice_payload(debt, "100.00", bank_account_id=None)
    with pytest.raises(HttpError):
        services.register_invoice_receipt(finance, invoice.pk, command)
    services.register_invoice_receipt(
        finance, invoice.pk, dict(command, bank_account_id=account["id"])
    )
    entry = CashJournalEntry.objects.get()
    assert entry.bank_account_id == account["id"] and entry.income == 100
    assert services.bank_balances(finance)["total_balance"] == "1100.00"


def test_disabled_account_and_pre_cutoff_cash_fail_atomically(finance):
    account = active_account(finance)
    with pytest.raises(HttpError):
        services.cash_create_entry(
            finance, dict(miscellaneous(bank_account_id=account["id"]), business_date="2025-12-31")
        )
    services.bank_account_update(finance, account["id"], dict(version=2, status="DISABLED"))
    with pytest.raises(HttpError):
        services.cash_create_entry(finance, miscellaneous(bank_account_id=account["id"]))
    assert CashJournalEntry.objects.count() == 0
