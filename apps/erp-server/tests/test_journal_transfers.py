"""Journal-scoped transfer lookup must filter before pagination."""

import pytest
from django.core.exceptions import PermissionDenied
from tests.test_bank_accounts import actor as actor
from tests.test_bank_http import client as client
from tests.test_bank_transfers import cash, setup_accounts

from modules.annotation import services
from modules.annotation.models.cash_journal import CashJournalEntry
from modules.iam.models import User

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("incoming", [False, True])
def test_current_entry_candidates_are_paged_without_unrelated_pairs(actor, incoming):
    source, target = setup_accounts(actor)
    outgoing = [cash(actor, source, f"out-{i}") for i in range(3)]
    incoming_rows = [cash(actor, target, f"in-{i}", incoming=True) for i in range(3)]
    selected = incoming_rows[-1] if incoming else outgoing[-1]
    page = services.bank_transfer_candidates(actor, entry_id=selected.pk, offset=1, limit=1)
    assert page["count"] == 3
    assert len(page["items"]) == 1
    pair = page["items"][0]
    assert pair["incoming_entry_id" if incoming else "outgoing_entry_id"] == selected.pk
    assert pair["outgoing_entry_id" if incoming else "incoming_entry_id"] == (
        outgoing[1].pk if incoming else incoming_rows[1].pk
    )


def test_journal_pair_lookup_and_cancel_preserve_cash_and_balances(actor):
    source, target = setup_accounts(actor)
    outgoing = cash(actor, source, "out")
    incoming = cash(actor, target, "in", incoming=True)
    assert services.cash_entry(actor, outgoing.pk)["can_manage_transfer"] is True
    pair = services.bank_transfer_create(
        actor,
        dict(
            outgoing_entry_id=outgoing.pk,
            incoming_entry_id=incoming.pk,
            outgoing_version=1,
            incoming_version=1,
            idempotency_key="pair",
        ),
    )
    page = services.bank_transfer_candidates(actor, entry_id=incoming.pk)
    assert page["items"] == []
    assert [row["id"] for row in page["transfers"]] == [pair["id"]]
    balance = services.bank_balances(actor)["total_balance"]
    services.bank_transfer_cancel(
        actor,
        pair["id"],
        dict(
            version=pair["version"],
            reason="重新核对",
            idempotency_key="cancel",
        ),
    )
    assert CashJournalEntry.objects.count() == 2
    assert services.bank_balances(actor)["total_balance"] == balance
    assert services.cash_overview(actor)["income"] == "20.00"


def test_transfer_candidates_require_existing_permission(actor):
    source, _ = setup_accounts(actor)
    outgoing = cash(actor, source, "out")
    denied = User.objects.create_user(username="no-transfer")
    with pytest.raises(PermissionDenied):
        services.bank_transfer_candidates(denied, entry_id=outgoing.pk)


def test_http_exposes_scoped_candidates_and_journal_capability(actor, client):
    source, target = setup_accounts(actor)
    outgoing = cash(actor, source, "out")
    incoming = cash(actor, target, "in", incoming=True)
    response = client.get(
        "/api/v1/annotation-projects/bank-transfers/candidates", {"entry_id": incoming.pk}
    )
    assert response.status_code == 200
    assert response.json()["items"][0]["outgoing_entry_id"] == outgoing.pk
    detail = client.get(f"/api/v1/annotation-projects/cash-journal/{incoming.pk}")
    assert detail.status_code == 200
    assert detail.json()["can_manage_transfer"] is True
    assert (
        client.get(
            "/api/v1/annotation-projects/bank-transfers/candidates", {"entry_id": 0}
        ).status_code
        == 422
    )


def test_detail_hides_transfer_action_when_existing_transfer_permission_denied(actor, monkeypatch):
    source, _ = setup_accounts(actor)
    outgoing = cash(actor, source, "out")

    def denied(_actor):
        raise PermissionDenied

    monkeypatch.setattr("modules.annotation.use_cases.banking.transfers.transfer_access", denied)
    assert services.cash_entry(actor, outgoing.pk)["can_manage_transfer"] is False
