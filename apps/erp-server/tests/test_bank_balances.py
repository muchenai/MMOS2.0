"""Statement order never changes per-account running cash."""

from datetime import datetime

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests.test_bank_accounts import actor as actor
from tests.test_bank_accounts import opened

from modules.annotation import services
from modules.annotation.models.bank_imports import BankImportBatch, BankImportRow
from modules.annotation.models.banking import BankAccount
from modules.annotation.models.cash_journal import CashJournalEntry

pytestmark = pytest.mark.django_db


def test_granular_balance_capabilities_reuse_only_current_actor_context(settings):
    from django.core.exceptions import PermissionDenied

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.annotation.use_cases.operations.cash_balance import balance_capabilities
    from modules.iam.services import require_finance_workspace

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="granular-balance")
    other, _ = create_ready_actor(settings, suffix="other-balance")
    grant_operation(person, "iam.access_finance")
    view_grant = grant_operation(person, "annotation.view_cash_balance")
    context = require_finance_workspace(actor)
    with CaptureQueriesContext(connection) as queries:
        assert balance_capabilities(actor, context=context)["can_view_balance"]
    assert len(queries) == 0
    with pytest.raises(PermissionDenied):
        balance_capabilities(other, context=context)
    view_grant.delete()
    assert not balance_capabilities(actor)["can_view_balance"]


def test_legacy_balance_capabilities_observe_revocation_on_reused_actor(settings):
    from django.contrib.auth.models import Permission

    from granular_helpers import create_ready_actor
    from modules.annotation.use_cases.operations.cash_balance import balance_capabilities

    actor, _ = create_ready_actor(settings, suffix="legacy-balance")
    view = Permission.objects.get(
        content_type__app_label="annotation", codename="view_cash_balance"
    )
    actor.user_permissions.add(view)
    assert actor.has_perm("annotation.view_cash_balance")
    assert balance_capabilities(actor)["can_view_balance"]
    actor.user_permissions.remove(view)
    assert not balance_capabilities(actor)["can_view_balance"]


def test_paginated_running_balances_use_only_relevant_accounts_and_batch_import_checks(actor):
    from datetime import date

    from modules.annotation.models.banking import Bank, BankReconciliation
    from modules.annotation.use_cases.banking.balances import ledger
    from modules.annotation.use_cases.operations.cash_commands import command_hash

    bank = Bank.objects.create(name="余额分页")

    def seed(index, day):
        account = BankAccount.objects.create(
            bank=bank,
            name=str(index),
            account_number=str(index),
            holder_name="测试",
            opening_date=date(2026, 1, 1),
            opening_amount=100,
        )
        for suffix, business_date, amount in (("prior", date(2026, 2, 1), 7), ("page", day, 15)):
            CashJournalEntry.objects.create(
                bank_account=account,
                business_date=business_date,
                income=amount,
                expense=0,
                created_by=actor,
                idempotency_key=f"page-{index}-{suffix}",
                request_hash="test",
                inclusion_state="POSTED",
            )
        return account

    day = date(2026, 10, 15)
    first = seed(1, day)

    def read_page():
        with CaptureQueriesContext(connection) as queries:
            result = services.cash_entries(actor, date_from=day, date_to=day, limit=20)
        return result["items"], len(queries)

    rows, baseline = read_page()
    assert [(r["balance_before"], r["balance"]) for r in rows] == [("107.00", "122.00")]
    for index in range(2, 7):
        seed(index, date(2026, 3, 1))
    rows, unrelated = read_page()
    assert unrelated == baseline, (baseline, unrelated)
    assert rows[0]["bank_account_id"] == first.pk

    def gap(account, index):
        return BankImportBatch.objects.create(
            account=account,
            file_hash=f"gap-{index}",
            source_path="test",
            original_name="test",
            format="CMB",
            status="CONFIRMED",
            completeness_pending=True,
            created_by=actor,
            confirmed_by=actor,
            confirmed_at=timezone.now(),
        )

    gap(first, 1)
    rows, one_gap = read_page()
    assert rows[0]["balance_status"] == "PENDING_REVIEW" and rows[0]["balance"] is None
    for index in range(7, 12):
        account = seed(index, day)
        gap(account, index)
        gap(account, index + 20)
    rows, many_gaps = read_page()
    assert len(rows) == 6 and all(r["balance_status"] == "PENDING_REVIEW" for r in rows)
    assert many_gaps == one_gap, (one_gap, many_gaps)
    print(
        f"journal page queries: base={baseline}, unrelated={unrelated}, gaps={one_gap}/{many_gaps}"
    )

    BankReconciliation.objects.create(
        account=first,
        account_version=first.version,
        ledger_digest=command_hash(ledger(first)),
        as_of_date=timezone.localdate(),
        difference=0,
        actual_balance=122,
        system_balance=122,
        actor=actor,
        reason="覆盖批次",
        evidence_reference="test",
    )
    rows, _ = read_page()
    assert [row["balance"] for row in rows if row["bank_account_id"] == first.pk] == ["122.00"]
    assert all(row["balance"] is None for row in rows if row["bank_account_id"] != first.pk)
    CashJournalEntry.objects.filter(bank_account=first, business_date__lt=day).update(version=2)
    rows, _ = read_page()
    assert all(row["balance_status"] == "PENDING_REVIEW" for row in rows)


