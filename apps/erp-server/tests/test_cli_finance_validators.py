"""The browser and CLI share read-only finance validation."""

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from ninja.errors import HttpError
from tests.test_finance_1030_cash import debts as debts
from tests.test_finance_1030_cash import finance as finance
from tests.test_finance_1030_cash import invoice_payload, payload
from tests.test_rev7_group_invoices import approved_group
from tests.test_rev7_group_invoices import configure as configure

from erp_server.business import validated
from modules.annotation.models import AcceptanceBillingRequest
from modules.annotation.models.cash_journal import CashJournalEntry
from modules.annotation.models.settlement import SettlementInvoice
from modules.annotation.settlement_schemas import (
    InvoiceReceiptRegister,
    SettlementGroupInvoiceCreate,
)
from modules.annotation.use_cases import group_invoices
from modules.annotation.use_cases.operations import cash_business_links, invoice_receipts

pytestmark = pytest.mark.django_db


def test_link_validation_checks_balance_without_writing(finance, debts):
    validate = getattr(cash_business_links, "validate_links", None)
    assert callable(validate), "shared pure link validation missing"
    targets = cash_business_links.resolve_links(
        finance,
        [{"receivable_id": debts[0].pk, "amount": Decimal("6001")}],
        income=True,
        lock=False,
    )
    with pytest.raises(HttpError) as caught:
        validate(finance, targets)
    assert caught.value.status_code == 409
    assert not CashJournalEntry.objects.exists()


def test_cumulative_validation_is_pure_and_returns_only_delta(finance, debts):
    validate = getattr(invoice_receipts, "validate_cumulative_receipt", None)
    assert callable(validate), "shared cumulative validation missing"
    debt = debts[0]
    invoice = debt.invoice_allocation.invoice
    debt.refresh_from_db()
    invoice.refresh_from_db()
    data = validated(InvoiceReceiptRegister, invoice_payload(debt, "100.00"))
    previous, delta = validate(invoice, [debt], data)
    assert previous == Decimal("0")
    assert delta == [{"receivable_id": debt.pk, "amount": Decimal("100")}]
    assert not CashJournalEntry.objects.exists()
    assert invoice.version == 1


def test_group_validation_is_pure_and_rejects_changed_target():
    validate = getattr(group_invoices, "validate_group_invoice", None)
    assert callable(validate), "shared group invoice validation missing"
    _, _, _, _, group, batches, body = approved_group()
    data = validated(SettlementGroupInvoiceCreate, body)
    requests = {r.batch_id: r for r in AcceptanceBillingRequest.objects.filter(batch__in=batches)}
    targets, snapshots, details, due_date = validate(
        group, group.handoff, {b.pk: b for b in batches}, requests, data
    )
    assert set(targets) == set(requests)
    assert len(snapshots) == 2
    assert details
    assert not SettlementInvoice.objects.exists()
    requests[batches[0].pk].current_target_amount = Decimal("1")
    with pytest.raises(HttpError):
        validate(group, group.handoff, {b.pk: b for b in batches}, requests, data)


def test_invoice_reference_inspection_has_no_storage_probe(monkeypatch):
    from modules.integration import services
    from modules.integration.use_cases import controlled_files

    inspect = getattr(services, "inspect_file_reference", None)
    assert callable(inspect), "public pure file reference inspection missing"
    client, _, project, _, _, _, body = approved_group()
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    monkeypatch.setattr(controlled_files, "get_file_storage", lambda *_: pytest.fail("storage IO"))
    result = inspect(actor, body["invoice_file_id"], project_id=project.pk, purpose="INVOICE")
    assert set(result) == {"file_id", "fingerprint"}
    assert result["file_id"] == body["invoice_file_id"]
    assert len(result["fingerprint"]) == 64


