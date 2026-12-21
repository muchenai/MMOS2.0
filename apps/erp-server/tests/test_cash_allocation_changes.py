from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from tests.test_finance_1030_cash import debts as debts
from tests.test_finance_1030_cash import default_cash_account
from tests.test_finance_1030_cash import finance as finance
from tests.test_finance_approval_records import config as config
from tests.test_finance_approval_records import configure as configure
from tests.test_finance_payment_targets import record

from modules.annotation import services
from modules.annotation.models import CashJournalAllocation, CashJournalEntry
from modules.integration import services as integration

pytestmark = pytest.mark.django_db


def setup_payment(finance, config, debts):
    first = record(
        config,
        "PROJECT_PAYMENT",
        approved_amount="10000",
        project=debts[0].project,
        project_match="MATCHED",
    )
    second = record(
        config,
        "PROJECT_PAYMENT",
        source_instance_code="second",
        approved_amount="10000",
        project=debts[1].project,
        project_match="MATCHED",
    )
    entry = services.cash_create_entry(
        finance,
        dict(
            bank_account_id=default_cash_account().pk,
            business_date="2026-10-25",
            payer="合成收款人",
            summary="合成付款",
            expense="10000",
            idempotency_key="initial",
            allocations=[dict(finance_approval_id=first.pk, amount="6000")],
        ),
    )
    return first, second, entry


def change(finance, entry, target, amount="4000", key="change"):
    return services.cash_change_allocation(
        finance,
        entry["id"],
        entry["allocations"][0]["id"],
        dict(
            version=entry["version"],
            idempotency_key=key,
            finance_approval_id=target.pk,
            amount=amount,
            reason="合成更正",
        ),
    )


def test_reduce_reassign_unlink_recomputes_shared_quota_without_cash_changes(
    finance, config, debts
):
    first, second, entry = setup_payment(finance, config, debts)
    original_id = entry["allocations"][0]["id"]
    reduced = change(finance, entry, first)
    assert reduced["allocated_amount"] == "4000.00"
    assert integration.finance_payment_target(finance, first.pk)["unpaid_amount"] == "6000.00"
    moved = change(finance, reduced, second, key="move")
    assert integration.finance_approval_detail(finance, first.pk)["paid_amount"] == "0.00"
    assert integration.finance_approval_detail(finance, second.pk)["paid_amount"] == "4000.00"
    result = services.cash_unlink_allocation(
        finance,
        moved["id"],
        moved["allocations"][0]["id"],
        dict(version=moved["version"], idempotency_key="unlink", reason="合成解除"),
    )
    assert result["allocations"] == []
    assert result["allocated_amount"] == "0.00" and result["unallocated_amount"] == "10000.00"
    assert result["expense"] == "10000.00" and CashJournalEntry.objects.count() == 1
    assert CashJournalAllocation.objects.get(pk=original_id).is_active is False
    assert integration.finance_payment_target(finance, second.pk)["paid_amount"] == "0.00"
    assert result["history"][-1]["reason"] == "合成解除"


def test_change_replay_stale_conflict_and_failure_are_atomic(finance, config, debts):
    first, second, entry = setup_payment(finance, config, debts)
    reduced = change(finance, entry, first)
    assert change(finance, entry, first)["version"] == reduced["version"]
    with pytest.raises(HttpError):
        change(finance, entry, first, amount="5000")
    with pytest.raises(HttpError):
        change(finance, entry, second, key="stale")
    with pytest.raises(HttpError):
        change(finance, reduced, second, amount="10001", key="excess")
    assert services.cash_entry(finance, entry["id"])["allocated_amount"] == "4000.00"
    finance.is_active = False
    finance.save(update_fields=["is_active"])
    with pytest.raises(PermissionDenied):
        change(finance, entry, first)


def test_project_candidates_and_writes_require_unique_project(finance, config):
    row = record(config, "PROJECT_PAYMENT")
    assert integration.list_finance_payment_targets(finance)["items"] == []
    with pytest.raises(HttpError):
        integration.finance_payment_target_for_cash_write(finance, row.pk)


def test_same_target_reduction_preserves_refund_identity_and_rejects_broken_reference(
    finance, config, debts
):
    first, second, entry = setup_payment(finance, config, debts)
    allocation_id = entry["allocations"][0]["id"]
    services.cash_refund_entry(
        finance,
        entry["id"],
        dict(
            version=1,
            bank_account_id=default_cash_account().pk,
            kind="REFUND",
            business_date="2026-10-26",
            amount="2000",
            summary="合成退款",
            reason="合成退款",
            evidence_reference="bank",
            idempotency_key="refund",
            return_allocations=[dict(original_allocation_id=allocation_id, amount="2000")],
        ),
    )
    current = services.cash_entry(finance, entry["id"])
    reduced = change(finance, current, first)
    assert reduced["allocations"][0]["id"] == allocation_id
    with pytest.raises(HttpError):
        change(finance, reduced, first, amount="1999", key="under-refund")
    with pytest.raises(HttpError):
        change(finance, reduced, second, key="move-refund")
    with pytest.raises(HttpError):
        services.cash_unlink_allocation(
            finance,
            reduced["id"],
            allocation_id,
            dict(version=reduced["version"], idempotency_key="unlink-refund", reason="合成解除"),
        )
    assert CashJournalAllocation.objects.get(pk=allocation_id).amount == Decimal("4000")


