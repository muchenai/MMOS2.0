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
                format(
                    (
                        account.opening_amount
                        if account.opening_amount is not None
                        else Decimal("100.00")
                    )
                    + Decimal(amount),
                    ".2f",
                ),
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
    from modules.annotation.models.bank_imports import BankImportBatch

    saved = BankImportBatch.objects.get(pk=cancelled["id"])
    with default_storage.open(saved.source_path, "rb") as file:
        retry = services.bank_import_preview(
            actor, account.pk, SimpleUploadedFile("same.xlsx", file.read()), idempotency_key="retry"
        )
    assert retry["rows"][0]["candidate_entry_ids"] == [entry.pk]
    with pytest.raises(HttpError, match="原匹配流水"):
        confirm(actor, retry, key="double", reason="重新入账")
    rematched = confirm(actor, retry, key="rematch", action="MATCH", entry_id=entry.pk)
    assert rematched["rows"][0]["system_balance"] == "110.00"
    assert rematched["rows"][0]["balance_difference"] == "0.00"
    assert CashJournalEntry.objects.count() == 1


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
    if not cancelled:
        services.bank_import_cancel(
            actor,
            posted["id"],
            dict(version=posted["version"], idempotency_key="cancel-known", reason="撤销原入账"),
        )
        assert services.bank_import_detail(actor, result["id"])["completeness_pending"]
        assert services.bank_imports(actor)["items"][0]["completeness_pending"]
        assert services.bank_balances(actor)["items"][0]["readiness"] == "PENDING_REVIEW"


