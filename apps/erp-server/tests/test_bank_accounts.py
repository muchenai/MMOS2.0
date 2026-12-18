"""Bank opening and cutover protect legacy cash history."""

from datetime import date
from decimal import Decimal

import pytest
from ninja.errors import HttpError

from modules.annotation import services
from modules.iam.models import User
from modules.payroll.models import PayrollEntity

pytestmark = pytest.mark.django_db


@pytest.fixture
def actor():
    return User.objects.create_superuser(username="bank-core")


def account(actor, number="00001234567890123456"):
    company, _ = PayrollEntity.objects.get_or_create(
        code="BANK-HOME", defaults={"name": "银行测试公司"}
    )
    bank = services.bank_create(actor, {"name": "测试银行", "is_active": True})
    return services.bank_account_create(
        actor,
        {
            "bank_id": bank["id"],
            "company_id": company.pk,
            "name": "基本户",
            "holder_name": "测试公司",
            "branch_name": "测试支行",
            "account_number": number,
            "currency": "CNY",
        },
    )


def test_bank_services_exist():
    assert hasattr(services, "bank_account_create"), "Bank account service is required"


def test_account_identity_and_opening_replay(actor):
    row = account(actor)
    assert row["account_number"] == "00001234567890123456"
    assert row["company_name"] == "银行测试公司"
    options = services.bank_accounts(actor)["company_options"]
    assert {"id": row["company_id"], "name": row["company_name"]} in options
    assert services.bank_account_options(actor)["items"][0]["company_name"] == row["company_name"]
    new_account = dict(
        bank_id=row["bank_id"],
        name="第二户",
        holder_name=row["holder_name"],
        account_number="00002222",
    )
    with pytest.raises(HttpError, match="主体"):
        services.bank_account_create(actor, new_account)
    with pytest.raises(HttpError, match="主体"):
        services.bank_account_create(actor, dict(new_account, company_id=row["company_id"] + 99999))
    data = dict(
        opening_date="2026-01-01",
        opening_amount="100.00",
        reason="核实",
        evidence_reference="test",
        version=row["version"],
        idempotency_key="opening",
    )
    opened = services.bank_account_opening(actor, row["id"], data)
    assert services.bank_account_opening(actor, row["id"], data)["version"] == opened["version"]
    assert services.bank_balances(actor)["items"][0]["current_balance"] == "100.00"
    with pytest.raises(HttpError):
        services.bank_account_create(
            actor,
            {
                "bank_id": row["bank_id"],
                "name": "重复",
                "company_id": row["company_id"],
                "holder_name": "测试",
                "branch_name": "",
                "account_number": row["account_number"],
                "currency": "CNY",
            },
        )


def test_account_opening_drives_cash_account_selection_without_global_mode(actor):
    row = account(actor)
    assert not __import__(
        "modules.annotation.models.banking", fromlist=["BankAccountMode"]
    ).BankAccountMode.objects.exists()
    services.bank_account_opening(
        actor,
        row["id"],
        dict(
            opening_date="2026-01-01",
            opening_amount="0.00",
            reason="核实",
            evidence_reference="test",
            version=1,
            idempotency_key="opening",
        ),
    )
    with pytest.raises(HttpError):
        services.bank_account_for_cash(actor, None, date(2026, 1, 2))
    assert services.bank_account_for_cash(actor, row["id"], date(2026, 1, 2)).pk == row["id"]


def test_import_cash_is_unallocated_and_counted_once(actor):
    row = account(actor)
    services.bank_account_opening(
        actor,
        row["id"],
        dict(
            opening_date="2026-01-01",
            opening_amount="100.00",
            reason="核实",
            evidence_reference="test",
            version=1,
            idempotency_key="opening",
        ),
    )
    from modules.annotation.models.banking import BankAccount

    entry = services.post_bank_import_entry(
        actor,
        account=BankAccount.objects.get(pk=row["id"]),
        transaction_at=date(2026, 1, 2),
        income=Decimal("20"),
        expense=Decimal("0"),
        counterparty_name="客户",
        summary="收入",
        transaction_reference="",
        source_key="test-post",
    )
    assert entry.purpose == "UNCLASSIFIED"
    assert services.bank_balances(actor)["total_balance"] == "120.00"
    assert services.cash_balance(actor)["current_balance"] == "120.00"


