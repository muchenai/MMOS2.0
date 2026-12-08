"""Historical cash remains readable while new money uses controlled links."""

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError
from tests.test_finance_1030_cash import debts as debts
from tests.test_finance_1030_cash import finance as finance
from tests.test_finance_1030_cash import payload

from finance_test_helpers import business_values, grant_finance
from modules.annotation import services
from modules.annotation.models.cash_journal import CashJournalAllocation, CashJournalEntry
from modules.iam.models import User

pytestmark = pytest.mark.django_db


def legacy(actor, *, key="legacy", **changes):
    return CashJournalEntry.objects.create(
        **{
            "business_date": timezone.localdate(),
            "payer": "原付款人",
            "summary": "历史现金",
            "income": "0.00",
            "expense": "100.00",
            "created_by": actor,
            "idempotency_key": key,
            "request_hash": "historical",
            **changes,
        }
    )


def test_general_update_and_void_are_blocked_without_changing_history(finance):
    row = legacy(finance)
    for operation, data in [
        (services.cash_update_entry, {"version": 1, "remarks": "更改历史"}),
        (services.cash_void_entry, {"version": 1, "reason": "更改历史"}),
    ]:
        with pytest.raises(HttpError) as exc:
            operation(finance, row.pk, data)
        assert exc.value.status_code == 409
    result = services.cash_entry(finance, row.pk)
    assert result["version"] == 1 and result["status"] == "ACTIVE"
    assert result["expense"] == "100.00" and result["balance"] is None
    assert result["history"] == []


@pytest.mark.parametrize("free_text", [False, True])
def test_unreconciled_legacy_cash_cannot_claim_new_business(finance, debts, free_text):
    row = legacy(finance, income="100.00", expense="0")
    if free_text:
        CashJournalAllocation.objects.create(
            entry=row,
            category="历史文字关联",
            object_key="旧收款",
            amount="10.00",
        )
    before = CashJournalAllocation.objects.count()
    with pytest.raises(HttpError) as caught:
        services.cash_append_allocations(
            finance,
            row.pk,
            {
                "version": 1,
                "idempotency_key": "legacy-append",
                "allocations": [{"receivable_id": debts[0].pk, "amount": "1.00"}],
            },
        )
    assert caught.value.status_code == 409
    assert CashJournalAllocation.objects.count() == before
    from modules.annotation.models.settlement import SettlementReceipt

    assert not SettlementReceipt.objects.exists()
    assert services.cash_entry(finance, row.pk)["source_kind"] == "LEGACY"


def test_legacy_overallocated_record_is_preserved_and_pending_reconciliation(finance):
    row = legacy(finance)
    CashJournalAllocation.objects.create(
        entry=row, category="历史工资", object_key="legacy-payroll", amount="101.00"
    )
    assert services.cash_entry(finance, row.pk)["allocation_status"] == "pending_check"
    overview = services.cash_overview(finance)
    assert business_values(overview["composition"]) == []
    assert overview["exclusions"] == [
        {
            "id": row.pk,
            "reason": "pending_review",
            "field_access": overview["exclusions"][0]["field_access"],
        }
    ]
    page = services.cash_entries(finance, category="关联待核对", effective_only=True)
    assert page["items"] == []


def test_legacy_zero_opening_and_void_records_remain_without_becoming_real_cash(finance):
    legacy(finance, key="zero", expense="0")
    legacy(finance, key="opening", is_opening=True)
    legacy(finance, key="void", status="VOIDED")
    assert services.cash_entries(finance)["total"] == 3
    overview = services.cash_overview(finance)
    assert overview["income"] == overview["expense"] == "0.00"
    assert {row["reason"] for row in overview["exclusions"]} == {"pending_review", "voided"}


def test_pm_project_rights_never_authorize_raw_cash(finance):
    row = legacy(finance)
    pm = User.objects.create_user(username="cash-pm")
    pm.user_permissions.add(
        *Permission.objects.filter(
            codename__in=["view_project", "manage_all_projects", "view_settlement"]
        )
    )
    for operation, args in [
        (services.cash_overview, ()),
        (services.cash_entries, ()),
        (services.cash_entry, (row.pk,)),
    ]:
        with pytest.raises(PermissionDenied):
            operation(pm, *args)


