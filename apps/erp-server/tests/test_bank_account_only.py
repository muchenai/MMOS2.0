from datetime import date
from decimal import Decimal

import pytest
from ninja.errors import HttpError
from tests.test_bank_accounts import actor as actor
from tests.test_bank_accounts import opened

from modules.annotation import services
from modules.annotation.models.banking import Bank, BankAccount, BankAccountMode
from modules.annotation.models.cash_journal import CashJournalEntry

pytestmark = pytest.mark.django_db


def test_opened_account_posts_without_global_activation(actor):
    row = opened(actor)
    pending = BankAccount.objects.create(
        bank_id=row["bank_id"], name="未确认", holder_name="公司", account_number="0002"
    )
    entry = services.post_bank_import_entry(
        actor,
        account=BankAccount.objects.get(pk=row["id"]),
        transaction_at=date(2026, 1, 2),
        income=Decimal("20"),
        expense=Decimal("0"),
        counterparty_name="客户",
        summary="收入",
        transaction_reference="",
        source_key="independent",
    )
    assert entry.bank_account_id == row["id"]
    assert not BankAccountMode.objects.exists()
    with pytest.raises(HttpError, match="期初"):
        services.bank_account_for_cash(actor, pending.pk, date(2026, 1, 2))
    with pytest.raises(HttpError):
        services.bank_account_for_cash(actor, None, date(2026, 1, 2))
    assert services.bank_balances(actor)["total_balance"] is None


def test_banks_aggregate_accounts_without_global_date(actor):
    row = opened(actor)
    bank = Bank.objects.get(pk=row["bank_id"])
    BankAccount.objects.create(
        bank=bank,
        name="二户",
        holder_name="公司",
        account_number="2",
        opening_date=date(2026, 2, 1),
        opening_amount=Decimal("30"),
        status="DISABLED",
    )
    other = Bank.objects.create(name="另一银行")
    BankAccount.objects.create(
        bank=other,
        name="三户",
        holder_name="公司",
        account_number="3",
        opening_date=date(2026, 3, 1),
        opening_amount=Decimal("70"),
    )
    result = services.bank_balances(actor)
    assert result["total_balance"] == "200.00"
    assert {r["bank_id"]: r["current_balance"] for r in result["banks"]} == {
        bank.pk: "130.00",
        other.pk: "70.00",
    }


def test_missing_opening_rejected_before_creating_cash(actor):
    row = opened(actor)
    with pytest.raises(HttpError, match="期初"):
        services.bank_account_for_cash(actor, row["id"], date(2025, 12, 31))
    assert CashJournalEntry.objects.count() == 0


def test_legacy_opening_never_enters_new_bank_total(actor):
    from modules.annotation.models.cash_balance import CashBook

    opened(actor)
    CashBook.objects.update_or_create(
        pk=1, defaults={"opening_date": date(2026, 1, 1), "opening_amount": Decimal("99999")}
    )
    assert services.bank_balances(actor)["total_balance"] == "100.00"
    assert services.cash_balance(actor)["current_balance"] == "100.00"
    assert services.legacy_cash_balance(actor)["current_balance"] == "99999.00"
    for method in (
        services.preview_cash_opening,
        services.confirm_cash_opening,
        services.cash_reconcile_balance,
    ):
        with pytest.raises(HttpError, match="只读"):
            method(actor, {})


def test_posted_account_opening_date_cannot_move_and_no_account_cannot_write(actor):
    def income():
        return dict(
            business_date="2026-03-01",
            payer="银行",
            summary="利息",
            income="1.00",
            purpose="INTEREST_INCOME",
            evidence_reference="凭证",
            idempotency_key="manual",
        )

    row = opened(actor)
    with pytest.raises(HttpError, match="账户"):
        services.cash_create_entry(actor, income())
    services.cash_create_entry(actor, {**income(), "bank_account_id": row["id"]})
    with pytest.raises(HttpError, match="期初日期"):
        services.bank_account_opening(
            actor,
            row["id"],
            dict(
                opening_date="2026-02-01",
                opening_amount="100",
                reason="修正",
                evidence_reference="单据",
                version=row["version"],
                idempotency_key="move",
            ),
        )