def test_legacy_invoice_validation_is_pure(finance, debts):
    from modules.annotation.settlement_schemas import SettlementInvoiceCreate
    from modules.annotation.use_cases import settlements

    validate = getattr(settlements, "validate_invoice_create", None)
    assert callable(validate), "shared legacy invoice validation missing"
    debt = debts[0]
    project = debt.project
    project.customer.taxpayer_id = "TEST-TAX"
    project.customer.save()
    SettlementInvoice.objects.filter(pk=debt.invoice_allocation.invoice_id).update(
        status="REVERSED"
    )
    data = validated(
        SettlementInvoiceCreate,
        {
            "project_id": project.pk,
            "invoice_no": "PURE-LEGACY",
            "issued_on": "2026-01-01",
            "invoice_file_id": 1,
            "amount": "6000.00",
            "idempotency_key": "pure-legacy",
            "allocations": [{"batch_id": debt.batch_id, "amount": "6000.00"}],
        },
    )
    batches, buyers, details, due_date = validate(project, data, lock=False)
    assert list(batches) == [debt.batch_id]
    assert buyers[debt.batch_id]["taxpayer_id"] == "TEST-TAX"
    assert SettlementInvoice.objects.count() == 2
    data["allocations"][0]["amount"] = Decimal("1")
    with pytest.raises(HttpError):
        validate(project, data, lock=False)


@pytest.mark.parametrize("target", ["0", "1"])
def test_retired_zero_group_rejects_any_target_without_work_writes(target):
    from modules.annotation import services
    from modules.annotation.models.project_flow import ProjectWorkItem

    browser, _, _, _, group, batches, _ = approved_group(second_amount="0")
    actor = get_user_model().objects.get(pk=browser.session["_auth_user_id"])
    AcceptanceBillingRequest.objects.filter(batch__in=batches).update(current_target_amount=target)
    requests_before = list(AcceptanceBillingRequest.objects.values())
    work_before = list(ProjectWorkItem.objects.values())
    with pytest.raises(HttpError, match="PMO") as caught:
        services.complete_zero_acceptance_group(actor, group.pk, {"reason": "无需开票"})
    assert caught.value.status_code == 409
    assert list(AcceptanceBillingRequest.objects.values()) == requests_before
    assert list(ProjectWorkItem.objects.values()) == work_before


def test_cash_append_validation_rejects_stale_version_without_write(finance, debts):
    from modules.annotation import services
    from modules.annotation.cash_schemas import CashAllocationAppend
    from modules.annotation.use_cases.operations import cash_commands

    validate = getattr(cash_commands, "validate_append", None)
    assert callable(validate), "shared cash append validation missing"
    created = services.cash_create_entry(finance, payload(debts[0]))
    entry = CashJournalEntry.objects.get(pk=created["id"])
    data = cash_commands._validate(
        CashAllocationAppend,
        {
            "version": 2,
            "idempotency_key": "pure-append",
            "allocations": [{"receivable_id": debts[1].pk, "amount": "1"}],
        },
    )
    with pytest.raises(HttpError) as caught:
        validate(entry, data)
    assert caught.value.status_code == 409
    entry.refresh_from_db()
    assert entry.version == 1


def test_reverse_validation_rejects_paid_invoice_without_changing_status(finance, debts):
    from modules.annotation import services
    from modules.annotation.use_cases import settlements

    validate = getattr(settlements, "validate_invoice_reverse", None)
    assert callable(validate), "shared invoice reversal validation missing"
    services.cash_create_entry(finance, payload(debts[0]))
    invoice = SettlementInvoice.objects.get(pk=debts[0].invoice_allocation.invoice_id)
    with pytest.raises(HttpError) as caught:
        validate(invoice, {"version": invoice.version, "reason": "核对", "evidence_url": ""})
    assert caught.value.status_code == 409
    invoice.refresh_from_db()
    assert invoice.status == "ISSUED"


def test_retired_prepared_invoice_public_entry_rejects_existing_proof_inside_atomic(monkeypatch):
    from django.db import transaction

    from modules.annotation import services
    from modules.integration.services import prepare_file_reference
    from modules.integration.use_cases import controlled_files

    client, _, project, _, _, _, body = approved_group()
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    proof = prepare_file_reference(
        actor, body["invoice_file_id"], project_id=project.pk, purpose="INVOICE"
    )
    monkeypatch.setattr(
        controlled_files, "get_file_storage", lambda *_: pytest.fail("locked storage IO")
    )
    with transaction.atomic(), pytest.raises(HttpError) as caught:
        services.create_group_invoice_prepared(actor, body, prepared=proof)
    assert caught.value.status_code == 409
    assert not SettlementInvoice.objects.exists()
