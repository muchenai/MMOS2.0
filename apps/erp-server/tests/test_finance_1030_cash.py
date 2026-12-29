"""Real cash is counted once while business allocations can grow independently."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier

import pytest
from django.core.exceptions import PermissionDenied
from django.db import close_old_connections, connection, connections
from django.db.models import Sum
from django.utils import timezone
from ninja.errors import HttpError
from tests.finance_test_helpers import grant_finance
from tests.legacy_invoice_helpers import seed_client_invoice
from tests.test_rev7_group_invoices import configure as configure

from modules.annotation import services
from modules.annotation.models import AcceptanceBatch, Customer, Project, ProjectRequirement
from modules.annotation.models.cash_journal import CashJournalEntry, CashJournalOperation
from modules.annotation.models.settlement import (
    InvoiceAllocation,
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceipt,
    SettlementReceivable,
)
from modules.annotation.use_cases.operations import cash_commands
from modules.annotation.use_cases.settlements import settlement_project_totals
from modules.hr.models import Person
from modules.iam.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture
def finance():
    return User.objects.create_superuser(username="finance-cash-1030")


@pytest.fixture
def debts(finance):
    customer = Customer.objects.create(customer_name="测试客户", customer_full_name="测试有限公司")
    result = []
    for index, amount in enumerate(("6000.00", "4000.00"), 1):
        project = Project.objects.create(
            project_code=f"CASH-{index}",
            project_name=f"项目{index}",
            customer=customer,
            requirement=ProjectRequirement.objects.create(name=f"需求{index}"),
            pm=Person.objects.create(employee_no=f"CASH-PM-{index}", name="项目经理"),
            status="OPERATING",
            is_legacy=False,
        )
        batch = AcceptanceBatch.objects.create(
            project=project,
            sequence=1,
            title="阶段验收",
            delivery_scope="范围",
            amount=amount,
            status="ACCEPTED",
            recorded_by=finance,
        )
        invoice = SettlementInvoice.objects.create(
            project=project,
            actor=finance,
            invoice_no=f"CASH-INV-{index}",
            issued_on=timezone.localdate(),
            amount=amount,
            idempotency_key=f"invoice-{index}",
            request_hash="test",
        )
        line = InvoiceAllocation.objects.create(invoice=invoice, batch=batch, amount=amount)
        result.append(
            SettlementReceivable.objects.create(
                project=project,
                batch=batch,
                invoice_allocation=line,
                amount=amount,
            )
        )
    return result


def default_cash_account():
    from datetime import date

    from modules.annotation.models.banking import Bank, BankAccount

    bank, _ = Bank.objects.get_or_create(name="现金回归银行")
    row, _ = BankAccount.objects.get_or_create(
        bank=bank,
        account_number="test-cash",
        defaults=dict(
            name="回归账户",
            holder_name="测试公司",
            opening_date=date(2020, 1, 1),
            opening_amount="0.00",
        ),
    )
    return row


def payload(debt, **changes):
    if "bank_account_id" not in changes:
        changes["bank_account_id"] = default_cash_account().pk
    return {
        "business_date": timezone.localdate().isoformat(),
        "payer": "测试付款人",
        "summary": "实际到账",
        "income": "10000.00",
        "expense": "0.00",
        "idempotency_key": "cash-1",
        "allocations": [{"receivable_id": debt.pk, "amount": "6000.00"}],
        **changes,
    }


def invoice_payload(debt, cumulative, **changes):
    if "bank_account_id" not in changes:
        changes["bank_account_id"] = default_cash_account().pk
    debt.invoice_allocation.invoice.refresh_from_db()
    return {
        "version": debt.invoice_allocation.invoice.version,
        "cumulative_amount": cumulative,
        "received_on": timezone.localdate().isoformat(),
        "payer": "测试付款人",
        "idempotency_key": f"cumulative-{cumulative}",
        "allocations": [{"receivable_id": debt.pk, "amount": cumulative}],
        **changes,
    }


def test_income_append_and_ledger_no_change_share_one_cash_fact(finance, debts):
    first, second = debts
    created = services.cash_create_entry(finance, payload(first))
    assert created["income"] == "10000.00"
    assert created["allocated_amount"] == "6000.00"
    assert created["unallocated_amount"] == "4000.00"
    assert created["allocation_status"] == "partial"
    assert created["balance"] == "10000.00"
    assert created["balance_status"] == "READY"
    assert created["history"][0]["actor_id"] == finance.pk
    assert services.cash_create_entry(finance, payload(first))["id"] == created["id"]
    appended = {
        "version": 1,
        "idempotency_key": "append-1",
        "allocations": [{"receivable_id": second.pk, "amount": "3000.00"}],
    }
    result = services.cash_append_allocations(finance, created["id"], appended)
    assert result["income"] == "10000.00" and result["unallocated_amount"] == "1000.00"
    assert result["business_date"] == created["business_date"]
    assert result["history"][-1]["action"] == "allocated"
    assert result["updated_at"] >= result["created_at"]
    assert result["allocation_status"] == "partial"
    assert (
        services.cash_entries(finance, direction="income")["items"][0]["allocation_status"]
        == "partial"
    )
    assert services.cash_append_allocations(finance, created["id"], appended)["version"] == 2
    assert CashJournalEntry.objects.count() == 1
    assert SettlementReceipt.objects.count() == 2
    assert set(SettlementReceipt.objects.values_list("cash_entry_id", flat=True)) == {created["id"]}
    assert sum(SettlementReceipt.objects.values_list("amount", flat=True)) == Decimal("9000")
    inv = second.invoice_allocation.invoice
    result = services.register_invoice_receipt(finance, inv.pk, invoice_payload(second, "3000.00"))
    assert result["received_amount"] == "3000.00"
    assert CashJournalEntry.objects.count() == 1
    assert settlement_project_totals(first.project)["received_amount"] == Decimal("6000.00")
    final = services.cash_append_allocations(
        finance,
        created["id"],
        {
            "version": 2,
            "idempotency_key": "append-final",
            "allocations": [{"receivable_id": second.pk, "amount": "1000.00"}],
        },
    )
    assert final["allocation_status"] == "linked"
    assert final["unallocated_amount"] == "0.00" and final["income"] == "10000.00"
    assert (
        services.cash_entries(finance, direction="income", effective_only=True)["items"][0][
            "allocation_status"
        ]
        == "linked"
    )


def test_cumulative_receipt_only_creates_positive_difference(finance, debts):
    debt = debts[0]
    invoice_id = debt.invoice_allocation.invoice_id
    first = invoice_payload(debt, "2000.00")
    assert (
        services.register_invoice_receipt(finance, invoice_id, first)["received_amount"]
        == "2000.00"
    )
    assert (
        services.register_invoice_receipt(finance, invoice_id, first)["received_amount"]
        == "2000.00"
    )
    services.register_invoice_receipt(finance, invoice_id, invoice_payload(debt, "5000.00"))
    services.register_invoice_receipt(
        finance,
        invoice_id,
        invoice_payload(debt, "5000.00", idempotency_key="same-total-new-command"),
    )
    assert list(CashJournalEntry.objects.order_by("pk").values_list("income", flat=True)) == [
        Decimal("2000"),
        Decimal("3000"),
    ]
    with pytest.raises(HttpError, match="调减"):
        services.register_invoice_receipt(finance, invoice_id, invoice_payload(debt, "1000.00"))
    assert ReceiptAllocation.objects.aggregate(total=Sum("amount"))["total"] == Decimal("5000")


@pytest.mark.parametrize(
    "changes",
    [
        {"income": "0.00"},
        {"income": "NaN"},
        {"income": 1.25},
        {"income": "1.001"},
        {"income": "-1"},
        {"expense": "10.00"},
        {"payer": "  "},
        {"summary": "  "},
        {"allocations": []},
        {"is_opening": True},
        {"business_date": "2026-02-30"},
        {"allocations": [{"category": "自由输入", "object_key": "不真实", "amount": "1"}]},
    ],
)
def test_invalid_new_cash_fails_before_any_write(finance, debts, changes):
    with pytest.raises(PermissionDenied if "category" in str(changes) else HttpError):
        services.cash_create_entry(finance, payload(debts[0], **changes))
    assert CashJournalEntry.objects.count() == SettlementReceipt.objects.count() == 0


def test_overallocation_stale_append_reused_key_and_future_date_fail(finance, debts):
    for changes in [
        {"income": "5000.00"},
        {"allocations": [{"receivable_id": debts[0].pk, "amount": "6001.00"}]},
        {"business_date": (timezone.localdate() + timedelta(days=1)).isoformat()},
    ]:
        with pytest.raises(HttpError):
            services.cash_create_entry(finance, payload(debts[0], **changes))
    entry = services.cash_create_entry(finance, payload(debts[0]))
    with pytest.raises(HttpError) as exc:
        services.cash_create_entry(finance, payload(debts[0], summary="不同内容"))
    assert exc.value.status_code == 409
    for version, amount in [(2, "100.00"), (1, "4001.00")]:
        with pytest.raises(HttpError):
            services.cash_append_allocations(
                finance,
                entry["id"],
                {
                    "version": version,
                    "idempotency_key": f"bad-{version}",
                    "allocations": [{"receivable_id": debts[1].pk, "amount": amount}],
                },
            )
    assert CashJournalEntry.objects.count() == 1
    assert CashJournalOperation.objects.count() == 1


def test_atomic_projection_failure_rolls_back_cash_and_receipt(finance, debts, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("audit storage failed")

    monkeypatch.setattr(cash_commands, "_revision", fail)
    with pytest.raises(RuntimeError):
        services.cash_create_entry(finance, payload(debts[0]))
    assert CashJournalEntry.objects.count() == 0
    assert ReceiptAllocation.objects.count() == SettlementReceipt.objects.count() == 0
    debts[0].invoice_allocation.invoice.refresh_from_db()
    assert debts[0].invoice_allocation.invoice.version == 1


def test_unissued_invoice_and_unknown_target_rejected(finance, debts):
    invoice = debts[0].invoice_allocation.invoice
    invoice.status = "REVERSED"
    invoice.save(update_fields=["status"])
    from django.http import Http404

    with pytest.raises(Http404):
        services.cash_create_entry(finance, payload(debts[0]))
    assert CashJournalEntry.objects.count() == 0


def test_old_write_paths_are_blocked_and_legacy_cash_kept(finance):
    legacy = CashJournalEntry.objects.create(
        business_date=timezone.localdate(),
        summary="历史保留",
        income="0",
        expense="0",
        created_by=finance,
        idempotency_key="legacy",
        request_hash="legacy",
    )
    for operation, args in [
        (services.cash_update_entry, (legacy.pk, {"version": 1, "income": "1"})),
        (services.cash_void_entry, (legacy.pk, {"version": 1, "reason": "test"})),
        (services.settlement_create_receipt, ({},)),
        (services.settlement_allocate_receipt, (1, {})),
        (services.settlement_reverse_receipt, (1, {})),
        (services.settlement_reverse_allocation, (1, {})),
    ]:
        with pytest.raises(HttpError) as exc:
            operation(finance, *args)
        assert exc.value.status_code == 409
    legacy.refresh_from_db()
    assert legacy.status == "ACTIVE" and legacy.income == 0


def test_ordinary_pm_cannot_read_targets_or_cash(finance, debts):
    pm = User.objects.create_user(username="ordinary-pm")
    for fn, args, kwargs in [
        (services.cash_targets, (), {"direction": "income"}),
        (services.cash_entries, (), {}),
        (services.cash_create_entry, (payload(debts[0]),), {}),
        (
            services.register_invoice_receipt,
            (debts[0].invoice_allocation.invoice_id, invoice_payload(debts[0], "100.00")),
            {},
        ),
    ]:
        with pytest.raises(PermissionDenied):
            fn(pm, *args, **kwargs)


def test_group_invoice_http_manual_allocation_creates_one_cash_entry():
    from tests.test_quotations import post
    from tests.test_rev7_group_invoices import approved_group

    client, _, first, second, _, _, body = approved_group()
    actor = User.objects.get(pk=client.session["_auth_user_id"])
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    invoice = seed_client_invoice(client, body)
    assert invoice["can_record_receipt"]
    assert not CashJournalEntry.objects.exists()
    base = "/api/v1/annotation-projects/"
    targets = client.get(base + "cash-journal/targets", {"direction": "income"})
    assert targets.status_code == 200, targets.content
    assert targets.json()["total"] == 2
    lines = invoice["allocations"]
    request = {
        "bank_account_id": default_cash_account().pk,
        "version": invoice["version"],
        "cumulative_amount": "100.00",
        "received_on": timezone.localdate().isoformat(),
        "payer": "真实付款人",
        "idempotency_key": "group-receipt",
        "allocations": [
            {"receivable_id": lines[0]["receivable_id"], "amount": "60.00"},
            {"receivable_id": lines[1]["receivable_id"], "amount": "40.00"},
        ],
    }
    path = base + f"settlement/invoices/{invoice['id']}/receipts"
    response = post(client, path, {**request, "allocations": []})
    assert response.status_code == 422, response.content
    response = post(client, path, request)
    assert response.status_code == 200, response.content
    assert response.json()["received_amount"] == "100.00"
    assert post(client, path, request).status_code == 200
    assert CashJournalEntry.objects.count() == 1
    assert CashJournalEntry.objects.get().income == Decimal("100")
    assert SettlementReceipt.objects.count() == 2
    assert settlement_project_totals(first)["received_amount"] == Decimal("60")
    assert settlement_project_totals(second)["received_amount"] == Decimal("40")
    entry_id = CashJournalEntry.objects.get().pk
    detail = client.get(base + f"cash-journal/{entry_id}")
    assert detail.status_code == 200, detail.content
    assert detail.json()["balance"] == "100.00"
    assert detail.json()["allocated_amount"] == "100.00"
    assert (
        client.patch(
            base + f"cash-journal/{entry_id}",
            {"version": 1, "summary": "不应开放通用改账"},
            content_type="application/json",
        ).status_code
        == 409
    )


@pytest.mark.parametrize("hidden", ["legacy", "other_member"])
def test_income_targets_and_http_writes_require_whole_invoice_visibility(settings, hidden):
    from django.test import Client
    from tests.test_quotations import post
    from tests.test_rev7_group_invoices import approved_group

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    client, _, first, _, _, _, body = approved_group()
    original_actor = User.objects.get(pk=client.session["_auth_user_id"])
    original_actor.is_superuser = True
    original_actor.save(update_fields=["is_superuser"])
    invoice = seed_client_invoice(client, body)
    if hidden == "legacy":
        first.is_legacy = True
        first.save(update_fields=["is_legacy"])
    else:
        from modules.iam.models import FeishuIdentity

        activate_granular_permissions()
        actor, person = create_ready_actor(settings, suffix="partial-group-finance")
        grant_finance(person, "cash", "invoice", "receipt", "receivable")
        first.pm = person
        first.save(update_fields=["pm"])
        grant_operation(person, "annotation.view_project", "self")
        for code in ("view_cash_journal", "create_cash_entry", "allocate_cash_entry"):
            grant_operation(person, "annotation." + code, "all")
        # Ledger reads no longer intersect 查看项目 (FIN-019): the other member is hidden by
        # the settlement scope itself.
        for code in (
            "view_settlement_invoice",
            "view_settlement_receivable",
            "view_settlement_receipt",
            "create_settlement_receipt",
            "allocate_settlement_receipt",
        ):
            grant_operation(person, "annotation." + code, "self")
        client = Client()
        client.force_login(actor)
        session = client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
        session["iam_auth_version"] = actor.auth_version
        session.save()
    base = "/api/v1/annotation-projects/"
    targets = client.get(base + "cash-journal/targets", {"direction": "income"})
    assert targets.status_code == 200, targets.content
    assert targets.json()["items"] == []
    response = post(
        client,
        base + "cash-journal",
        {
            "business_date": timezone.localdate().isoformat(),
            "payer": "客户",
            "summary": "不能通过分项绕过整票权限",
            "income": "1.00",
            "idempotency_key": "hidden",
            "allocations": [
                {"receivable_id": invoice["allocations"][0]["receivable_id"], "amount": "1.00"}
            ],
        },
    )
    assert response.status_code == 404, response.content
    assert not CashJournalEntry.objects.exists() and not SettlementReceipt.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_payments_cannot_exceed_receivable(finance, debts):
    if connection.vendor != "postgresql":
        pytest.skip("Row locking requires PostgreSQL")
    barrier = Barrier(2)
    debt = debts[0]

    def pay(index):
        close_old_connections()
        try:
            actor = User.objects.get(pk=finance.pk)
            barrier.wait(timeout=10)
            try:
                return services.cash_create_entry(
                    actor,
                    payload(
                        debt,
                        income="4000.00",
                        idempotency_key=f"parallel-{index}",
                        allocations=[{"receivable_id": debt.pk, "amount": "4000.00"}],
                    ),
                )["id"]
            except HttpError as exc:
                return exc.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(pay, range(2)))
    assert results.count(409) == 1
    assert CashJournalEntry.objects.count() == 1
    assert ReceiptAllocation.objects.get().amount == Decimal("4000")