def test_granular_cash_write_requires_separate_cash_and_receivable_permissions(settings, debts):
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="cash-reader")
    grant_finance(person, "cash", "bank", "invoice", "receipt", "receivable")
    grant_operation(person, "annotation.view_cash_journal", "all")
    assert services.cash_entries(actor)["total"] == 0
    with pytest.raises(PermissionDenied):
        services.cash_create_entry(actor, payload(debts[0]))
    grant_operation(person, "annotation.create_cash_entry", "all")
    grant_operation(person, "annotation.allocate_cash_entry", "all")
    with pytest.raises(PermissionDenied):
        services.cash_create_entry(actor, payload(debts[0]))
    for code in [
        "view_project",
        "view_settlement_invoice",
        "view_settlement_receivable",
        "view_settlement_receipt",
        "create_settlement_receipt",
        "allocate_settlement_receipt",
    ]:
        grant_operation(person, "annotation." + code, "all")
    created = services.cash_create_entry(actor, payload(debts[0]))
    assert created["history"][0]["actor_id"] == actor.pk
    User.objects.filter(pk=actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        services.cash_create_entry(actor, payload(debts[0]))


def test_allocation_only_actor_appends_without_creating_new_cash(settings, finance, debts):
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="cash-allocate-only")
    grant_finance(person, "cash", "bank", "invoice", "receipt", "receivable")
    for code in (
        "view_cash_journal",
        "allocate_cash_entry",
        "view_project",
        "view_settlement_invoice",
        "view_settlement_receivable",
        "view_settlement_receipt",
        "create_settlement_receipt",
        "allocate_settlement_receipt",
    ):
        grant_operation(person, "annotation." + code)
    created = services.cash_create_entry(finance, payload(debts[0]))
    with pytest.raises(PermissionDenied):
        services.cash_create_entry(actor, payload(debts[0], idempotency_key="forbidden-new"))
    appended = services.cash_append_allocations(
        actor,
        created["id"],
        {
            "version": created["version"],
            "idempotency_key": "allocate-only",
            "allocations": [{"receivable_id": debts[1].pk, "amount": "1000.00"}],
        },
    )
    assert appended["income"] == "10000.00"
    assert appended["allocated_amount"] == "7000.00"
    assert appended["unallocated_amount"] == "3000.00"
    assert CashJournalEntry.objects.count() == 1
    assert appended["history"][-1]["actor_id"] == actor.pk


def test_cash_entries_unallocated_only_filters_effective_entries_and_checks_permissions(
    settings, finance, debts
):
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.annotation.models.banking import Bank, BankAccount
    from modules.iam.models import PermissionScope

    bank = Bank.objects.create(name="未关联筛选银行")
    bank_account = BankAccount.objects.create(
        bank=bank,
        name="筛选户",
        holder_name="测试公司",
        account_number="00011223344",
        opening_date=timezone.localdate(),
        opening_amount="1000.00",
    )
    partial_income = services.cash_create_entry(
        finance,
        payload(debts[0], bank_account_id=bank_account.pk, idempotency_key="unalloc-inc-partial"),
    )
    services.cash_create_entry(
        finance,
        payload(
            debts[1],
            bank_account_id=bank_account.pk,
            income=str(debts[1].amount),
            allocations=[{"receivable_id": debts[1].pk, "amount": str(debts[1].amount)}],
            idempotency_key="unalloc-inc-full",
        ),
    )
    unalloc_expense = CashJournalEntry.objects.create(
        bank_account=bank_account,
        business_date=timezone.localdate(),
        payer="供应商",
        summary="待关联支出",
        income="0.00",
        expense="500.00",
        purpose="UNCLASSIFIED",
        source_kind="BANK_IMPORT",
        inclusion_state="POSTED",
        created_by=finance,
        idempotency_key="unalloc-exp",
        request_hash="test",
    )
    legacy(
        finance,
        key="unalloc-pending",
        bank_account=bank_account,
        income="200.00",
        expense="0.00",
        inclusion_state="PENDING_REVIEW",
    )
    inc = services.cash_entries(finance, direction="income", unallocated_only=True)
    assert [row["id"] for row in inc["items"]] == [partial_income["id"]]
    assert inc["total"] == 1
    exp = services.cash_entries(finance, direction="expense", unallocated_only=True)
    assert [row["id"] for row in exp["items"]] == [unalloc_expense.pk]
    assert exp["total"] == 1

    activate_granular_permissions()
    reader, person = create_ready_actor(settings, suffix="unalloc-perm")
    grant_finance(person, "cash")
    grant_operation(person, "annotation.view_cash_journal", "all")
    assert services.cash_entries(reader, direction="income", unallocated_only=True)["total"] == 1
    PermissionScope.objects.filter(
        person=person, permission__codename="fin_cash_allocation_amount_view"
    ).delete()
    with pytest.raises(PermissionDenied):
        services.cash_entries(reader, direction="income", unallocated_only=True)


@pytest.mark.parametrize(
    "bad_amount", ["00010.50", "9999999999999999.99", "1000000000000.00", "-0.00"]
)
def test_cash_create_entry_rejects_leading_zeros_and_over_business_cap(finance, debts, bad_amount):
    with pytest.raises(HttpError) as exc:
        services.cash_create_entry(
            finance, payload(debts[0], income=bad_amount, idempotency_key=f"bad-{bad_amount}")
        )
    assert exc.value.status_code == 422
