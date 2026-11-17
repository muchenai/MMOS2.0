"""Real journal integration with synthetic statement bytes and disposable storage."""

from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from ninja.errors import HttpError
from tests.test_bank_statement_parsers import ICBC, RURAL, workbook

from modules.annotation import services
from modules.annotation.models.cash_journal import CashJournalAllocation, CashJournalEntry
from modules.iam.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture
def actor(settings, tmp_path):
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = str(tmp_path)
    return User.objects.create_superuser(username="bank-import")


@pytest.fixture
def account(actor):
    from modules.annotation.models.banking import Bank, BankAccount

    bank = Bank.objects.create(name="测试银行")
    return BankAccount.objects.create(
        bank=bank,
        name="测试户",
        holder_name="测试公司",
        account_number="000999",
        opening_date=date(2026, 1, 1),
        opening_amount=Decimal("100.00"),
        opening_version=1,
    )


def activate(actor):
    from modules.annotation.models.banking import BankAccountMode

    BankAccountMode.objects.update_or_create(
        pk=1, defaults={"opening_date": date(2026, 1, 1), "version": 1, "actor": actor}
    )


def preview(actor, account, *, key="preview", reference="r1", amount="10.00", suffix=""):
    source = workbook(
        RURAL,
        [
            [
                1,
                reference,
                "20261101",
                "CNY",
                amount,
                "",
                "110.00",
                "000999",
                "",
                "测试方",
                "00123",
                "",
                "",
                "",
                "测试" + suffix,
            ]
        ],
    )
    return services.bank_import_preview(
        actor, account.pk, SimpleUploadedFile("synthetic.xlsx", source), idempotency_key=key
    )


def confirm(actor, batch, *, action="POST", key="confirm", entry_id=None, reason=""):
    return services.bank_import_confirm(
        actor,
        batch["id"],
        {
            "version": batch["version"],
            "idempotency_key": key,
            "decisions": [
                {"row_id": row["id"], "action": action, "entry_id": entry_id, "reason": reason}
                for row in batch["rows"]
            ],
        },
    )


def test_import_public_services_exist():
    assert hasattr(services, "bank_import_preview"), "Bank import lifecycle service is required"


def test_preview_retains_source_and_replays_file_without_cash(actor, account):
    from modules.annotation.models.bank_imports import BankImportBatch

    batch = preview(actor, account)
    path = BankImportBatch.objects.get(pk=batch["id"]).source_path
    with default_storage.open(path, "rb") as original:
        content = original.read()
    same = services.bank_import_preview(
        actor, account.pk, SimpleUploadedFile("synthetic.xlsx", content), idempotency_key="retry"
    )
    assert same["id"] == batch["id"]
    assert batch["rows"][0]["status"] == "READY"
    assert not CashJournalEntry.objects.exists()
    response = services.bank_import_source(actor, batch["id"])
    assert b"".join(response.streaming_content).startswith(b"PK")
    assert default_storage.exists(BankImportBatch.objects.get(pk=batch["id"]).source_path)
    response.file_to_stream.close()


def test_post_requires_account_opening_and_is_atomic_idempotent(actor, account):
    original_date, original_amount = account.opening_date, account.opening_amount
    account.opening_date = account.opening_amount = None
    account.save()
    batch = preview(actor, account)
    assert batch["opening_confirmed"] is False
    with pytest.raises(HttpError, match="期初"):
        confirm(actor, batch)
    assert not CashJournalEntry.objects.exists()
    account.opening_date, account.opening_amount = original_date, original_amount
    account.save()
    result = confirm(actor, batch)
    assert result["status"] == "CONFIRMED"
    assert CashJournalEntry.objects.count() == 1
    entry = CashJournalEntry.objects.get()
    assert entry.source_kind == "BANK_IMPORT" and entry.purpose == "UNCLASSIFIED"
    assert not entry.allocations.exists()
    assert confirm(actor, batch)["id"] == result["id"]
    assert CashJournalEntry.objects.count() == 1
    with pytest.raises(HttpError):
        confirm(actor, batch, key="stale")


