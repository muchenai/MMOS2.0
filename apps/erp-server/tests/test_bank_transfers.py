"""Single-sided transfers remain real cash while awaiting the other account leg."""

from datetime import date
from decimal import Decimal

import pytest
from ninja.errors import HttpError
from tests.test_bank_accounts import actor as actor
from tests.test_bank_accounts import opened

from modules.annotation import services
from modules.annotation.models.banking import BankAccount
from modules.annotation.models.cash_journal import CashJournalEntry

pytestmark = pytest.mark.django_db


def setup_accounts(actor):
    source = BankAccount.objects.get(pk=opened(actor)["id"])
    target = BankAccount.objects.create(
        bank=source.bank,
        company_id=source.company_id,
        name="一般户",
        holder_name="测试公司",
        account_number="00000002",
        opening_date=date(2026, 1, 1),
        opening_amount=Decimal("0.00"),
        opening_version=1,
    )
    return source, target


def cash(actor, account, key, *, incoming=False, day=2, amount="20.00"):
    return services.post_bank_import_entry(
        actor,
        account=account,
        transaction_at=date(2026, 1, day),
        income=Decimal(amount) if incoming else Decimal("0.00"),
        expense=Decimal("0.00") if incoming else Decimal(amount),
        counterparty_name="本公司",
        summary="转账",
        transaction_reference="",
        source_key=key,
    )


def test_explicit_transfer_intent_excludes_external_totals_until_cross_day_pair(actor):
    source, target = setup_accounts(actor)
    outgoing = cash(actor, source, "out")
    fee = cash(actor, source, "fee", amount="1.00")
    command = dict(
        entry_id=outgoing.pk,
        entry_version=1,
        target_account_id=target.pk,
        idempotency_key="intent",
    )
    intent = services.bank_transfer_intent_create(actor, command)
    assert services.bank_transfer_intent_create(actor, command)["id"] == intent["id"]
    assert CashJournalEntry.objects.count() == 2
    assert services.bank_balances(actor)["total_balance"] == "79.00"
    assert services.cash_overview(actor)["expense"] == "1.00"
    with pytest.raises(HttpError):
        services.cash_refund_entry(
            actor,
            outgoing.pk,
            dict(
                version=2,
                kind="REFUND",
                bank_account_id=source.pk,
                business_date="2026-01-03",
                amount="1.00",
                summary="退款",
                reason="测试",
                evidence_reference="test",
                idempotency_key="invalid-refund",
            ),
        )
    with pytest.raises(HttpError):
        services.cash_correct_entry(
            actor,
            outgoing.pk,
            dict(
                version=2,
                reason="测试",
                evidence_reference="test",
                idempotency_key="invalid-correct",
            ),
        )
    statuses = {row["id"]: row["transfer_status"] for row in services.cash_entries(actor)["items"]}
    assert statuses == {outgoing.pk: "IN_TRANSIT", fee.pk: None}
    candidates = services.bank_transfer_candidates(actor)
    assert candidates["intents"][0]["entry_id"] == outgoing.pk
    assert [row["entry_id"] for row in candidates["entries"]] == [fee.pk]
    incoming = cash(actor, target, "in", incoming=True, day=3)
    outgoing.refresh_from_db()
    pair = services.bank_transfer_create(
        actor,
        dict(
            outgoing_entry_id=outgoing.pk,
            incoming_entry_id=incoming.pk,
            outgoing_version=outgoing.version,
            incoming_version=incoming.version,
            idempotency_key="pair",
        ),
    )
    assert pair["status"] == "ACTIVE"
    assert services.cash_entries(actor, unallocated_only=True)["total"] == 1  # bank fee only
    paired = [r for r in services.cash_entries(actor)["items"] if r["transfer_status"] == "PAIRED"]
    assert len(paired) == 2
    assert all(r["unallocated_amount"] == "0.00" for r in paired)
    assert services.cash_entry(actor, incoming.pk)["unallocated_amount"] == "0.00"
    assert services.bank_transfer_candidates(actor)["intents"] == []
    assert services.bank_balances(actor)["total_balance"] == "99.00"
    assert services.cash_overview(actor)["income"] == "0.00"
    assert services.cash_overview(actor)["expense"] == "1.00"
    services.bank_transfer_cancel(
        actor, pair["id"], dict(version=1, reason="重配", idempotency_key="unpair")
    )
    assert services.bank_transfer_candidates(actor)["intents"][0]["entry_id"] == outgoing.pk
    assert services.cash_overview(actor)["expense"] == "1.00"