def test_cost_and_retained_success_facts_survive_cash_correction(finance, config, monkeypatch):
    from tests.test_part_time_settlement_cost import approved

    from modules.integration.models import FinanceApprovalRecord

    row = approved(config, monkeypatch, source_completeness={"attachments": False})
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    cost = services.part_time_cost_projection([row.pk])[row.pk]
    FinanceApprovalRecord.objects.filter(pk=row.pk).update(
        read_status="FAILED", failure_reason="synthetic"
    )
    entry = services.cash_create_entry(
        finance,
        dict(
            bank_account_id=default_cash_account().pk,
            business_date="2026-10-25",
            payer="合成收款人",
            summary="合成付款",
            expense="10000",
            idempotency_key="cost-entry",
            allocations=[dict(finance_approval_id=row.pk, amount="6000")],
        ),
    )
    reduced = change(finance, entry, row)
    services.cash_unlink_allocation(
        finance,
        reduced["id"],
        reduced["allocations"][0]["id"],
        dict(version=reduced["version"], idempotency_key="cost-unlink", reason="合成解除"),
    )
    assert services.part_time_cost_projection([row.pk])[row.pk] == cost
    assert integration.finance_payment_target(finance, row.pk)["paid_amount"] == "0.00"


def test_all_unlinked_history_no_longer_blocks_transfer_guard(finance, config, debts):
    from modules.annotation.use_cases.bank_imports.service import _linked_effects
    from modules.annotation.use_cases.banking.transfers import eligible
    from modules.payroll.models import PayrollEntity

    account = default_cash_account()
    account.company = PayrollEntity.objects.create(code="CASH-UNLINK", name=account.holder_name)
    account.save(update_fields=["company"])
    first, second, entry = setup_payment(finance, config, debts)
    assert not eligible(CashJournalEntry.objects.get(pk=entry["id"]))
    assert _linked_effects(CashJournalEntry.objects.get(pk=entry["id"]))
    services.cash_unlink_allocation(
        finance,
        entry["id"],
        entry["allocations"][0]["id"],
        dict(version=entry["version"], idempotency_key="guard-unlink", reason="合成解除"),
    )
    assert eligible(CashJournalEntry.objects.get(pk=entry["id"]))
    assert not _linked_effects(CashJournalEntry.objects.get(pk=entry["id"]))


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("shared_entry", [False, True])
def test_concurrent_increases_share_entry_and_approval_capacity(
    finance, config, debts, shared_entry
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections

    from modules.iam.models import User

    first, second, initial = setup_payment(finance, config, debts)
    left = change(finance, initial, first, amount="3000")
    if shared_entry:
        right = services.cash_append_allocations(
            finance,
            left["id"],
            dict(
                version=left["version"],
                idempotency_key="second-share",
                allocations=[dict(finance_approval_id=second.pk, amount="3000")],
            ),
        )
        left = right
        left_line = next(x for x in right["allocations"] if x["finance_approval_id"] == first.pk)
        right_line = next(x for x in right["allocations"] if x["finance_approval_id"] == second.pk)
    else:
        right = services.cash_create_entry(
            finance,
            dict(
                bank_account_id=default_cash_account().pk,
                business_date="2026-10-25",
                payer="合成收款人",
                summary="第二笔付款",
                expense="10000",
                idempotency_key="second-entry",
                allocations=[dict(finance_approval_id=first.pk, amount="3000")],
            ),
        )
        left_line, right_line = left["allocations"][0], right["allocations"][0]
    barrier = Barrier(2)
    actor_id = finance.pk

    def worker(item):
        entry, line, key = item
        close_old_connections()
        try:
            actor = User.objects.get(pk=actor_id)
            barrier.wait(timeout=15)
            services.cash_change_allocation(
                actor,
                entry["id"],
                line["id"],
                dict(
                    version=entry["version"],
                    idempotency_key=key,
                    finance_approval_id=line["finance_approval_id"],
                    amount="6000",
                    reason="并发更正",
                ),
            )
            return "saved"
        except HttpError:
            return "conflict"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(
            executor.map(
                worker, [(left, left_line, "race-left"), (right, right_line, "race-right")]
            )
        )
    assert sorted(outcomes) == ["conflict", "saved"]
    from django.db.models import Sum

    effective = CashJournalAllocation.objects.filter(is_active=True)
    if shared_entry:
        assert effective.filter(entry_id=left["id"]).aggregate(total=Sum("amount"))[
            "total"
        ] == Decimal("9000")
    else:
        assert services.finance_approval_cash_totals([first.pk])[first.pk] == Decimal("9000")


def test_http_change_unlink_validates_version_and_preserves_scope(settings, config, debts):
    from django.test import Client

    from granular_helpers import create_ready_actor
    from modules.iam.models import FeishuIdentity

    actor, _ = create_ready_actor(settings, suffix="allocation-http")
    settings.FEISHU_ALLOWED_TENANT_KEYS.append(config.tenant.tenant_key)
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    first, second, entry = setup_payment(actor, config, debts)
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    base = f"/api/v1/annotation-projects/cash-journal/{entry['id']}/allocations/"
    response = client.patch(
        base + entry["allocations"][0]["id"],
        data=dict(
            version=entry["version"],
            idempotency_key="http-change",
            finance_approval_id=second.pk,
            amount="4000",
            reason="合成更正",
        ),
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    changed = response.json()
    unlink_url = base + changed["allocations"][0]["id"] + "/unlink"
    body = dict(version=changed["version"], idempotency_key="http-unlink", reason="合成解除")
    response = client.post(unlink_url, data=body, content_type="application/json")
    assert response.status_code == 200, response.content
    assert response.json()["allocated_amount"] == "0.00"
    assert client.post(unlink_url, data=body, content_type="application/json").status_code == 200
    actor.is_active = False
    actor.save(update_fields=["is_active"])
    assert client.post(unlink_url, data=body, content_type="application/json").status_code in {
        401,
        403,
    }


def test_replay_revalidates_revoked_permissions_on_stale_actor(finance, config, debts):
    from modules.iam.models import User

    first, second, entry = setup_payment(finance, config, debts)
    reduced = change(finance, entry, first)
    data = dict(version=reduced["version"], idempotency_key="revoke-unlink", reason="合成解除")
    allocation_id = reduced["allocations"][0]["id"]
    services.cash_unlink_allocation(finance, entry["id"], allocation_id, data)
    User.objects.filter(pk=finance.pk).update(is_superuser=False)
    with pytest.raises(PermissionDenied):
        services.cash_unlink_allocation(finance, entry["id"], allocation_id, data)
    with pytest.raises(PermissionDenied):
        change(finance, entry, first)


@pytest.mark.parametrize("field", ["allocation_amount", "finance_approval_id"])
def test_unlink_replay_requires_current_allocation_field_edits(
    finance, config, debts, settings, field
):
    from finance_test_helpers import grant_finance
    from granular_helpers import (
        activate_granular_permissions,
        attach_company_fixture,
        create_ready_actor,
        grant_operation,
    )

    first, second, entry = setup_payment(finance, config, debts)
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix=f"unlink-field-{field}")
    settings.FEISHU_ALLOWED_TENANT_KEYS.append(config.tenant.tenant_key)
    attach_company_fixture(person)
    grant_finance(person, "cash", "finance_approval")
    for code in [
        "annotation.view_cash_journal",
        "annotation.allocate_cash_entry",
        "integration.view_finance_approval",
    ]:
        grant_operation(person, code)
    body = dict(version=entry["version"], idempotency_key="field-unlink", reason="合成解除")
    allocation_id = entry["allocations"][0]["id"]
    services.cash_unlink_allocation(actor, entry["id"], allocation_id, body)
    grant_operation(person, f"iam.fin_cash_{field}_edit", effect="deny")
    with pytest.raises(PermissionDenied):
        services.cash_unlink_allocation(actor, entry["id"], allocation_id, body)


@pytest.mark.parametrize("operation", ["change", "unlink", "append"])
def test_unassigned_bank_fact_cannot_gain_approval_corrections(finance, config, debts, operation):
    first, second, entry = setup_payment(finance, config, debts)
    CashJournalEntry.objects.filter(pk=entry["id"]).update(bank_account=None)
    with pytest.raises(HttpError):
        if operation == "change":
            change(finance, entry, second)
        elif operation == "unlink":
            services.cash_unlink_allocation(
                finance,
                entry["id"],
                entry["allocations"][0]["id"],
                dict(
                    version=entry["version"], idempotency_key="bankless-unlink", reason="合成解除"
                ),
            )
        else:
            services.cash_append_allocations(
                finance,
                entry["id"],
                dict(
                    version=entry["version"],
                    idempotency_key="bankless-append",
                    allocations=[dict(finance_approval_id=second.pk, amount="1000")],
                ),
            )
    assert (
        CashJournalAllocation.objects.filter(entry_id=entry["id"], is_active=True)
        .get()
        .finance_approval_id
        == first.pk
    )


@pytest.mark.parametrize("status", ["DISABLED", "CLOSED"])
def test_existing_bank_payment_can_be_corrected_after_account_disabled(
    finance, config, debts, status
):
    from modules.annotation.models.banking import BankAccount

    first, second, entry = setup_payment(finance, config, debts)
    BankAccount.objects.filter(pk=entry["bank_account_id"]).update(status=status)
    reduced = change(finance, entry, first)
    result = services.cash_unlink_allocation(
        finance,
        reduced["id"],
        reduced["allocations"][0]["id"],
        dict(version=reduced["version"], idempotency_key="closed-unlink", reason="合成解除"),
    )
    assert result["expense"] == "10000.00" and result["allocated_amount"] == "0.00"


def test_mixed_payment_reports_only_supported_refunds(config, finance):
    loan = record(config, "LOAN_REQUEST")
    expense = record(config, "EXPENSE_CLAIM")
    account_id = default_cash_account().pk
    row = services.cash_create_entry(
        finance,
        dict(
            bank_account_id=account_id,
            business_date="2026-01-02",
            payer="worker",
            summary="mixed",
            expense="100.00",
            idempotency_key="mixed",
            allocations=[
                dict(finance_approval_id=loan.pk, amount="40.00"),
                dict(finance_approval_id=expense.pk, amount="60.00"),
            ],
        ),
    )
    initial = (
        row["can_repay"],
        row["repayable_amount"],
        row["can_refund"],
        row["refundable_amount"],
    )
    line = CashJournalAllocation.objects.get(entry_id=row["id"], finance_approval_id=loan.pk)
    data = dict(
        version=1,
        bank_account_id=account_id,
        kind="LOAN_REPAYMENT",
        business_date="2026-01-03",
        amount="40.00",
        summary="return",
        reason="actual",
        evidence_reference="bank",
        idempotency_key="repay",
        return_allocations=[dict(original_allocation_id=str(line.pk), amount="40.00")],
    )
    services.cash_refund_entry(finance, row["id"], data)
    final = services.cash_entry(finance, row["id"])
    with pytest.raises(HttpError) as err:
        services.cash_refund_entry(
            finance,
            row["id"],
            dict(
                data,
                idempotency_key="more",
                amount="0.01",
                return_allocations=[dict(original_allocation_id=str(line.pk), amount="0.01")],
            ),
        )
    assert err.value.status_code == 409
    after = (
        final["can_repay"],
        final["repayable_amount"],
        final["can_refund"],
        final["refundable_amount"],
    )
    assert (initial, after) == ((True, "40.00", True, "60.00"), (False, "0.00", True, "60.00"))

    # The repaid loan is no longer eligible for payment. Its reversal must not
    # lock the other approval's refund or free the original loan allocation.
    loan.conclusion = "REVERTED"
    loan.save(update_fields=["conclusion"])
    updated = services.cash_entry(finance, row["id"])
    assert updated["can_refund"] and not updated["can_repay"]
    other = CashJournalAllocation.objects.get(entry_id=row["id"], finance_approval=expense)
    command = dict(
        data,
        idempotency_key="expense-return",
        kind="REFUND",
        amount="60.00",
        return_allocations=[dict(original_allocation_id=str(other.pk), amount="60.00")],
    )
    refund = services.cash_refund_entry(finance, row["id"], command)
    assert refund["income"] == "60.00"
    assert services.cash_refund_entry(finance, row["id"], command)["id"] == refund["id"]
    assert not services.cash_entry(finance, row["id"])["can_refund"]
    assert CashJournalAllocation.objects.get(pk=line.pk).is_active


def test_revoked_approval_can_release_payment_but_cannot_receive_more(finance, config, debts):
    first, _, entry = setup_payment(finance, config, debts)
    line = CashJournalAllocation.objects.get(entry_id=entry["id"])
    first.conclusion = "REVERTED"
    first.save(update_fields=["conclusion"])
    result = services.cash_unlink_allocation(
        finance,
        entry["id"],
        line.pk,
        dict(version=entry["version"], reason="错误关联", idempotency_key="release"),
    )
    assert result["expense"] == result["unallocated_amount"] == "10000.00"
    with pytest.raises(HttpError) as exc:
        services.cash_append_allocations(
            finance,
            entry["id"],
            dict(
                version=result["version"],
                idempotency_key="repay-revoked",
                allocations=[dict(finance_approval_id=first.pk, amount="1.00")],
            ),
        )
    assert exc.value.status_code == 409
