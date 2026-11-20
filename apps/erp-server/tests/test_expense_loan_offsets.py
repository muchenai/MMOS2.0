from decimal import Decimal

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from tests.test_finance_payment_targets import (
    actor as actor,
)
from tests.test_finance_payment_targets import cash, record
from tests.test_finance_payment_targets import (
    config as config,
)
from tests.test_finance_payment_targets import (
    configure as configure,
)

from modules.annotation import services
from modules.annotation.models import CashJournalEntry, ExpenseLoanOffset

pytestmark = pytest.mark.django_db


@pytest.fixture
def offset_setup(actor, config):
    actor.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="annotation",
            codename__in=["view_cash_journal", "manage_cash_journal"],
        )
    )
    expense = record(config, source_applicant_open_id="ou_test")
    loan = record(config, "LOAN_REQUEST", source_applicant_open_id="ou_test")
    entry = cash(actor, loan, amount="80.00")
    entry.expense = Decimal("80.00")
    entry.save()
    return actor, expense, loan, entry.allocations.get()


def payload(allocation, amount="30.00", key="offset"):
    return {
        "idempotency_key": key,
        "lines": [{"loan_allocation_id": str(allocation.pk), "amount": amount}],
    }


def test_offset_partial_replay_reverse_has_no_cash_impact(offset_setup):
    actor, expense, loan, allocation = offset_setup
    before = list(CashJournalEntry.objects.values())
    data = payload(allocation)
    result = services.expense_loan_offset_create(actor, expense.pk, data)
    assert result["offset_amount"] == "30.00"
    assert result["unsettled_amount"] == "70.00"
    assert services.expense_loan_offset_create(actor, expense.pk, data) == result
    assert list(CashJournalEntry.objects.values()) == before
    result = services.expense_loan_offset_reverse(
        actor,
        expense.pk,
        result["items"][0]["id"],
        {"idempotency_key": "reverse", "reason": "录入更正"},
    )
    assert result["offset_amount"] == "0.00"
    assert result["items"][0]["reversed_at"]
    assert list(CashJournalEntry.objects.values()) == before


@pytest.mark.parametrize("amount", ["80.01", "101.00", "0.00", "-1.00", "NaN", "1.001"])
def test_offset_rejects_excess_or_invalid(offset_setup, amount):
    actor, expense, loan, allocation = offset_setup
    with pytest.raises(HttpError):
        services.expense_loan_offset_create(actor, expense.pk, payload(allocation, amount))
    assert not ExpenseLoanOffset.objects.exists()


@pytest.mark.parametrize(
    "changes",
    [
        {"source_applicant_open_id": "ou_other"},
        {"source_applicant_open_id": ""},
        {"currency": "USD"},
        {"conclusion": "REJECTED"},
        {"last_success_at": None},
    ],
)
def test_offset_rejects_ineligible_source(offset_setup, changes):
    actor, expense, loan, allocation = offset_setup
    for key, value in changes.items():
        setattr(loan, key, value)
    loan.save()
    with pytest.raises(HttpError):
        services.expense_loan_offset_create(actor, expense.pk, payload(allocation))


def test_offset_replay_conflict_and_permission_revocation(offset_setup):
    actor, expense, loan, allocation = offset_setup
    services.expense_loan_offset_create(actor, expense.pk, payload(allocation))
    with pytest.raises(HttpError):
        services.expense_loan_offset_create(actor, expense.pk, payload(allocation, "31.00"))
    actor.user_permissions.clear()
    with pytest.raises(PermissionDenied):
        services.expense_loan_offset_create(actor, expense.pk, payload(allocation))


def test_multiple_loans_exact_settlement(offset_setup, config):
    actor, expense, loan, allocation = offset_setup
    other = record(
        config, "LOAN_REQUEST", source_instance_code="second", source_applicant_open_id="ou_test"
    )
    second = cash(actor, other, amount="20.00").allocations.get()
    data = payload(allocation, "80.00")
    data["lines"].append({"loan_allocation_id": str(second.pk), "amount": "20.00"})
    result = services.expense_loan_offset_create(actor, expense.pk, data)
    assert result["unsettled_amount"] == "0.00"
    assert len(result["items"]) == 2
    assert not result["can_create"]
    assert services.expense_loan_offset_candidates(actor, expense.pk)["items"] == []


def test_reversal_survives_source_invalidation(offset_setup):
    actor, expense, loan, allocation = offset_setup
    result = services.expense_loan_offset_create(actor, expense.pk, payload(allocation))
    loan.conclusion = "REJECTED"
    loan.save()
    expense.source_applicant_open_id = ""
    expense.save()
    assert services.expense_loan_offset_detail(actor, expense.pk)["blocked_reason"]
    result = services.expense_loan_offset_reverse(
        actor,
        expense.pk,
        result["items"][0]["id"],
        {"idempotency_key": "undo", "reason": "审批更正"},
    )
    assert result["offset_amount"] == "0.00"


def test_no_disbursement_and_duplicate_lines(offset_setup):
    actor, expense, loan, allocation = offset_setup
    data = payload(allocation)
    data["lines"] *= 2
    with pytest.raises(HttpError):
        services.expense_loan_offset_create(actor, expense.pk, data)
    allocation.entry.status = "VOIDED"
    allocation.entry.save()
    with pytest.raises(HttpError):
        services.expense_loan_offset_create(actor, expense.pk, payload(allocation))


