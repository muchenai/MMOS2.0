from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from ninja.errors import HttpError
from tests.test_bank_imports import account as account
from tests.test_bank_imports import actor as actor
from tests.test_bank_imports import confirm
from tests.test_bank_statement_parsers import ICBC, workbook
from tests.test_finance_approval_records import config as config
from tests.test_finance_approval_records import configure as configure
from tests.test_finance_payment_targets import record

from modules.annotation import services as journal
from modules.annotation.models.cash_journal import CashJournalEntry
from modules.integration.services import finance_approval_detail

pytestmark = pytest.mark.django_db


def create_payment(actor, account, approval, amount, key):
    return journal.cash_create_entry(
        actor,
        {
            "bank_account_id": account.pk,
            "business_date": "2026-11-01",
            "payer": "测试公司",
            "summary": "对公付款",
            "expense": amount,
            "allocations": [{"finance_approval_id": approval.pk, "amount": amount}],
            "idempotency_key": key,
        },
    )


def assert_overpaid(actor, approval):
    detail = finance_approval_detail(actor, approval.pk)
    assert detail["paid_amount"] == "80.00"
    assert detail["unpaid_amount"] == "0.00"
    assert detail["payment_difference"] == "30.00"
    assert detail["payment_status"] == "OVERPAID"


@pytest.fixture
def overpaid(config, actor, account):
    approval = record(config, "CORPORATE_PAYMENT")
    create_payment(actor, account, approval, "80.00", "original-payment")
    approval.approved_amount = Decimal("50.00")
    approval.save(update_fields=["approved_amount"])
    assert_overpaid(actor, approval)
    return approval


def test_overpaid_create_rolls_back_expense(actor, account, overpaid):
    original = CashJournalEntry.objects.get()
    with pytest.raises(HttpError, match="超过审批剩余可付金额") as error:
        create_payment(actor, account, overpaid, "0.01", "additional-payment")
    assert error.value.status_code == 409
    assert CashJournalEntry.objects.get().pk == original.pk
    assert original.allocations.get().amount == Decimal("80.00")
    assert_overpaid(actor, overpaid)


def test_overpaid_append_preserves_unallocated_bank_expense(actor, account, overpaid):
    statement = workbook(
        ICBC,
        [["凭证", "00123", "2026-11-01 12:00:00", "", "0.01", "19.99", "测试方", "", "付款", ""]],
    )
    batch = journal.bank_import_preview(
        actor, account.pk, SimpleUploadedFile("expense.xlsx", statement), idempotency_key="preview"
    )
    imported_id = confirm(actor, batch)["rows"][0]["entry_id"]
    before = journal.cash_entry(actor, imported_id)
    assert before["unallocated_amount"] == "0.01"
    with pytest.raises(HttpError, match="超过审批剩余可付金额") as error:
        journal.cash_append_allocations(
            actor,
            imported_id,
            {
                "version": before["version"],
                "allocations": [{"finance_approval_id": overpaid.pk, "amount": "0.01"}],
                "idempotency_key": "allocate-import",
            },
        )
    assert error.value.status_code == 409
    after = journal.cash_entry(actor, imported_id)
    assert after["source_kind"] == "BANK_IMPORT"
    assert after["expense"] == after["unallocated_amount"] == "0.01"
    assert after["allocations"] == []
    assert after["version"] == before["version"]
    assert CashJournalEntry.objects.count() == 2
    assert_overpaid(actor, overpaid)


def test_corporate_payment_can_use_exact_remaining_amount(config, actor, account):
    approval = record(config, "CORPORATE_PAYMENT")
    create_payment(actor, account, approval, "90.00", "partial-payment")
    with pytest.raises(HttpError, match="超过审批剩余可付金额"):
        create_payment(actor, account, approval, "10.01", "excess-payment")
    create_payment(actor, account, approval, "10.00", "final-payment")
    assert finance_approval_detail(actor, approval.pk)["payment_status"] == "PAID"