def opened(actor, number="00001234567890123456", amount="100.00"):
    row = account(actor, number)
    services.bank_account_opening(
        actor,
        row["id"],
        dict(
            opening_date="2026-01-01",
            opening_amount=amount,
            reason="核实",
            evidence_reference="test",
            version=1,
            idempotency_key="open:" + number,
        ),
    )
    return services.bank_account(actor, row["id"])


def test_opening_unknown_and_close_nonzero_and_identity_immutable(actor):
    row = account(actor)
    assert services.bank_balances(actor)["items"][0]["current_balance"] is None
    with pytest.raises(HttpError):
        services.bank_account_update(actor, row["id"], dict(version=1, status="CLOSED"))
    services.bank_account_opening(
        actor,
        row["id"],
        dict(
            opening_date="2026-01-01",
            opening_amount="10.00",
            reason="核实",
            evidence_reference="test",
            version=1,
            idempotency_key="open",
        ),
    )
    with pytest.raises(HttpError):
        services.bank_account_update(actor, row["id"], dict(version=2, account_number="changed"))
    with pytest.raises(HttpError):
        services.bank_account_update(actor, row["id"], dict(version=2, status="CLOSED"))


def test_legacy_attribution_required_before_cutover_and_no_double_opening(actor):
    from tests.test_cash_journal import legacy

    from modules.annotation.models.cash_balance import CashBook

    row = opened(actor)
    CashBook.objects.update_or_create(
        pk=1, defaults={"opening_date": date(2026, 1, 1), "opening_amount": Decimal("9999.00")}
    )
    entry = legacy(
        actor,
        key="bank-legacy",
        business_date=date(2026, 1, 2),
        income="20.00",
        expense="0.00",
        inclusion_state="POSTED",
        source_kind="MANUAL",
    )
    assert not __import__(
        "modules.annotation.models.banking", fromlist=["BankAccountMode"]
    ).BankAccountMode.objects.exists()
    services.assign_cash_bank_account(
        actor,
        entry.pk,
        dict(
            account_id=row["id"], version=entry.version, reason="人工归属", idempotency_key="assign"
        ),
    )
    assert services.cash_balance(actor)["current_balance"] == "120.00"


def test_transfer_pair_excludes_external_cash_and_cancel_restores_totals(actor):
    from modules.annotation.models.banking import BankAccount

    a = opened(actor)
    bank = services.banks(actor)["items"][0]
    b = services.bank_account_create(
        actor,
        dict(
            bank_id=bank["id"],
            name="一般户",
            company_id=a["company_id"],
            holder_name="公司",
            branch_name="",
            account_number="00002",
            currency="CNY",
        ),
    )
    services.bank_account_opening(
        actor,
        b["id"],
        dict(
            opening_date="2026-01-01",
            opening_amount="0.00",
            reason="核实",
            evidence_reference="test",
            version=1,
            idempotency_key="open-b",
        ),
    )
    common = dict(
        actor=actor,
        transaction_at=date(2026, 1, 2),
        counterparty_name="本公司",
        summary="转账",
        transaction_reference="",
    )
    o = services.post_bank_import_entry(
        account=BankAccount.objects.get(pk=a["id"]),
        income=Decimal("0"),
        expense=Decimal("20"),
        source_key="out",
        **common,
    )
    i = services.post_bank_import_entry(
        account=BankAccount.objects.get(pk=b["id"]),
        income=Decimal("20"),
        expense=Decimal("0"),
        source_key="in",
        **common,
    )
    transfer = services.bank_transfer_create(
        actor,
        dict(
            outgoing_entry_id=o.pk,
            incoming_entry_id=i.pk,
            outgoing_version=1,
            incoming_version=1,
            idempotency_key="pair",
        ),
    )
    assert services.bank_balances(actor)["total_balance"] == "100.00"
    assert services.bank_balances(actor)["period_income"] == "0.00"
    assert services.bank_balances(actor)["period_expense"] == "0.00"
    overview = services.cash_overview(actor)
    assert overview["income"] == "0.00" and overview["expense"] == "0.00"
    services.bank_transfer_cancel(
        actor, transfer["id"], dict(version=1, reason="取消", idempotency_key="cancel")
    )
    assert services.cash_overview(actor)["income"] == "20.00"