def test_account_maintenance_does_not_grant_opening(actor):
    from django.contrib.auth.models import Permission
    from django.core.exceptions import PermissionDenied

    from modules.iam.models import User

    row = opened(actor)
    user = User.objects.create_user(username="maintainer")
    user.user_permissions.add(
        *Permission.objects.filter(
            codename__in=["access_finance_workspace", "view_bank_accounts", "manage_bank_accounts"]
        )
    )
    with pytest.raises(PermissionDenied):
        services.bank_account_opening(user, row["id"], {})


def test_legacy_nonbank_channel_is_explicit_audited_and_never_summed(actor):
    from tests.test_cash_journal import legacy

    account = opened(actor)
    old = legacy(actor, key="cash-old", income="25", expense="0")
    result = services.classify_legacy_cash(
        actor, old.pk, dict(kind="CASH", version=1, reason="核对原凭证", idempotency_key="channel")
    )
    assert result["legacy_funds_kind"] == "CASH"
    assert services.cash_entries(actor, unassigned=True, legacy_funds_kind="CASH")["total"] == 1
    assert (
        services.cash_entries(actor, unassigned=True, legacy_funds_kind="UNASSIGNED")["total"] == 0
    )
    with pytest.raises(HttpError):
        services.assign_cash_bank_account(
            actor,
            old.pk,
            dict(account_id=account["id"], version=2, reason="不能误归属", idempotency_key="bad"),
        )
    assert services.bank_balances(actor)["total_balance"] == "100.00"


def test_internal_transfer_does_not_hide_bank_fee(actor):
    a = opened(actor)
    b = BankAccount.objects.create(
        bank_id=a["bank_id"],
        name="第二户",
        holder_name="公司",
        account_number="fees-two",
        opening_date=date(2026, 1, 1),
        opening_amount=Decimal("0"),
    )

    def post(account_id, income, expense, key):
        return services.post_bank_import_entry(
            actor,
            account=BankAccount.objects.get(pk=account_id),
            transaction_at=date(2026, 1, 2),
            income=Decimal(income),
            expense=Decimal(expense),
            counterparty_name="公司",
            summary="测试资金",
            transaction_reference="",
            source_key=key,
        )

    outgoing = post(a["id"], "0", "20", "out")
    incoming = post(b.pk, "20", "0", "in")
    post(a["id"], "0", "1", "fee")
    services.bank_transfer_create(
        actor,
        dict(
            outgoing_entry_id=outgoing.pk,
            incoming_entry_id=incoming.pk,
            outgoing_version=1,
            incoming_version=1,
            idempotency_key="pair-fee",
        ),
    )
    summary = services.bank_balances(actor)
    assert summary["total_balance"] == "99.00"
    assert summary["period_income"] == "0.00" and summary["period_expense"] == "1.00"
    assert summary["banks"][0]["period_expense"] == "21.00"
    assert services.cash_entries(actor, bank_id=a["bank_id"])["total"] == 3


def test_archive_migration_only_marks_cutoff_without_assigning_money(actor):
    import importlib
    from types import SimpleNamespace

    from django.apps import apps
    from django.db import connection
    from tests.test_cash_journal import legacy

    from modules.annotation.models.cash_balance import CashBook

    row = legacy(actor, income="25", expense="0")
    book = CashBook.objects.create(
        pk=1, opening_date=date(2026, 1, 1), opening_amount=Decimal("500")
    )
    migration = importlib.import_module("modules.annotation.migrations.0134_archive_company_cash")
    migration.archive_legacy_book(apps, SimpleNamespace(connection=connection))
    row.refresh_from_db()
    book.refresh_from_db()
    assert book.archived_through_entry_id == row.pk
    assert book.opening_amount == Decimal("500")
    assert row.bank_account_id is None and row.legacy_funds_kind == "UNASSIGNED"
    assert not BankAccount.objects.exists()