@pytest.mark.parametrize("sign", [1, -1])
def test_reconciliation_checks_signed_difference_before_writing(actor, sign):
    from decimal import Decimal

    from ninja.errors import HttpError

    maximum = Decimal("9999999999999999.99")
    row = opened(actor, amount="1.00")
    # 16-digit reconciliation input is rejected by the business-cap schema.
    with pytest.raises(HttpError) as capped:
        services.bank_reconcile(
            actor,
            row["id"],
            dict(
                version=row["version"],
                as_of_date="2026-01-02",
                actual_balance=str(-sign * maximum),
                reason="核对余额",
                evidence_reference="测试回单",
                idempotency_key="signed-difference-capped",
            ),
        )
    assert capped.value.status_code == 422

    # Historical ORM balances near 16 digits still enforce MAX_RECONCILIATION_AMOUNT on difference.
    BankAccount.objects.filter(pk=row["id"]).update(opening_amount=sign * maximum)
    data = dict(
        version=row["version"],
        as_of_date="2026-01-02",
        actual_balance=str(-sign * Decimal("0.01")),
        reason="核对余额",
        evidence_reference="测试回单",
        idempotency_key="signed-difference",
    )
    with pytest.raises(HttpError, match="核对差额") as overflow:
        services.bank_reconcile(actor, row["id"], data)
    assert overflow.value.status_code == 422
    assert services.bank_reconciliations(actor, row["id"])["count"] == 0
    assert not CashJournalEntry.objects.exists()

    # 同一请求键可在纠正一分钱后重试，两端的合法差额均可精确保存。
    data["actual_balance"] = "0.00"
    result = services.bank_reconcile(actor, row["id"], data)
    assert result["difference"] == str(-sign * maximum)
    assert result["actual_balance"] == "0.00"
    assert services.bank_reconcile(actor, row["id"], data)["id"] == result["id"]
    assert services.bank_reconciliations(actor, row["id"])["count"] == 1


def test_reconciliation_checks_accumulated_system_balance_even_when_difference_fits(actor):
    from decimal import Decimal

    from ninja.errors import HttpError

    row = opened(actor, amount="1.00")
    # Opening balance above 12 integer digits is rejected at the schema boundary.
    with pytest.raises(HttpError) as capped:
        services.bank_account_opening(
            actor,
            row["id"],
            dict(
                version=row["version"],
                opening_date="2026-01-01",
                opening_amount="9999999999999999.99",
                reason="超大期初",
                evidence_reference="test",
                idempotency_key="open-capped",
            ),
        )
    assert capped.value.status_code == 422

    BankAccount.objects.filter(pk=row["id"]).update(opening_amount=Decimal("9999999999999999.99"))
    entry = CashJournalEntry.objects.create(
        bank_account_id=row["id"],
        business_date="2026-01-02",
        income="0.01",
        created_by=actor,
        idempotency_key="last-cent",
        request_hash="test",
        inclusion_state="POSTED",
    )
    with pytest.raises(HttpError, match="账面余额") as overflow:
        services.bank_reconcile(
            actor,
            row["id"],
            dict(
                version=row["version"],
                as_of_date="2026-01-02",
                actual_balance="0.00",
                reason="核对余额",
                evidence_reference="测试回单",
                idempotency_key="large-ledger",
            ),
        )
    assert overflow.value.status_code == 409
    assert services.bank_reconciliations(actor, row["id"])["count"] == 0
    assert list(CashJournalEntry.objects.values_list("pk", flat=True)) == [entry.pk]