def test_corporate_payment_requires_known_balance(config, actor, account):
    approval = record(config, "CORPORATE_PAYMENT", approved_amount=None)
    with pytest.raises(HttpError, match="批准金额") as error:
        create_payment(actor, account, approval, "0.01", "unknown-payment")
    assert error.value.status_code == 409
    assert not CashJournalEntry.objects.exists()


@pytest.mark.parametrize("kind", ["CORPORATE_PAYMENT", "LOAN_REQUEST"])
@pytest.mark.parametrize("conclusion", ["REJECTED", "PENDING", "CANCELED"])
def test_unapproved_corporate_payment_and_loan_cannot_be_disbursed(
    config, actor, account, kind, conclusion
):
    approval = record(config, kind, conclusion=conclusion)
    with pytest.raises(HttpError, match="通过结论") as error:
        create_payment(actor, account, approval, "10.00", f"unapproved-{kind}-{conclusion}")
    assert error.value.status_code == 409
    assert not CashJournalEntry.objects.exists()


def test_loan_request_enforces_approved_amount_cap_and_repayment_does_not_reopen_disbursement(
    config, actor, account
):
    loan = record(config, "LOAN_REQUEST", approved_amount=Decimal("100.00"))
    with pytest.raises(HttpError, match="超过审批剩余可付金额") as error:
        create_payment(actor, account, loan, "100.01", "loan-over-cap")
    assert error.value.status_code == 409
    paid = create_payment(actor, account, loan, "100.00", "loan-full")
    assert finance_approval_detail(actor, loan.pk)["payment_status"] == "PAID"
    with pytest.raises(HttpError, match="超过审批剩余可付金额"):
        create_payment(actor, account, loan, "1.00", "loan-second-disbursement")
    allocation = CashJournalEntry.objects.get(pk=paid["id"]).allocations.get()
    journal.cash_refund_entry(
        actor,
        paid["id"],
        {
            "version": 1,
            "bank_account_id": account.pk,
            "kind": "LOAN_REPAYMENT",
            "business_date": "2026-11-05",
            "amount": "100.00",
            "summary": "员工还款",
            "reason": "归还借款",
            "evidence_reference": "bank-repay",
            "idempotency_key": "loan-repay-full",
            "return_allocations": [
                {"original_allocation_id": str(allocation.pk), "amount": "100.00"}
            ],
        },
    )
    # Employee loan repayment must not reopen the approval for re-disbursement.
    with pytest.raises(HttpError, match="超过审批剩余可付金额"):
        create_payment(actor, account, loan, "10.00", "loan-redisburse-after-repay")


def test_refunded_corporate_payment_restores_unpaid_balance_for_repayment(config, actor, account):
    approval = record(config, "CORPORATE_PAYMENT", approved_amount=Decimal("100.00"))
    first = create_payment(actor, account, approval, "100.00", "corp-pay-1")
    allocation = CashJournalEntry.objects.get(pk=first["id"]).allocations.get()
    journal.cash_refund_entry(
        actor,
        first["id"],
        {
            "version": 1,
            "bank_account_id": account.pk,
            "kind": "REFUND",
            "business_date": "2026-11-02",
            "amount": "100.00",
            "summary": "退票退款",
            "reason": "账号退票",
            "evidence_reference": "bank-refund",
            "idempotency_key": "corp-refund-1",
            "return_allocations": [
                {"original_allocation_id": str(allocation.pk), "amount": "100.00"}
            ],
        },
    )
    mid = finance_approval_detail(actor, approval.pk)
    assert mid["paid_amount"] == "100.00"
    assert mid["unpaid_amount"] == "100.00"
    assert mid["payment_status"] == "UNPAID"
    assert mid["payment_difference"] == "-100.00"
    create_payment(actor, account, approval, "100.00", "corp-pay-2")
    final = finance_approval_detail(actor, approval.pk)
    assert final["paid_amount"] == "200.00"
    assert final["unpaid_amount"] == "0.00"
    assert final["payment_status"] == "PAID"
    assert final["payment_difference"] == "0.00"
