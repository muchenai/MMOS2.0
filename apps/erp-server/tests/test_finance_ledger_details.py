"""Financial deep links use the exact list authorization and read projections."""

from datetime import date

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import Client
from tests.granular_settlement_helpers import create_settlement_context
from tests.legacy_invoice_helpers import seed_client_invoice
from tests.test_granular_settlement import facts, grant
from tests.test_rev7_group_invoices import approved_group
from tests.test_rev7_group_invoices import configure as configure

from finance_test_helpers import grant_finance
from modules.annotation import services
from modules.annotation.models import Project
from modules.annotation.models.cash_journal import CashJournalEntry
from modules.annotation.models.settlement import (
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceipt,
    SettlementReceivable,
)
from modules.audit.models import BusinessOperation
from modules.hr.models import Person

pytestmark = pytest.mark.django_db
BASE = "/api/v1/annotation-projects/settlement"


def counts():
    return tuple(
        model.objects.count()
        for model in (
            SettlementInvoice,
            SettlementReceipt,
            ReceiptAllocation,
            CashJournalEntry,
            BusinessOperation,
        )
    )


def merged_invoice():
    client, pm, project, second, group, batches, body = approved_group()
    invoice = seed_client_invoice(client, body)
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    receipt = SettlementReceipt.objects.create(
        project=project,
        actor=actor,
        reference="DETAIL-EXISTING-RECEIPT",
        amount="20.00",
        received_on=date(2026, 10, 21),
        idempotency_key="detail-existing-receipt",
        request_hash="fixture",
    )
    ReceiptAllocation.objects.create(
        receipt=receipt,
        receivable=SettlementReceivable.objects.get(batch=batches[0]),
        amount="10.00",
        actor=actor,
    )
    return client, pm, project, second, invoice, receipt


def test_direct_ledger_get_is_readonly_and_matches_list_facts():
    client, _, _, _, invoice, receipt = merged_invoice()
    before = counts()
    for plural, pk in (("invoices", invoice["id"]), ("receipts", receipt.pk)):
        listed = client.get(f"{BASE}/{plural}")
        assert listed.status_code == 200, listed.content
        expected = next(row for row in listed.json()["items"] if row["id"] == pk)
        response = client.get(f"{BASE}/{plural}/{pk}")
        assert response.status_code == 200, response.content
        assert response.json() == expected
        assert client.post(f"{BASE}/{plural}/{pk}").status_code == 405
    assert counts() == before


@pytest.mark.parametrize("plural", ["invoices", "receipts"])
def test_ledger_deep_link_requires_session_and_hides_missing_rows(plural):
    client, _, _, _, invoice, receipt = merged_invoice()
    pk = invoice["id"] if plural == "invoices" else receipt.pk
    assert Client().get(f"{BASE}/{plural}/{pk}").status_code == 401
    assert client.get(f"{BASE}/{plural}/999999999").status_code == 404


def test_direct_merged_invoice_does_not_bypass_all_project_visibility():
    client, pm, _, second, invoice, _ = merged_invoice()
    other = Person.objects.create(employee_no="DETAIL-OTHER-PM", name="范围外项目PM")
    Project.objects.filter(pk=second.pk).update(pm=other)
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_settlement")
    )
    listing = pm.get(f"{BASE}/invoices")
    assert listing.status_code == 200 and listing.json()["count"] == 0
    assert pm.get(f"{BASE}/invoices/{invoice['id']}").status_code == 404
    assert client.get(f"{BASE}/invoices/{invoice['id']}").status_code == 200


@pytest.mark.parametrize("kind", ["invoice", "receipt"])
def test_detail_permissions_are_independent_and_revocation_is_fresh(settings, kind):
    ctx = create_settlement_context(settings, suffix="detail-" + kind)
    grant_finance(ctx.person, kind)
    invoice, _, receipt, _ = facts(ctx)
    grants = grant(ctx, "view_settlement_" + kind)
    records = {"invoice": invoice, "receipt": receipt}
    own_service = getattr(services, "settlement_" + kind + "_detail")
    other = "receipt" if kind == "invoice" else "invoice"
    assert own_service(ctx.actor, records[kind].pk)["id"] == records[kind].pk
    with pytest.raises(PermissionDenied):
        getattr(services, "settlement_" + other + "_detail")(ctx.actor, records[other].pk)
    grants[0].delete()
    with pytest.raises(PermissionDenied):
        own_service(ctx.actor, records[kind].pk)


@pytest.mark.parametrize("kind", ["invoice", "receipt"])
def test_direct_detail_preserves_self_project_scope(settings, kind):
    ctx = create_settlement_context(settings, suffix="scope-detail-" + kind)
    grant_finance(ctx.person, kind)
    invoice, _, receipt, _ = facts(ctx)
    grant(ctx, "view_settlement_" + kind, scope="self")
    record = invoice if kind == "invoice" else receipt
    read = getattr(services, "settlement_" + kind + "_detail")
    assert read(ctx.actor, record.pk)["id"] == record.pk
    Project.objects.filter(pk=ctx.project.pk).update(pm=ctx.other_person)
    with pytest.raises(Http404):
        read(ctx.actor, record.pk)