def test_strong_identity_overlap_and_conflict_cannot_post(actor, account):
    activate(actor)
    confirm(actor, preview(actor, account))
    overlap = preview(actor, account, key="overlap", suffix="另一个导出")
    assert overlap["rows"][0]["status"] == "CONFLICT"
    with pytest.raises(HttpError):
        confirm(actor, overlap, key="conflict")
    skipped = confirm(actor, overlap, action="SKIP", reason="核对冲突", key="skip")
    assert skipped["rows"][0]["status"] == "SKIPPED"
    assert CashJournalEntry.objects.count() == 1


def test_weak_duplicate_requires_explicit_post_reason(actor, account):
    activate(actor)
    content = workbook(
        ICBC, [["重复", "00123", "2026-11-01 09:00:00", "10", "", "110", "甲", "", "测试", ""]]
    )
    first = services.bank_import_preview(
        actor,
        account.pk,
        SimpleUploadedFile("one.xlsx", content),
        idempotency_key="one",
    )
    confirm(actor, first)
    content2 = workbook(
        ICBC, [["其他凭证", "00123", "2026-11-01 09:00:00", "10", "", "110", "甲", "", "测试", ""]]
    )
    second = services.bank_import_preview(
        actor,
        account.pk,
        SimpleUploadedFile("two.xlsx", content2),
        idempotency_key="two",
    )
    assert second["rows"][0]["status"] == "SUSPECT"
    with pytest.raises(HttpError):
        confirm(actor, second, key="weak")
    confirm(actor, second, key="weak-reason", reason="独立交易已核实")
    assert CashJournalEntry.objects.count() == 2


def test_matching_existing_cash_adds_provenance_without_cash_effect(actor, account):
    activate(actor)
    entry = CashJournalEntry.objects.create(
        bank_account=account,
        business_date=date(2026, 11, 1),
        payer="甲",
        summary="手工记录",
        income="10",
        expense="0",
        status="ACTIVE",
        inclusion_state="POSTED",
        source_kind="MANUAL",
        created_by=actor,
        idempotency_key="manual",
        request_hash="synthetic",
    )
    batch = preview(actor, account)
    assert entry.pk in batch["rows"][0]["candidate_entry_ids"]
    result = confirm(actor, batch, action="MATCH", entry_id=entry.pk)
    assert result["rows"][0]["entry_id"] == entry.pk
    assert result["rows"][0]["status"] == "MATCHED"
    assert CashJournalEntry.objects.count() == 1
    cancelled = services.bank_import_cancel(
        actor,
        result["id"],
        {"version": result["version"], "idempotency_key": "cancel", "reason": "来源撤销"},
    )
    entry.refresh_from_db()
    assert cancelled["status"] == "CANCELLED" and entry.status == "ACTIVE"


def test_linked_post_cannot_cancel_and_unlinked_cancel_keeps_identity(actor, account):
    activate(actor)
    result = confirm(actor, preview(actor, account))
    entry = CashJournalEntry.objects.get()
    allocation = CashJournalAllocation.objects.create(
        entry=entry, category="测试", object_key="test", amount="1"
    )
    data = {"version": result["version"], "idempotency_key": "cancel", "reason": "测试撤销"}
    with pytest.raises(HttpError):
        services.bank_import_cancel(actor, result["id"], data)
    allocation.delete()
    services.bank_import_cancel(actor, result["id"], data)
    entry.refresh_from_db()
    assert entry.status == "VOIDED"
    overlap = preview(actor, account, key="new-file", suffix="另一个文件")
    assert overlap["rows"][0]["status"] == "CONFLICT"


def test_source_is_separately_permission_protected(actor, account):
    batch = preview(actor, account)
    denied = User.objects.create_user(username="bank-denied")
    with pytest.raises(PermissionDenied):
        services.bank_import_source(denied, batch["id"])


def test_preview_query_count_does_not_scale_with_rows(actor, account):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    counts = []
    for size in (10, 100):
        source = workbook(
            RURAL,
            [
                [
                    i,
                    f"ref-{size}-{i}",
                    "20261101",
                    "CNY",
                    "10",
                    "",
                    str(100 + i * 10),
                    "000999",
                    "",
                    "测试方",
                    "00123",
                    "",
                    "",
                    "",
                    f"测试{i}",
                ]
                for i in range(size)
            ],
        )
        with CaptureQueriesContext(connection) as queries:
            services.bank_import_preview(
                actor,
                account.pk,
                SimpleUploadedFile("scale.xlsx", source),
                idempotency_key=f"scale-{size}",
            )
        counts.append(len(queries))
    assert counts[1] <= counts[0] + 10


