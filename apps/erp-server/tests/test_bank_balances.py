"""Statement order never changes per-account running cash."""

from datetime import datetime

import pytest
from django.utils import timezone
from tests.test_bank_accounts import actor as actor
from tests.test_bank_accounts import opened

from modules.annotation import services
from modules.annotation.models.bank_imports import BankImportBatch, BankImportRow
from modules.annotation.models.banking import BankAccount
from modules.annotation.models.cash_journal import CashJournalEntry

pytestmark = pytest.mark.django_db


def test_running_balance_uses_transaction_times_across_reverse_imports(actor):
    row = opened(actor)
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
    bank = BankAccount.objects.get(pk=row["id"])
    batch = BankImportBatch.objects.create(
        account=bank,
        file_hash="reversed",
        source_path="test",
        original_name="synthetic.xlsx",
        format="CMB",
        status="CONFIRMED",
        created_by=actor,
        confirmed_by=actor,
        confirmed_at=timezone.now(),
    )
    entries = []
    for n, hour, amount in ((1, 15, "20.00"), (2, 9, "10.00"), (3, 8, "5.00")):
        entry = CashJournalEntry.objects.create(
            bank_account=bank,
            business_date="2026-01-02",
            payer="客户",
            summary="收入",
            income=amount,
            expense="0.00",
            purpose="UNCLASSIFIED",
            source_kind="BANK_IMPORT",
            inclusion_state="POSTED",
            created_by=actor,
            idempotency_key=f"time-{n}",
            request_hash="test",
        )
        BankImportRow.objects.create(
            batch=batch,
            row_number=n,
            raw={},
            transaction_at=timezone.make_aware(datetime(2026, 1, 2, hour)),
            income=amount,
            status="POSTED",
            entry=entry,
        )
        entries.append(entry)
    result = services.cash_entries(actor)
    balances = {i["id"]: i["account_balance"] for i in result["items"]}
    assert balances == {entries[0].pk: "135.00", entries[1].pk: "115.00", entries[2].pk: "105.00"}
    assert result["items"][0]["bank_import_batch_id"] == batch.pk


def test_cash_options_keep_legacy_cash_read_without_bank_management(actor):
    from django.contrib.auth.models import Permission

    from modules.iam.models import User

    reader = User.objects.create_user(username="cash-options-reader")
    reader.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_cash_journal")
    )
    value = services.bank_account_options(reader)
    assert value["account_mode_active"] is False
    assert value["items"] == []


def test_cash_history_account_options_include_inactive_without_management(actor):
    from django.contrib.auth.models import Permission
    from ninja.testing import TestClient

    from modules.annotation.bank_api import router
    from modules.annotation.models.banking import Bank
    from modules.iam.models import User

    active = opened(actor)
    bank = BankAccount.objects.get(pk=active["id"]).bank
    closed = BankAccount.objects.create(
        bank=bank, name="已关闭", holder_name="测试公司", account_number="0002", status="CLOSED"
    )
    disabled_bank = Bank.objects.create(name="停用银行", is_active=False)
    disabled = BankAccount.objects.create(
        bank=disabled_bank, name="停用银行账户", holder_name="测试公司", account_number="0003"
    )
    reader = User.objects.create_user(username="cash-history-options-reader")
    for app, code in (
        ("annotation", "view_cash_journal"),
        ("iam", "fin_bank_name_view"),
    ):
        reader.user_permissions.add(
            Permission.objects.get(content_type__app_label=app, codename=code)
        )
    client = TestClient(router)
    current = client.get("/bank-account-options", auth=reader)
    assert current.status_code == 200
    assert [item["id"] for item in current.json()["items"]] == [active["id"]]
    history = client.get("/bank-account-options?include_inactive=true", auth=reader)
    assert history.status_code == 200
    data = history.json()
    assert data["count"] == 3
    assert [item["id"] for item in data["items"]] == [active["id"], closed.pk, disabled.pk]
    assert data["items"][1]["name"] == "已关闭"
    assert all(item["account_number"] is None for item in data["items"])
    page = client.get("/bank-account-options?include_inactive=true&offset=1&limit=1", auth=reader)
    assert page.json()["count"] == 3
    assert [item["id"] for item in page.json()["items"]] == [closed.pk]


@pytest.mark.django_db(transaction=True)
def test_bank_balance_waits_for_cash_mutation_snapshot(actor):
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    from threading import Event

    from django.db import close_old_connections, transaction

    from modules.annotation.use_cases.banking.accounts import lock_banking

    row = opened(actor)
    locked, release, reader_started = Event(), Event(), Event()

    def writer():
        close_old_connections()
        try:
            with transaction.atomic():
                lock_banking()
                locked.set()
                assert release.wait(10)
                BankAccount.objects.filter(pk=row["id"]).update(opening_amount="120.00")
        finally:
            close_old_connections()

    def reader():
        close_old_connections()
        try:
            reader_started.set()
            return services.bank_balances(actor)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        mutation = executor.submit(writer)
        assert locked.wait(10)
        snapshot = executor.submit(reader)
        assert reader_started.wait(10)
        try:
            with pytest.raises(TimeoutError):
                snapshot.result(timeout=0.3)
        finally:
            release.set()
        mutation.result(timeout=10)
        assert snapshot.result(timeout=10)["total_balance"] == "120.00"