def test_hidden_money_and_masked_accounts_do_not_leak_through_details_or_source(
    actor, account, settings
):
    batch = preview(actor, account)
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    activate_granular_permissions()
    limited, person = create_ready_actor(settings, suffix="bank-import-limited")
    for code in (
        "iam.access_finance",
        "annotation.view_cash_journal",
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
    assert row["system_balance"] is None and row["balance_difference"] is None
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
    for code in (
        "iam.access_finance",
        "annotation.view_cash_journal",
        "annotation.cancel_bank_imports",
    ):
        grant_operation(person, code)
    data = {"version": 1, "idempotency_key": "cancel-limited", "reason": "撤销预览"}
    first = services.bank_import_cancel(limited, batch["id"], data)
    assert services.bank_import_cancel(limited, batch["id"], data)["id"] == first["id"]


JOURNAL_BOUND = (
    "annotation.import_bank_statements",
    "annotation.post_bank_statements",
    "annotation.match_bank_statements",
    "annotation.cancel_bank_imports",
)


def test_granular_import_actions_require_the_cash_journal_view(actor, account, settings):
    from modules.annotation.use_cases.access import operation_capabilities
    from modules.annotation.use_cases.banking.access import allowed

    activate(actor)
    batch = preview(actor, account)
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    activate_granular_permissions()
    limited, person = create_ready_actor(settings, suffix="bank-import-no-journal")
    for code in ("iam.access_finance", "annotation.view_bank_sources", *JOURNAL_BOUND):
        grant_operation(person, code)
    operations = operation_capabilities(limited)
    assert not any(operations[code] for code in JOURNAL_BOUND)
    assert not any(allowed(limited, action) for action in ("import", "post", "match", "cancel"))
    # Source access and the read of an account are not bound to the journal.
    assert allowed(limited, "source")
    with pytest.raises(PermissionDenied):
        preview(limited, account, key="no-journal")
    with pytest.raises(PermissionDenied):
        services.bank_import_detail(limited, batch["id"])
    with pytest.raises(PermissionDenied):
        confirm(limited, batch, key="no-journal-confirm")
    with pytest.raises(PermissionDenied):
        services.bank_import_cancel(
            limited,
            batch["id"],
            {"version": batch["version"], "idempotency_key": "no-journal", "reason": "撤销"},
        )
    assert not CashJournalEntry.objects.exists()

    grant_operation(person, "annotation.view_cash_journal")
    operations = operation_capabilities(limited)
    assert all(operations[code] for code in JOURNAL_BOUND)
    detail = services.bank_import_detail(limited, batch["id"])
    assert detail["capabilities"]["can_confirm"] and detail["capabilities"]["can_cancel"]
    assert preview(limited, account, key="with-journal", reference="r2")["status"] == "PREVIEW"


def test_cancel_only_without_cash_journal_view_is_denied(actor, account, settings):
    batch = preview(actor, account)
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    activate_granular_permissions()
    limited, person = create_ready_actor(settings, suffix="bank-import-cancel-only")
    for code in ("iam.access_finance", "annotation.cancel_bank_imports"):
        grant_operation(person, code)
    data = {"version": 1, "idempotency_key": "cancel-no-journal", "reason": "撤销预览"}
    with pytest.raises(PermissionDenied):
        services.bank_import_cancel(limited, batch["id"], data)
    assert services.bank_import_detail(actor, batch["id"])["status"] == "PREVIEW"


@pytest.mark.legacy_permissions
def test_legacy_import_actions_require_the_cash_journal_view(actor, account, settings):
    from django.contrib.auth.models import Permission

    from granular_helpers import create_ready_actor

    activate(actor)
    batch = preview(actor, account)
    limited, _person = create_ready_actor(settings, suffix="bank-import-legacy")

    def give(*codes):
        for value in codes:
            app, codename = value.split(".")
            limited.user_permissions.add(
                Permission.objects.get(content_type__app_label=app, codename=codename)
            )
        return User.objects.get(pk=limited.pk)

    user = give("iam.access_finance", *JOURNAL_BOUND)
    with pytest.raises(PermissionDenied):
        services.bank_import_detail(user, batch["id"])
    with pytest.raises(PermissionDenied):
        confirm(user, batch, key="legacy-no-journal")
    assert not CashJournalEntry.objects.exists()
    user = give("annotation.view_cash_journal")
    from modules.annotation.use_cases.banking.access import allowed

    assert all(allowed(user, action) for action in ("import", "post", "match", "cancel"))
    detail = services.bank_import_detail(user, batch["id"])
    assert detail["capabilities"]["can_confirm"] and detail["capabilities"]["can_cancel"]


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


def test_reimport_cancelled_source_is_a_new_review_with_original_audit(actor, account):
    from modules.annotation.models.bank_imports import BankImportBatch

    batch = confirm(actor, preview(actor, account))
    original = BankImportBatch.objects.get(pk=batch["id"])
    with default_storage.open(original.source_path, "rb") as f:
        source = f.read()
    services.bank_import_cancel(
        actor,
        batch["id"],
        dict(version=batch["version"], reason="误导入", idempotency_key="cancel"),
    )

    def upload(key):
        return services.bank_import_preview(
            actor, account.pk, SimpleUploadedFile("again.xlsx", source), idempotency_key=key
        )

    assert upload("preview")["status"] == "CANCELLED"
    retry = upload("reimport")
    assert retry["id"] != batch["id"] and retry["status"] == "PREVIEW"
    assert retry["rows"][0]["status"] == "READY"
    assert confirm(actor, retry, key="confirm-again")["status"] == "CONFIRMED"
    assert upload("overlap")["id"] == retry["id"]
    assert CashJournalEntry.objects.filter(status="ACTIVE").count() == 1
    assert CashJournalEntry.objects.filter(status="VOIDED").count() == 1
    assert services.bank_balances(actor)["total_balance"] == "110.00"


def test_import_before_opening_keeps_history_without_counting_twice(actor, account):
    services.bank_account_opening(
        actor,
        account.pk,
        dict(
            version=account.version,
            opening_date="2026-11-02",
            opening_amount="110.00",
            reason="已含历史流水",
            evidence_reference="source",
            idempotency_key="previous",
        ),
    )
    result = confirm(actor, preview(actor, account))
    entry = CashJournalEntry.objects.get(status="ACTIVE")
    assert result["status"] == "CONFIRMED"
    assert services.cash_entry(actor, entry.pk)["balance_status"] == "BEFORE_OPENING"
    assert services.bank_balances(actor)["total_balance"] == "110.00"


def test_bank_discrepancy_requires_current_confirmation_and_keeps_warning(actor, account):
    content = workbook(
        ICBC, [["凭证", "00123", "2026-11-01 09:00:00", "10", "", "120", "甲", "", "测试", ""]]
    )
    batch = services.bank_import_preview(
        actor, account.pk, SimpleUploadedFile("one.xlsx", content), idempotency_key="mix"
    )
    row = batch["rows"][0]
    with pytest.raises(HttpError, match="余额"):
        confirm(actor, batch)
    assert not CashJournalEntry.objects.exists()
    assert row["balance_difference"] == "10.00" and row["system_balance"] == "110.00"
    # A changed opening invalidates the amount confirmed from the initial preview.
    services.bank_account_opening(
        actor,
        account.pk,
        dict(
            version=account.version,
            opening_date="2026-01-01",
            opening_amount="102.00",
            reason="更正",
            evidence_reference="source",
            idempotency_key="revision",
        ),
    )
    decision = dict(row_id=row["id"], action="POST", confirmed_system_balance=row["system_balance"])
    payload = dict(
        version=batch["version"], idempotency_key="with-confirmation", decisions=[decision]
    )
    with pytest.raises(HttpError, match="余额"):
        services.bank_import_confirm(actor, batch["id"], payload)
    checked = services.bank_import_confirm(actor, batch["id"], dict(payload, review_only=True))
    assert checked["status"] == "PREVIEW" and not CashJournalEntry.objects.exists()
    decision["confirmed_system_balance"] = checked["rows"][0]["system_balance"]
    assert decision["confirmed_system_balance"] == "112.00"
    result = services.bank_import_confirm(actor, batch["id"], payload)
    assert result["status"] == "CONFIRMED" and result["completeness_pending"]
    assert result["rows"][0]["balance_difference"] == "8.00"
    assert services.bank_balances(actor)["items"][0]["readiness"] == "PENDING_REVIEW"
    assert services.bank_import_confirm(actor, batch["id"], payload)["id"] == batch["id"]


def test_cancel_import_cannot_reopen_balance_after_account_closed(actor, account):
    batch = confirm(actor, preview(actor, account))
    services.cash_create_entry(
        actor,
        dict(
            bank_account_id=account.pk,
            business_date="2026-11-01",
            summary="fee",
            expense="110",
            payer="bank",
            purpose="BANK_FEE",
            evidence_reference="fee",
            idempotency_key="bank-fee",
        ),
    )
    services.bank_account_update(actor, account.pk, dict(version=account.version, status="CLOSED"))
    with pytest.raises(HttpError, match="关闭"):
        services.bank_import_cancel(
            actor,
            batch["id"],
            dict(version=batch["version"], reason="错误", idempotency_key="cancel"),
        )
    assert services.bank_balances(actor)["total_balance"] == "0.00"


def test_date_only_transactions_do_not_invent_intraday_balances(actor, account):
    content = workbook(
        RURAL,
        [
            [
                1,
                "evening",
                "20261101",
                "CNY",
                "10.00",
                "",
                "115.00",
                account.account_number,
                "",
                "甲",
                "00123",
                "",
                "",
                "",
                "晚到",
            ],
            [
                2,
                "morning",
                "20261101",
                "CNY",
                "5.00",
                "",
                "105.00",
                account.account_number,
                "",
                "乙",
                "00456",
                "",
                "",
                "",
                "早到",
            ],
        ],
    )
    batch = services.bank_import_preview(
        actor, account.pk, SimpleUploadedFile("day.xlsx", content), idempotency_key="day"
    )
    result = confirm(actor, batch)
    assert services.bank_balances(actor)["total_balance"] == "115.00"
    for row in result["rows"]:
        entry = services.cash_entry(actor, row["entry_id"])
        assert entry["balance_status"] == "TIME_UNCERTAIN"
        assert entry["balance_before"] is None and entry["balance"] is None
        assert row["system_balance"] is None and row["has_time"] is False


def test_statement_review_projects_decisions_in_source_time_order(actor, account):
    content = workbook(
        ICBC,
        [
            ["凭证2", "00123", "2026-11-01 16:00:00", "10", "", "115", "甲", "", "下午", ""],
            ["凭证1", "00234", "2026-11-01 09:00:00", "5", "", "105", "乙", "", "上午", ""],
        ],
    )
    batch = services.bank_import_preview(
        actor, account.pk, SimpleUploadedFile("two.xlsx", content), idempotency_key="two"
    )
    afternoon, morning = batch["rows"]
    assert afternoon["system_balance"] == "115.00"
    assert morning["system_balance"] == "105.00"
    decisions = [
        dict(row_id=afternoon["id"], action="POST"),
        dict(row_id=morning["id"], action="SKIP", reason="排除"),
    ]
    command = dict(version=batch["version"], idempotency_key="skip-change", decisions=decisions)
    result = services.bank_import_confirm(actor, batch["id"], dict(command, review_only=True))
    assert result["rows"][0]["system_balance"] == "110.00"
    assert result["rows"][0]["balance_difference"] == "5.00"
    assert result["rows"][1]["system_balance"] is None
    with pytest.raises(HttpError, match="余额"):
        services.bank_import_confirm(actor, batch["id"], command)
    assert not CashJournalEntry.objects.exists()
    decisions[0]["confirmed_system_balance"] = "110.00"
    services.bank_import_confirm(actor, batch["id"], command)
    assert CashJournalEntry.objects.count() == 1


@pytest.mark.parametrize("legacy", ["time", "parser"])
def test_legacy_preview_requires_cancellation_before_reimport(actor, account, legacy):
    from modules.annotation.models.bank_imports import BankImportBatch

    batch = preview(actor, account)
    saved = BankImportBatch.objects.get(pk=batch["id"])
    if legacy == "time":
        saved.rows.update(has_time=None)
    else:
        saved.parser_revision = 1
        saved.save(update_fields=["parser_revision"])
    with default_storage.open(saved.source_path, "rb") as file:
        source = file.read()
    with pytest.raises(HttpError, match="撤销.*重新导入") as exc:
        confirm(actor, batch)
    assert exc.value.status_code == 409
    assert not CashJournalEntry.objects.exists()
    for data in [
        services.bank_import_detail(actor, batch["id"]),
        services.bank_imports(actor)["items"][0],
    ]:
        assert not data["capabilities"]["can_confirm"]
        assert data["capabilities"]["can_cancel"]
        assert any("撤销" in warning and "重新导入" in warning for warning in data["warnings"])
    services.bank_import_cancel(
        actor,
        batch["id"],
        dict(version=batch["version"], reason="旧版预览", idempotency_key="cancel"),
    )
    retry = services.bank_import_preview(
        actor, account.pk, SimpleUploadedFile("new.xlsx", source), idempotency_key="new-preview"
    )
    assert retry["id"] != batch["id"] and retry["rows"][0]["has_time"] is False
    assert confirm(actor, retry)["status"] == "CONFIRMED"
    BankImportBatch.objects.get(pk=retry["id"]).rows.update(has_time=None)
    replay = confirm(actor, retry)
    assert replay["status"] == "CONFIRMED" and not replay["warnings"]
    assert CashJournalEntry.objects.count() == 1


def test_new_invalid_currency_row_can_be_skipped_alongside_valid_date_only_row(actor, account):
    content = workbook(
        [*ICBC, "币种", "交易币种"],
        [
            ["旧", "00123", "2026-11-01", "5", "", "105", "甲", "", "外币", "", "CNY", "USD"],
            ["新", "00234", "2026-11-02", "10", "", "110", "乙", "", "本币", "", "CNY", "人民币"],
        ],
    )
    batch = services.bank_import_preview(
        actor, account.pk, SimpleUploadedFile("two.xlsx", content), idempotency_key="two"
    )
    invalid, valid = batch["rows"]
    assert invalid["status"] == "ERROR" and invalid["has_time"] is None
    assert valid["status"] == "READY" and valid["has_time"] is False
    assert batch["capabilities"]["can_confirm"] and not batch["warnings"]
    decisions = [
        dict(row_id=invalid["id"], action="SKIP", reason="外币"),
        dict(row_id=valid["id"], action="POST"),
    ]
    result = services.bank_import_confirm(
        actor,
        batch["id"],
        dict(version=batch["version"], idempotency_key="confirm", decisions=decisions),
    )
    assert [row["status"] for row in result["rows"]] == ["SKIPPED", "POSTED"]
    assert CashJournalEntry.objects.get().income == Decimal("10.00")


def test_renewed_preview_requires_reason_for_new_same_amount_entry(actor, account):
    batch = preview(actor, account)
    assert batch["rows"][0]["status"] == "READY"
    services.cash_create_entry(
        actor,
        dict(
            bank_account_id=account.pk,
            business_date="2026-11-01",
            summary="同额",
            income="10",
            payer="合成",
            purpose="OTHER_INCOME",
            evidence_reference="合成",
            idempotency_key="added",
        ),
    )
    with pytest.raises(HttpError, match="疑似重复"):
        confirm(actor, batch)
    detail = services.bank_import_detail(actor, batch["id"])
    assert detail["rows"][0]["status"] == "SUSPECT"
    assert confirm(actor, detail, reason="核实为不同交易")["status"] == "CONFIRMED"


def test_import_cancel_checks_only_live_returns(actor, account):
    posted = confirm(actor, preview(actor, account))
    entry = CashJournalEntry.objects.get(bank_account=account)
    refund = services.cash_refund_entry(
        actor,
        entry.pk,
        dict(
            version=entry.version,
            bank_account_id=account.pk,
            kind="REFUND",
            business_date="2026-11-01",
            amount="5.00",
            summary="退款",
            reason="退款",
            evidence_reference="合成",
            idempotency_key="refund",
        ),
    )
    command = dict(version=posted["version"], reason="误导入", idempotency_key="cancel")
    with pytest.raises(HttpError, match="业务影响"):
        services.bank_import_cancel(actor, posted["id"], command)
    services.cash_correct_entry(
        actor,
        refund["id"],
        dict(
            version=refund["version"],
            reason="作废",
            evidence_reference="合成",
            idempotency_key="void",
        ),
    )
    services.bank_import_cancel(actor, posted["id"], command)
    assert services.bank_balances(actor)["total_balance"] == "100.00"


def test_latest_reconciliation_and_closing_use_same_ledger(actor, account):
    from django.utils import timezone

    confirm(actor, preview(actor, account), action="SKIP", reason="排除")
    services.cash_create_entry(
        actor,
        dict(
            bank_account_id=account.pk,
            business_date="2026-11-01",
            summary="结清",
            expense="100",
            payer="合成",
            purpose="BANK_FEE",
            evidence_reference="合成",
            idempotency_key="fee",
        ),
    )
    for i, amount in enumerate(["0.00", "10.00", "0.00"]):
        services.bank_reconcile(
            actor,
            account.pk,
            dict(
                version=account.version,
                as_of_date=timezone.localdate(),
                actual_balance=amount,
                reason="对账",
                evidence_reference="合成",
                idempotency_key=f"check-{i}",
            ),
        )
        out = services.bank_balances(actor)["items"][0]
        assert out["difference"] == amount
        assert out["readiness"] == ("PENDING_REVIEW" if i == 1 else "READY")
    services.bank_account_update(actor, account.pk, dict(version=account.version, status="CLOSED"))
    result = services.bank_balances(actor)
    assert result["total_balance"] == "0.00" and result["items"][0]["is_stale"] is False
    assert not services.bank_reconciliations(actor, account.pk)["items"][0]["is_stale"]


def test_repeated_source_in_one_batch_does_not_create_a_gap(actor, account):
    row = [
        1,
        "r1",
        "20261101",
        "CNY",
        "10.00",
        "",
        "110.00",
        "000999",
        "",
        "甲",
        "00123",
        "",
        "",
        "",
        "原账",
    ]
    batch = services.bank_import_preview(
        actor,
        account.pk,
        SimpleUploadedFile("same.xlsx", workbook(RURAL, [row, row])),
        idempotency_key="same-batch",
    )
    first, second = batch["rows"]
    assert (first["status"], second["status"]) == ("SUSPECT", "DUPLICATE")
    result = services.bank_import_confirm(
        actor,
        batch["id"],
        dict(
            version=batch["version"],
            idempotency_key="decisions",
            decisions=[
                dict(row_id=first["id"], action="POST", reason="核实原件"),
                dict(row_id=second["id"], action="SKIP", reason="同批重复"),
            ],
        ),
    )
    assert not result["completeness_pending"]
    assert not services.bank_import_detail(actor, batch["id"])["completeness_pending"]
    assert services.bank_balances(actor)["total_balance"] == "110.00"


def test_closing_cannot_revive_a_reconciliation_before_opening_correction(actor, account):
    from django.utils import timezone

    confirm(actor, preview(actor, account), action="SKIP", reason="排除")
    data = dict(as_of_date=timezone.localdate(), reason="核实", evidence_reference="合成")
    services.bank_reconcile(
        actor,
        account.pk,
        dict(data, version=account.version, actual_balance="100", idempotency_key="before"),
    )
    updated = services.bank_account_opening(
        actor,
        account.pk,
        dict(
            version=account.version,
            opening_amount="0",
            opening_date=account.opening_date,
            reason="更正",
            evidence_reference="合成",
            idempotency_key="fix",
        ),
    )
    with pytest.raises(HttpError, match="余额不为零或仍有未处理事项"):
        services.bank_account_update(
            actor, account.pk, dict(version=updated["version"], status="CLOSED")
        )
    services.bank_reconcile(
        actor,
        account.pk,
        dict(data, version=updated["version"], actual_balance="0", idempotency_key="after"),
    )
    services.bank_account_update(
        actor, account.pk, dict(version=updated["version"], status="CLOSED")
    )
    assert [r["is_stale"] for r in services.bank_reconciliations(actor, account.pk)["items"]] == [
        False,
        True,
    ]
    assert services.bank_balances(actor)["total_balance"] == "0.00"