def test_history_query_count_does_not_scale_with_batches(actor, account):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    for index in range(10):
        preview(actor, account, key=f"history-{index}", reference=f"history-{index}")
    counts = []
    for limit in (1, 10):
        with CaptureQueriesContext(connection) as queries:
            page = services.bank_imports(actor, limit=limit)
        counts.append(len(queries))
        assert page["count"] == 10
        assert all(item["source_count"] == 1 and not item["rows"] for item in page["items"])
    assert counts[1] <= counts[0] + 5


def test_atomic_confirmation_rolls_back_earlier_row_if_later_decision_invalid(actor, account):
    activate(actor)
    source = workbook(
        RURAL,
        [
            [
                i,
                f"atomic-{i}",
                "20261101",
                "CNY",
                "10",
                "",
                str(100 + i * 10),
                "000999",
                "",
                "测试方",
                "00123",
                "",
                "",
                "",
                f"测试{i}",
            ]
            for i in (1, 2)
        ],
    )
    batch = services.bank_import_preview(
        actor, account.pk, SimpleUploadedFile("atomic.xlsx", source), idempotency_key="atomic"
    )
    with pytest.raises(HttpError):
        services.bank_import_confirm(
            actor,
            batch["id"],
            {
                "version": 1,
                "idempotency_key": "atomic-confirm",
                "decisions": [
                    {"row_id": batch["rows"][0]["id"], "action": "POST"},
                    {"row_id": batch["rows"][1]["id"], "action": "SKIP", "reason": ""},
                ],
            },
        )
    assert not CashJournalEntry.objects.exists()
    assert services.bank_import_detail(actor, batch["id"])["status"] == "PREVIEW"


def test_cross_file_duplicate_id_and_same_file_conflict_require_skip(actor, account):
    activate(actor)
    first = preview(actor, account)
    confirm(actor, first)
    # An export metadata difference changes the file, while normalized evidence stays equal.
    source = workbook(
        RURAL,
        [
            [
                1,
                "r1",
                "20261101",
                "CNY",
                "10.00",
                "",
                "110.00",
                "000999",
                "",
                "测试方",
                "00123",
                "",
                "",
                "",
                "测试",
            ]
        ],
        header_row=2,
        metadata={"A1": "导出副本"},
    )
    duplicate = services.bank_import_preview(
        actor, account.pk, SimpleUploadedFile("copy.xlsx", source), idempotency_key="copy"
    )
    assert duplicate["rows"][0]["status"] == "DUPLICATE"
    with pytest.raises(HttpError):
        confirm(actor, duplicate, key="copy-confirm")
    conflict_source = workbook(
        RURAL,
        [
            [
                i,
                "conflict",
                "20261101",
                "CNY",
                str(i),
                "",
                str(100 + i),
                "000999",
                "",
                "测试方",
                "00123",
                "",
                "",
                "",
                "测试",
            ]
            for i in (1, 2)
        ],
    )
    conflict = services.bank_import_preview(
        actor,
        account.pk,
        SimpleUploadedFile("conflict.xlsx", conflict_source),
        idempotency_key="same-file-conflict",
    )
    assert [row["status"] for row in conflict["rows"]] == ["CONFLICT", "CONFLICT"]
    with pytest.raises(HttpError):
        services.bank_import_confirm(
            actor,
            conflict["id"],
            {
                "version": 1,
                "idempotency_key": "choose-conflict",
                "decisions": [
                    {"row_id": conflict["rows"][0]["id"], "action": "SKIP", "reason": "核对冲突"},
                    {"row_id": conflict["rows"][1]["id"], "action": "POST"},
                ],
            },
        )