def test_reconciliation_stales_after_cash_change(actor):
    from modules.annotation.models.banking import BankAccount

    row = opened(actor)
    result = services.bank_reconcile(
        actor,
        row["id"],
        dict(
            as_of_date="2026-01-02",
            actual_balance="100.00",
            reason="核实",
            evidence_reference="test",
            version=2,
            idempotency_key="rec",
        ),
    )
    assert result["difference"] == "0.00" and not result["is_stale"]
    bank = BankAccount.objects.get(pk=row["id"])
    from tests.test_cash_journal import legacy

    entry = legacy(
        actor,
        key="bank-new",
        business_date=date(2026, 1, 2),
        income="20.00",
        expense="0.00",
        inclusion_state="POSTED",
        source_kind="MANUAL",
    )
    entry.bank_account = bank
    entry.save()
    assert services.bank_reconciliations(actor, row["id"])["items"][0]["is_stale"]


def test_import_completeness_reconciliation_requires_coverage_zero_and_fresh(actor):
    from datetime import datetime

    from django.utils import timezone

    from modules.annotation.models.bank_imports import BankImportBatch, BankImportRow
    from modules.annotation.models.banking import BankAccount

    row = opened(actor)
    bank = BankAccount.objects.get(pk=row["id"])
    batch = BankImportBatch.objects.create(
        account=bank,
        file_hash="test",
        source_path="test",
        original_name="synthetic.xlsx",
        format="CMB",
        status="CONFIRMED",
        completeness_pending=True,
        warnings=["incomplete"],
        created_by=actor,
        confirmed_by=actor,
        confirmed_at=timezone.now(),
    )
    BankImportRow.objects.create(
        batch=batch,
        row_number=1,
        raw={},
        transaction_at=timezone.make_aware(datetime(2026, 1, 3, 0, 30)),
        status="SKIPPED",
        decision="SKIP",
        decision_reason="test",
    )
    BankImportRow.objects.create(
        batch=batch,
        row_number=2,
        raw={},
        status="SKIPPED",
        decision="SKIP",
        decision_reason="日期无效，已核实排除",
    )
    assert services.bank_balances(actor)["total_balance"] is None
    command = dict(
        as_of_date="2026-01-02",
        actual_balance="100.00",
        reason="核实",
        evidence_reference="test",
        version=2,
        idempotency_key="early",
    )
    services.bank_reconcile(actor, row["id"], command)
    assert services.bank_balances(actor)["items"][0]["readiness"] == "PENDING_REVIEW"
    services.bank_reconcile(
        actor,
        row["id"],
        dict(
            command, as_of_date="2026-01-03", actual_balance="101.00", idempotency_key="difference"
        ),
    )
    assert services.bank_balances(actor)["items"][0]["readiness"] == "PENDING_REVIEW"
    services.bank_reconcile(
        actor, row["id"], dict(command, as_of_date="2026-01-03", idempotency_key="covered")
    )
    assert services.bank_balances(actor)["items"][0]["readiness"] == "READY"
    bank.version += 1
    bank.save()
    assert services.bank_balances(actor)["items"][0]["readiness"] == "PENDING_REVIEW"


def test_bank_read_permission_does_not_disclose_ungranted_financial_fields(actor):
    from django.contrib.auth.models import Permission

    row = opened(actor)
    reader = User.objects.create_user(username="bank-reader")
    reader.user_permissions.add(
        Permission.objects.get(codename="view_bank_accounts", content_type__app_label="annotation")
    )
    value = services.bank_accounts(reader)
    assert not value["company_options"]
    assert (
        value["items"][0].get("company_id") is None
        and value["items"][0].get("company_name") is None
    )
    assert value["items"][0]["account_number"] is None
    assert value["items"][0]["opening_amount"] is None
    assert services.bank_balances(reader)["total_balance"] is None
    reader.user_permissions.add(
        Permission.objects.get(
            codename="fin_bank_account_number_mask", content_type__app_label="iam"
        )
    )
    assert services.bank_accounts(reader)["items"][0]["account_number"].endswith(
        row["account_number"][-4:]
    )
    assert services.bank_accounts(reader)["items"][0]["account_number"] != row["account_number"]