@pytest.mark.parametrize(
    "bad_amount",
    ["-0", "-0.0", "-0.00", "00010.50", "-00010.50", "1000000000000.00", "-1000000000000.00"],
)
def test_bank_money_rejects_negative_zero_leading_zeros_and_over_business_cap(actor, bad_amount):
    from ninja.errors import HttpError

    row = opened(actor, amount="100.00")
    with pytest.raises(HttpError) as opening_exc:
        services.bank_account_opening(
            actor,
            row["id"],
            dict(
                version=row["version"],
                opening_date="2026-01-01",
                opening_amount=bad_amount,
                reason="校验边界",
                evidence_reference="test",
                idempotency_key=f"bad-open-{bad_amount}",
            ),
        )
    assert opening_exc.value.status_code == 422
    with pytest.raises(HttpError) as rec_exc:
        services.bank_reconcile(
            actor,
            row["id"],
            dict(
                version=row["version"],
                as_of_date="2026-01-02",
                actual_balance=bad_amount,
                reason="校验边界",
                evidence_reference="test",
                idempotency_key=f"bad-rec-{bad_amount}",
            ),
        )
    assert rec_exc.value.status_code == 422


def test_new_reconciliation_cannot_validate_an_earlier_opening_amount(actor):
    from modules.annotation.use_cases.banking.balances import calculate_account

    row = opened(actor)
    old = BankAccount.objects.get(pk=row["id"])
    BankImportBatch.objects.create(
        account=old,
        file_hash="gap-opening-version",
        source_path="test",
        original_name="test",
        format="CMB",
        status="CONFIRMED",
        completeness_pending=True,
        created_by=actor,
        confirmed_by=actor,
        confirmed_at=timezone.now(),
    )
    assert calculate_account(old)["current_balance"] is None
    services.bank_account_opening(
        actor,
        old.pk,
        dict(
            version=old.version,
            opening_date=old.opening_date,
            opening_amount="200.00",
            reason="Correct opening",
            evidence_reference="statement",
            idempotency_key="new-opening",
        ),
    )
    new = BankAccount.objects.get(pk=old.pk)
    services.bank_reconcile(
        actor,
        new.pk,
        dict(
            version=new.version,
            as_of_date=timezone.localdate(),
            actual_balance="200.00",
            reason="Current statement",
            evidence_reference="statement",
            idempotency_key="new-reconciliation",
        ),
    )
    assert calculate_account(new)["current_balance"] == "200.00"
    assert calculate_account(old)["current_balance"] is None


def test_running_balance_uses_transaction_times_across_reverse_imports(actor):
    row = opened(actor)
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
    middle = services.cash_entries(actor, offset=1, limit=1)["items"][0]
    assert (middle["id"], middle["balance_before"], middle["balance"]) == (
        entries[1].pk,
        "105.00",
        "115.00",
    )
    manual = CashJournalEntry.objects.create(
        bank_account=bank,
        business_date="2026-01-02",
        income=1,
        created_by=actor,
        idempotency_key="date-only",
        request_hash="test",
        inclusion_state="POSTED",
    )
    timed = services.cash_entry(actor, entries[1].pk)
    assert (timed["balance_status"], timed["balance"]) == ("TIME_UNCERTAIN", None)
    undated = services.cash_entry(actor, manual.pk)
    assert undated["balance_status"] == "TIME_UNCERTAIN" and undated["balance"] is None
    manual.business_date = "2026-01-05"
    manual.inclusion_state = "PENDING_REVIEW"
    manual.save()
    timed = services.cash_entry(actor, entries[1].pk)
    assert (timed["balance_status"], timed["balance"]) == ("PENDING_REVIEW", None)


def test_cash_options_keep_legacy_cash_read_without_bank_management(actor):
    from django.contrib.auth.models import Permission

    from modules.iam.models import User

    reader = User.objects.create_user(username="cash-options-reader")
    reader.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_cash_journal")
    )
    value = services.bank_account_options(reader)
    assert "account_mode_active" not in value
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
def test_bank_balance_read_does_not_wait_for_cash_mutation(actor):
    from concurrent.futures import ThreadPoolExecutor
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
                BankAccount.objects.filter(pk=row["id"]).update(opening_amount="120.00")
                locked.set()
                assert release.wait(10)
        finally:
            close_old_connections()

    def reader():
        close_old_connections()
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SET LOCAL lock_timeout = '300ms'")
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
            snapshot_result = snapshot.result(timeout=5)
            assert not mutation.done()
            assert snapshot_result["total_balance"] == "100.00"
        finally:
            release.set()
        mutation.result(timeout=10)