def test_transfer_intent_cancel_and_account_guards(actor):
    source, target = setup_accounts(actor)
    outgoing = cash(actor, source, "out")
    command = dict(entry_id=outgoing.pk, entry_version=1, idempotency_key="intent")
    with pytest.raises(HttpError):
        services.bank_transfer_intent_create(actor, dict(command, target_account_id=source.pk))
    intent = services.bank_transfer_intent_create(actor, dict(command, target_account_id=target.pk))
    with pytest.raises(HttpError):
        services.bank_transfer_intent_create(
            actor, dict(command, target_account_id=target.pk, idempotency_key="another")
        )
    cancelled = services.bank_transfer_intent_cancel(
        actor,
        intent["id"],
        dict(version=1, reason="误标", idempotency_key="cancel"),
    )
    assert cancelled["status"] == "CANCELLED"
    assert services.cash_overview(actor)["expense"] == "20.00"
    assert CashJournalEntry.objects.count() == 1


def test_transfer_candidates_bound_queries_and_memory_before_pagination(actor):
    import tracemalloc

    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    source, target = setup_accounts(actor)
    entries = []
    for index in range(500):
        for account, incoming in ((source, False), (target, True)):
            entries.append(
                CashJournalEntry(
                    bank_account=account,
                    business_date=date(2026, 1, 2),
                    income=Decimal("20.00") if incoming else Decimal("0.00"),
                    expense=Decimal("0.00") if incoming else Decimal("20.00"),
                    payer="本公司",
                    summary="转账",
                    purpose="UNCLASSIFIED",
                    source_kind="BANK_IMPORT",
                    inclusion_state="POSTED",
                    created_by=actor,
                    idempotency_key=f"scale-{account.pk}-{index}",
                    request_hash="test",
                )
            )
    CashJournalEntry.objects.bulk_create(entries)
    tracemalloc.start()
    try:
        with CaptureQueriesContext(connection) as queries:
            result = services.bank_transfer_candidates(actor, offset=249995, limit=5)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert result["count"] == 250000
    assert len(result["items"]) == 5
    assert len(queries) < 100
    assert peak < 25_000_000


def test_transfer_candidates_respect_confirmed_counterparty_account(actor):
    source, target = setup_accounts(actor)
    other = BankAccount.objects.create(
        bank=source.bank,
        company_id=source.company_id,
        name="另户",
        holder_name="测试公司",
        account_number="00000003",
        opening_date=date(2026, 1, 1),
        opening_amount=Decimal("0.00"),
        opening_version=1,
    )
    outgoing = cash(actor, source, "out")
    cash(actor, other, "other", incoming=True)
    services.bank_transfer_intent_create(
        actor,
        dict(
            entry_id=outgoing.pk,
            entry_version=1,
            target_account_id=target.pk,
            idempotency_key="intent",
        ),
    )
    assert services.bank_transfer_candidates(actor)["count"] == 0
    incoming = cash(actor, target, "in", incoming=True)
    result = services.bank_transfer_candidates(actor)
    assert result["count"] == 1
    assert result["items"][0]["incoming_entry_id"] == incoming.pk


@pytest.mark.parametrize("unknown", [False, True])
def test_transfer_requires_bound_identical_companies_even_if_holder_names_match(actor, unknown):
    from modules.payroll.models import PayrollEntity

    source, target = setup_accounts(actor)
    other = PayrollEntity.objects.create(code="BANK-AWAY", name="第二家银行测试公司")
    target.company_id = None if unknown else other.pk
    target.save(update_fields=["company"])
    out = cash(actor, source, "out")
    inc = cash(actor, target, "in", incoming=True)
    assert services.bank_transfer_candidates(actor)["count"] == 0
    with pytest.raises(HttpError) as exc:
        services.bank_transfer_intent_create(
            actor,
            dict(
                entry_id=out.pk,
                entry_version=1,
                target_account_id=target.pk,
                idempotency_key="intent",
            ),
        )
    assert exc.value.status_code == 409
    pair = dict(
        outgoing_entry_id=out.pk,
        incoming_entry_id=inc.pk,
        outgoing_version=1,
        incoming_version=1,
        idempotency_key="pair",
    )
    with pytest.raises(HttpError) as exc:
        services.bank_transfer_create(actor, pair)
    assert exc.value.status_code == 409
    summary = services.cash_overview(actor)
    assert summary["income"] == summary["expense"] == "20.00"
    if unknown:
        assert not services.cash_entry(actor, inc.pk)["can_manage_transfer"]
        # A historical account may be explicitly bound, never auto-matched by name.
        row = services.bank_account_update(
            actor, target.pk, dict(version=target.version, company_id=source.company_id)
        )
        assert row["company_id"] == source.company_id
        assert services.bank_transfer_create(actor, pair)["status"] == "ACTIVE"
        with pytest.raises(HttpError):
            services.bank_account_update(
                actor, target.pk, dict(version=row["version"], company_id=other.pk)
            )