@pytest.mark.parametrize("cancelled", [False, True])
def test_skipping_reliable_duplicate_reflects_original_cash_effect(actor, account, cancelled):
    activate(actor)
    posted = confirm(actor, preview(actor, account))
    if cancelled:
        services.bank_import_cancel(
            actor,
            posted["id"],
            {
                "version": posted["version"],
                "idempotency_key": "cancel-before-overlap",
                "reason": "撤销原入账",
            },
        )
    source = workbook(
        RURAL,
        [
            [
                1,
                "r1",
                "20261101",
                "CNY",
                "10.00",
                "",
                "110.00",
                "000999",
                "",
                "测试方",
                "00123",
                "",
                "",
                "",
                "测试",
            ]
        ],
        header_row=2,
        metadata={"A1": "重复导出"},
    )
    duplicate = services.bank_import_preview(
        actor,
        account.pk,
        SimpleUploadedFile("overlap.xlsx", source),
        idempotency_key="overlap-known",
    )
    assert duplicate["rows"][0]["status"] == "DUPLICATE"
    result = confirm(actor, duplicate, action="SKIP", reason="已入账", key="overlap-skip")
    assert result["completeness_pending"] == cancelled
    assert CashJournalEntry.objects.count() == 1
    assert services.bank_balances(actor)["items"][0]["current_balance"] == (
        None if cancelled else "110.00"
    )


def test_hidden_money_and_masked_accounts_do_not_leak_through_details_or_source(
    actor, account, settings
):
    batch = preview(actor, account)
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    activate_granular_permissions()
    limited, person = create_ready_actor(settings, suffix="bank-import-limited")
    for code in (
        "iam.access_finance",
        "annotation.import_bank_statements",
        "annotation.view_bank_sources",
        "iam.fin_bank_original_file_export",
        "iam.fin_bank_account_number_mask",
    ):
        grant_operation(person, code)
    result = services.bank_import_detail(limited, batch["id"])
    row = result["rows"][0]
    assert result["income"] is None and row["income"] is None and row["bank_balance"] is None
    assert row["counterparty_account"] == "*0123"
    assert row["candidate_entry_ids"] == []
    assert not result["capabilities"]["can_download"]
    with pytest.raises(PermissionDenied):
        services.bank_import_source(limited, batch["id"])


def test_cancellation_permission_does_not_require_import_permission_for_replay(
    actor, account, settings
):
    batch = preview(actor, account)
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    activate_granular_permissions()
    limited, person = create_ready_actor(settings, suffix="bank-import-canceller")
    for code in ("iam.access_finance", "annotation.cancel_bank_imports"):
        grant_operation(person, code)
    data = {"version": 1, "idempotency_key": "cancel-limited", "reason": "撤销预览"}
    first = services.bank_import_cancel(limited, batch["id"], data)
    assert services.bank_import_cancel(limited, batch["id"], data)["id"] == first["id"]


@pytest.mark.django_db(transaction=True)
def test_concurrent_confirmation_replays_without_duplicate_cash(actor, account):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections

    activate(actor)
    batch = preview(actor, account)
    barrier = Barrier(2)

    def execute():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return confirm(actor, batch)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: execute(), range(2)))
    assert results[0]["id"] == results[1]["id"]
    assert CashJournalEntry.objects.count() == 1


def test_missing_own_account_posts_to_selected_account_without_extra_confirmation(actor, account):
    source = workbook(
        ICBC, [["凭证", "00123", "2026-11-01 09:00:00", "10", "", "110", "客户", "", "收入", ""]]
    )
    batch = services.bank_import_preview(
        actor,
        account.pk,
        SimpleUploadedFile("no-own-account.xlsx", source),
        idempotency_key="selected-account",
    )
    assert batch["account_id"] == account.pk
    assert batch["rows"][0]["status"] == "READY"
    confirm(actor, batch)
    assert CashJournalEntry.objects.get().bank_account_id == account.pk


def test_own_account_mismatch_creates_no_batch_or_cash(actor, account):
    from modules.annotation.models.bank_imports import BankImportBatch

    source = workbook(
        ICBC,
        [["凭证", "00123", "2026-11-01 09:00:00", "10", "", "110", "客户", "", "收入", ""]],
        header_row=3,
        metadata={"A1": "本方账号", "B1": "000888"},
    )
    with pytest.raises(HttpError, match="不一致"):
        services.bank_import_preview(
            actor,
            account.pk,
            SimpleUploadedFile("wrong.xlsx", source),
            idempotency_key="wrong-account",
        )
    assert not BankImportBatch.objects.exists()
    assert not CashJournalEntry.objects.exists()