def test_expense_cash_payment_consumes_offset_capacity(offset_setup):
    actor, expense, loan, allocation = offset_setup
    cash(actor, expense, amount="90.00")
    with pytest.raises(HttpError):
        services.expense_loan_offset_create(actor, expense.pk, payload(allocation, "11.00"))


def test_unknown_amount_is_not_zero(offset_setup):
    actor, expense, loan, allocation = offset_setup
    expense.approved_amount = None
    expense.save()
    detail = services.expense_loan_offset_detail(actor, expense.pk)
    assert detail["approved_amount"] is None
    assert detail["unsettled_amount"] is None
    assert detail["blocked_reason"] and not detail["can_create"]


def test_company_change_with_same_identity_is_blocked(offset_setup):
    from modules.organization.models import Organization

    actor, expense, loan, allocation = offset_setup
    services.expense_loan_offset_create(actor, expense.pk, payload(allocation))
    other = Organization.objects.create(
        organization_code="OTHER", organization_name="另一公司", organization_type="COMPANY"
    )
    source_config = expense.config
    source_config.company = other
    source_config.save()
    with pytest.raises(HttpError):
        services.expense_loan_offset_create(actor, expense.pk, payload(allocation, key="second"))


def test_changed_loan_identity_freezes_expense_summary(offset_setup):
    actor, expense, loan, allocation = offset_setup
    services.expense_loan_offset_create(actor, expense.pk, payload(allocation))
    loan.source_applicant_open_id = "ou_changed"
    loan.save()
    detail = services.expense_loan_offset_detail(actor, expense.pk)
    assert not detail["can_create"]
    assert detail["blocked_reason"]


def test_audit_records_once_on_replay(offset_setup):
    from modules.audit.models import BusinessOperation

    actor, expense, loan, allocation = offset_setup
    result = services.expense_loan_offset_create(actor, expense.pk, payload(allocation))
    services.expense_loan_offset_create(actor, expense.pk, payload(allocation))
    assert BusinessOperation.objects.filter(action="expense_loan_offset.create").count() == 1
    data = {"idempotency_key": "undo", "reason": "更正"}
    services.expense_loan_offset_reverse(actor, expense.pk, result["items"][0]["id"], data)
    services.expense_loan_offset_reverse(actor, expense.pk, result["items"][0]["id"], data)
    assert BusinessOperation.objects.filter(action="expense_loan_offset.reverse").count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_offsets_cannot_overallocate(offset_setup):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections

    from modules.iam.models import User

    actor, expense, loan, allocation = offset_setup
    barrier = Barrier(2)

    def submit(key):
        close_old_connections()
        try:
            user = User.objects.get(pk=actor.pk)
            barrier.wait(timeout=15)
            try:
                services.expense_loan_offset_create(
                    user, expense.pk, payload(allocation, "50.00", key)
                )
                return "ok"
            except HttpError as exc:
                return exc.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(submit, ["first", "second"]))
    assert sorted(str(r) for r in results) == ["409", "ok"]
    assert ExpenseLoanOffset.objects.count() == 1


def test_offset_http_contract_decimal_and_reversal(offset_setup):
    from ninja.testing import TestClient

    from modules.annotation.expense_loan_offset_api import router

    actor, expense, loan, allocation = offset_setup
    client = TestClient(router)
    path = f"/expense-loan-offsets/{expense.pk}"
    response = client.get(path + "/candidates?limit=1", auth=actor)
    assert response.status_code == 200
    assert response.json()["items"][0]["outstanding_amount"] == "80.00"
    response = client.post(path, json=payload(allocation), auth=actor)
    assert response.status_code == 200
    data = response.json()
    assert data["offset_amount"] == "30.00"
    assert data["items"][0]["loan_allocation_id"] == str(allocation.pk)
    response = client.post(
        f"{path}/{data['items'][0]['id']}/reverse",
        json={"reason": "更正", "idempotency_key": "http-undo"},
        auth=actor,
    )
    assert response.status_code == 200
    assert response.json()["offset_amount"] == "0.00"


def test_expense_refund_correction_cannot_restore_cash_above_settlement(offset_setup):
    from modules.annotation.models import CashJournalAllocation

    actor, expense, loan, allocation = offset_setup
    actor.is_superuser = True
    actor.save()
    original = cash(actor, expense, amount="100.00")
    original.expense = Decimal("100.00")
    original.save()
    refund = CashJournalEntry.objects.create(
        original_entry=original,
        business_date="2026-11-01",
        summary="refund",
        income="50.00",
        expense="0.00",
        status="ACTIVE",
        inclusion_state="POSTED",
        source_kind="ACTUAL_RETURN",
        created_by=actor,
        idempotency_key="refund",
        request_hash="f" * 64,
    )
    CashJournalAllocation.objects.create(
        entry=refund, finance_approval=expense, return_of=original.allocations.get(), amount="50.00"
    )
    services.expense_loan_offset_create(actor, expense.pk, payload(allocation, "50.00"))
    with pytest.raises(HttpError, match="抵扣"):
        services.cash_correct_entry(
            actor,
            refund.pk,
            dict(
                version=1,
                reason="更正",
                evidence_reference="bank",
                idempotency_key="correct-refund",
            ),
        )
    refund.refresh_from_db()
    assert refund.status == "ACTIVE"
