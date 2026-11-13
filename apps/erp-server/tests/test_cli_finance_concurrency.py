"""Concurrent writers commit before locked preview can bind the current ledger."""

from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from time import monotonic, sleep

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections, transaction
from ninja.errors import HttpError
from tests.test_cli_finance_preview import income_params
from tests.test_finance_1030_cash import debts as debts
from tests.test_finance_1030_cash import finance as finance
from tests.test_finance_1030_cash import payload
from tests.test_rev7_group_invoices import approved_group
from tests.test_rev7_group_invoices import configure as configure

from modules.annotation import services
from modules.annotation.models import AcceptanceBatch, AcceptanceBillingRequest, Customer
from modules.annotation.models.acceptance import AcceptanceEvent
from modules.annotation.models.acceptance_groups import AcceptanceApprovalMember
from modules.integration.models import FileObject
from modules.organization.services import lock_structure_mutation

pytestmark = pytest.mark.django_db(transaction=True)


def concurrent_change(actor, command, params, mutation):
    before = services.cli_sensitive_preview(actor, command, params)
    contender = Queue()

    def inspect():
        close_old_connections()
        try:
            current = get_user_model().objects.get(pk=actor.pk)
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                contender.put(cursor.fetchone()[0])
            with transaction.atomic():
                try:
                    return services.cli_sensitive_preview(
                        current, command, params, lock=True
                    ).bindings
                except HttpError as error:
                    return error.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            lock_structure_mutation()
            future = pool.submit(inspect)
            pid = contender.get(timeout=10)
            deadline = monotonic() + 10
            while True:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", [pid])
                    blocked = cursor.fetchone()[0]
                if blocked:
                    break
                assert monotonic() < deadline, "contender never waited on holder"
                sleep(0.01)
            mutation()
        after = future.result(timeout=20)
    assert after != before.bindings
    return after


@pytest.mark.parametrize("change", ["terms", "target", "member", "fingerprint", "purpose", "owner"])
def test_locked_group_preview_observes_related_concurrent_changes(change):
    client, _, project, _, group, batches, body = approved_group()
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    body.pop("idempotency_key")

    def mutate():
        if change == "terms":
            Customer.objects.filter(pk=project.customer_id).update(payment_terms_days=77)
        elif change == "target":
            AcceptanceBillingRequest.objects.filter(batch=batches[0]).update(
                current_target_amount=1
            )
        elif change == "member":
            batch = AcceptanceBatch.objects.create(
                project=project,
                sequence=99,
                title="新分项",
                delivery_scope="范围",
                amount=0,
                workflow_version=2,
                status="ACCEPTED",
                recorded_by=actor,
            )
            event = AcceptanceEvent.objects.create(batch=batch, action="APPROVE", recorded_by=actor)
            AcceptanceApprovalMember.objects.create(
                group=group, batch=batch, amount=0, snapshot={}, source_event=event
            )
        else:
            updates = {
                "fingerprint": {"checksum": "b" * 64},
                "purpose": {"purpose": "ACCEPTANCE"},
                "owner": {"project_id": batches[1].project_id},
            }[change]
            FileObject.objects.filter(pk=body["invoice_file_id"]).update(**updates)

    concurrent_change(actor, "settlement.group-invoice.create", body, mutate)


def test_zero_becoming_positive_is_rejected_under_locks():
    client, _, _, _, group, batches, _ = approved_group(second_amount="0")
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    AcceptanceBillingRequest.objects.filter(batch__in=batches).update(current_target_amount=0)
    result = concurrent_change(
        actor,
        "settlement.group.complete-zero",
        {"group_id": group.pk, "reason": "无需开票"},
        lambda: AcceptanceBillingRequest.objects.filter(batch=batches[0]).update(
            current_target_amount=1
        ),
    )
    assert result == 409


def test_concurrent_payment_consumes_preview_balance(finance, debts):
    params = income_params(debts[0])
    params["income"] = "4000"
    params["allocations"][0]["amount"] = "4000"
    result = concurrent_change(
        finance,
        "settlement.income.create",
        params,
        lambda: services.cash_create_entry(
            finance,
            payload(
                debts[0],
                income="4000",
                allocations=[{"receivable_id": debts[0].pk, "amount": "4000"}],
            ),
        ),
    )
    assert result == 409


def test_concurrent_receipt_prevents_reverse(finance, debts):
    invoice = debts[0].invoice_allocation.invoice
    params = {
        "invoice_id": invoice.pk,
        "version": 1,
        "reason": "核对",
        "evidence_url": "https://example.com/evidence",
    }
    result = concurrent_change(
        finance,
        "settlement.invoice.reverse",
        params,
        lambda: services.cash_create_entry(finance, payload(debts[0])),
    )
    assert result == 409


def test_concurrent_allocation_consumes_entry_unallocated_amount(finance, debts):
    created = services.cash_create_entry(finance, payload(debts[0]))
    params = {
        "cash_entry_id": created["id"],
        "version": 1,
        "allocations": [{"receivable_id": debts[1].pk, "amount": "3000"}],
    }
    result = concurrent_change(
        finance,
        "settlement.income.allocate",
        params,
        lambda: services.cash_append_allocations(
            finance,
            created["id"],
            {
                "version": 1,
                "idempotency_key": "other-allocation",
                "allocations": [{"receivable_id": debts[1].pk, "amount": "2000"}],
            },
        ),
    )
    assert result == 409