def test_same_digits_are_allowed_in_different_banks(actor):
    first = account(actor)
    bank = services.bank_create(actor, {"name": "另一银行", "is_active": True})
    second = services.bank_account_create(
        actor,
        dict(
            bank_id=bank["id"],
            name="本公司",
            holder_name="公司",
            branch_name="",
            company_id=first["company_id"],
            account_number=first["account_number"],
            currency="CNY",
        ),
    )
    assert second["id"] != first["id"]


def test_legacy_attribution_checks_cash_permissions_and_projects_response(actor, settings):
    from django.core.exceptions import PermissionDenied
    from tests.test_cash_journal import legacy

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    row = opened(actor)
    entry = legacy(actor, key="private-legacy", income="20.00", expense="0.00")
    activate_granular_permissions()
    reader, person = create_ready_actor(settings, suffix="bank-attribution")
    for code in (
        "iam.access_finance",
        "annotation.match_bank_statements",
        "iam.fin_bank_bank_id_view",
        "iam.fin_bank_name_view",
    ):
        grant_operation(person, code)
    command = dict(account_id=row["id"], version=1, reason="归属", idempotency_key="assign")
    with pytest.raises(PermissionDenied):
        services.assign_cash_bank_account(reader, entry.pk, command)
    entry.refresh_from_db()
    assert entry.bank_account_id is None
    for code in (
        "annotation.view_cash_journal",
        "iam.fin_cash_bank_account_id_view",
        "iam.fin_cash_bank_account_id_edit",
        "iam.fin_cash_business_date_view",
        "iam.fin_cash_income_view",
        "iam.fin_cash_expense_view",
    ):
        grant_operation(person, code)
    result = services.assign_cash_bank_account(reader, entry.pk, command)
    assert result["bank_account_id"] == row["id"]
    assert result["payer"] is None and result["summary"] is None
    assert services.assign_cash_bank_account(reader, entry.pk, command)["payer"] is None
    assert entry.revisions.get(action="bank_assigned").reason == "归属"


@pytest.mark.parametrize("query", [services.bank_accounts, services.bank_balances])
def test_bank_reads_bound_repeated_identity_queries(actor, query, record_property):
    from django.core.exceptions import PermissionDenied
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.annotation.models import Bank, BankAccount

    bank = Bank.objects.create(name="性能测试")
    BankAccount.objects.bulk_create(
        [
            BankAccount(bank=bank, name=f"账户{i}", holder_name="测试公司", account_number=str(i))
            for i in range(5)
        ]
    )
    with CaptureQueriesContext(connection) as captured:
        result = query(actor)
    assert len(result["items"]) == 5
    identity_queries = [q for q in captured if 'FROM "iam_user"' in q["sql"]]
    record_property("identity_queries", len(identity_queries))
    record_property("total_queries", len(captured))
    assert len(identity_queries) <= 30
    User.objects.filter(pk=actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        query(actor)


@pytest.mark.parametrize("bad_number", ["ABC-!@#中文账号", "123", "A" * 65, "   "])
def test_bank_account_number_rejects_invalid_format(actor, bad_number):
    bank = services.bank_create(actor, {"name": "格式校验银行", "is_active": True})
    with pytest.raises(HttpError) as exc:
        services.bank_account_create(
            actor,
            {
                "bank_id": bank["id"],
                "name": "非法账号",
                "holder_name": "测试公司",
                "branch_name": "",
                "account_number": bad_number,
                "currency": "CNY",
            },
        )
    assert exc.value.status_code == 422


def test_bank_account_number_preserves_leading_zeros_and_hyphens(actor):
    row = account(actor, number=" 0000-1234-ABCD ")
    assert row["account_number"] == "0000-1234-ABCD"


def test_cannot_move_active_account_to_disabled_bank(actor):
    row = account(actor)
    disabled = services.bank_create(actor, dict(name="停用银行", is_active=False))
    with pytest.raises(HttpError, match="银行未启用"):
        services.bank_account_update(
            actor, row["id"], dict(version=row["version"], bank_id=disabled["id"])
        )
    assert services.bank_account(actor, row["id"])["bank_id"] == row["bank_id"]
