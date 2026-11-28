"""Independent financial actions against real current-owner settlement facts."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError
from tests.test_finance_1030_cash import default_cash_account

from finance_test_helpers import grant_finance
from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models.settlement import (
    InvoiceAllocation,
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceipt,
    SettlementReceivable,
)
from modules.audit.models import BusinessOperation

pytestmark = pytest.mark.django_db


def grant(ctx, *codes, scope="all", **kwargs):
    return [grant_operation(ctx.person, "annotation." + code, scope, **kwargs) for code in codes]


def receipt_data(ctx, **changes):
    return (
        dict(
            project_id=ctx.project.pk,
            received_on=str(timezone.localdate()),
            reference="bank",
            amount="10.00",
            evidence_url="https://example.com/proof",
            idempotency_key="bank",
            allocations=[],
        )
        | changes
    )


def grant_cash(ctx):
    return grant(
        ctx,
        "view_settlement_receipt",
        "view_cash_journal",
        "create_cash_entry",
        "allocate_cash_entry",
        "view_settlement_invoice",
        "view_settlement_receivable",
        "create_settlement_receipt",
        "allocate_settlement_receipt",
    )


def cash_data(due, **changes):
    return (
        dict(
            business_date=timezone.localdate(),
            payer="客户",
            summary="实际收款",
            bank_account_id=default_cash_account().pk,
            income="10.00",
            idempotency_key="cash",
            allocations=[dict(receivable_id=due.pk, amount="10.00")],
        )
        | changes
    )


def invoice_data(ctx, **changes):
    return (
        dict(
            project_id=ctx.project.pk,
            issued_on=str(timezone.localdate()),
            invoice_no="INV",
            amount="10.00",
            invoice_file_id=getattr(ctx, "invoice_file_id", 1),
            evidence_url="https://example.com/proof",
            idempotency_key="invoice",
            allocations=[
                dict(batch_id=ctx.batch.pk, amount="10.00", due_date=str(timezone.localdate()))
            ],
        )
        | changes
    )


def facts(ctx):
    invoice = SettlementInvoice.objects.create(
        project=ctx.project,
        actor=ctx.actor,
        invoice_no="seed-invoice-" + ctx.project.project_code,
        amount="80.00",
        issued_on=timezone.localdate(),
        evidence_url="https://example.com/invoice",
        idempotency_key="seed-invoice-" + ctx.project.project_code,
        request_hash="seed",
    )
    line = InvoiceAllocation.objects.create(invoice=invoice, batch=ctx.batch, amount="80.00")
    due = SettlementReceivable.objects.create(
        project=ctx.project,
        batch=ctx.batch,
        invoice_allocation=line,
        amount="80.00",
        due_date=timezone.localdate(),
    )
    receipt = SettlementReceipt.objects.create(
        project=ctx.project,
        actor=ctx.actor,
        reference="seed-bank",
        amount="20.00",
        received_on=timezone.localdate(),
        evidence_url="https://example.com/receipt",
        idempotency_key="seed-bank",
        request_hash="seed",
    )
    allocation = ReceiptAllocation.objects.create(
        receipt=receipt, receivable=due, amount="10.00", actor=ctx.actor
    )
    return invoice, due, receipt, allocation


def counts():
    return (
        SettlementReceipt.objects.count(),
        ReceiptAllocation.objects.count(),
        BusinessOperation.objects.count(),
    )


def reverse_data():
    return dict(version=1, reason="correction", evidence_url="https://example.com/reversal")


def test_create_only_receipt_cannot_smuggle_allocation(settings):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable")
    grant(ctx, "view_settlement_receipt", "create_settlement_receipt")
    before = counts()
    data = receipt_data(ctx, allocations=[dict(receivable_id=999999, amount="10.00")])
    with pytest.raises(PermissionDenied):
        services.settlement_create_receipt(ctx.actor, data)
    assert counts() == before
    with pytest.raises(PermissionDenied):
        services.settlement_create_receipt(ctx.actor, data | {"allocations": []})


READS = (
    ("view_settlement_summary", "project_settlement_summary"),
    ("view_settlement_invoice", "settlement_invoices"),
    ("view_settlement_receipt", "settlement_receipts"),
    ("view_settlement_receivable", "settlement_receivables"),
)


@pytest.mark.parametrize("allowed,method", READS)
def test_four_reads_are_independent(settings, allowed, method):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable")
    facts(ctx)
    grant(ctx, allowed)
    for code, name in READS:

        def call(name=name):
            return (
                getattr(services, name)(ctx.actor, ctx.project.pk)
                if name == "project_settlement_summary"
                else getattr(services, name)(ctx.actor, project_id=ctx.project.pk)
            )

        if code == allowed:
            result = call()
            if name == "project_settlement_summary":
                assert result["invoiced_amount"] == Decimal("80.00")
                assert result["batches"] == []
                assert result["acceptance_summary"] == "不可见"
            else:
                assert result["count"] == 1
        else:
            with pytest.raises(PermissionDenied):
                call()


def test_summary_batch_history_requires_separate_read(settings):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable")
    grant(ctx, "view_settlement_summary", "view_acceptance")
    from modules.annotation.models.acceptance import AcceptanceEvent

    AcceptanceEvent.objects.create(
        batch=ctx.batch, action="CREATED", recorded_by=ctx.actor, after={"title": "secret"}
    )
    result = services.project_settlement_summary(ctx.actor, ctx.project.pk)
    assert len(result["batches"]) == 1
    assert result["batches"][0]["revisions"] == []


def test_all_read_self_write_and_current_pm_recheck(settings):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable", "bank")
    grant(
        ctx,
        "view_cash_journal",
        "create_cash_entry",
        "allocate_cash_entry",
        "view_settlement_invoice",
        "view_settlement_receivable",
        "view_settlement_receipt",
    )
    grant(ctx, "create_settlement_receipt", "allocate_settlement_receipt", scope="self")
    _, due, _, _ = facts(ctx)
    entry = services.cash_create_entry(ctx.actor, cash_data(due))
    ctx.project.pm = ctx.other_person
    ctx.project.save(update_fields=["pm"])
    assert services.settlement_receipts(ctx.actor)["count"] == 2
    with pytest.raises((PermissionDenied, Http404)):
        services.cash_create_entry(ctx.actor, cash_data(due))
    assert services.cash_entry(ctx.actor, entry["id"])["version"] == 1


def test_invoice_receipt_button_requires_same_receivable_read_as_command(settings):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable")
    invoice, due, _, _ = facts(ctx)
    grant(
        ctx,
        "view_cash_journal",
        "create_cash_entry",
        "allocate_cash_entry",
        "view_settlement_invoice",
        "view_settlement_receipt",
        "create_settlement_receipt",
        "allocate_settlement_receipt",
    )
    assert services.settlement_invoice_detail(ctx.actor, invoice.pk)["can_record_receipt"] is False
    with pytest.raises(PermissionDenied):
        services.cash_create_entry(ctx.actor, cash_data(due))
    grant(ctx, "view_settlement_receivable")
    assert services.settlement_invoice_detail(ctx.actor, invoice.pk)["can_record_receipt"] is True


def test_all_except_self_filters_before_search_count_and_page(settings):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable")
    own = facts(ctx)[0]
    grant(ctx, "view_settlement_invoice")
    grant(ctx, "view_settlement_invoice", scope="self", effect="deny")
    assert services.settlement_invoices(ctx.actor, search=own.invoice_no)["count"] == 0
    ctx.project.pm = ctx.other_person
    ctx.project.save(update_fields=["pm"])
    assert services.settlement_invoices(ctx.actor, limit=1)["count"] == 1


@pytest.mark.parametrize("change", ["expired", "person", "user", "revoked"])
def test_current_authorization_blocks_read_and_idempotent_replay(settings, change):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable", "bank")
    grants = grant_cash(ctx)
    _, due, _, _ = facts(ctx)
    services.cash_create_entry(ctx.actor, cash_data(due))
    before = counts()
    if change == "expired":
        grants[0].valid_until = timezone.now() - timedelta(seconds=1)
        grants[0].save(update_fields=["valid_until"])
    elif change == "revoked":
        grants[0].delete()
    elif change == "user":
        ctx.actor.is_active = False
        ctx.actor.save(update_fields=["is_active"])
    else:
        ctx.person.status = "INACTIVE"
        ctx.person.save(update_fields=["status"])
    with pytest.raises(PermissionDenied):
        services.settlement_receipts(ctx.actor)
    with pytest.raises(PermissionDenied):
        services.cash_create_entry(ctx.actor, cash_data(due))
    assert counts() == before


@pytest.mark.parametrize("target", ["invoice", "receipt", "allocation"])
def test_each_reversal_requires_its_exact_action(settings, target):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable")
    invoice, _, receipt, allocation = facts(ctx)
    allocation.status = "REVERSED"
    allocation.save(update_fields=["status"])
    grant(ctx, "view_settlement_invoice", "view_settlement_receipt")
    codes = dict(
        invoice="reverse_settlement_invoice",
        receipt="reverse_settlement_receipt",
        allocation="reverse_settlement_allocation",
    )
    grant(ctx, *(code for key, code in codes.items() if key != target))
    row = dict(invoice=invoice, receipt=receipt, allocation=allocation)[target]
    before = counts()
    with pytest.raises(PermissionDenied):
        getattr(services, "settlement_reverse_" + target)(ctx.actor, row.pk, reverse_data())
    assert counts() == before
    row.refresh_from_db()
    assert row.version == 1


def test_precise_flags_and_reversal_business_blockers(settings):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable")
    invoice, _, receipt, allocation = facts(ctx)
    grant(
        ctx,
        "view_settlement_invoice",
        "view_settlement_receipt",
        "allocate_settlement_receipt",
        "reverse_settlement_allocation",
        "reverse_settlement_invoice",
        "reverse_settlement_receipt",
        "view_cash_journal",
        "create_cash_entry",
        "allocate_cash_entry",
    )
    assert services.settlement_invoices(ctx.actor)["items"][0]["can_reverse"] is False
    output = services.settlement_receipts(ctx.actor)["items"][0]
    assert output["can_allocate"] is False
    assert output["can_reverse"] is False
    assert output["allocations"][0]["can_reverse"] is False
    for name, row in (("invoice", invoice), ("receipt", receipt)):
        with pytest.raises(HttpError) as error:
            getattr(services, "settlement_reverse_" + name)(ctx.actor, row.pk, reverse_data())
        assert error.value.status_code == 409
    with pytest.raises(HttpError):
        services.settlement_reverse_allocation(ctx.actor, allocation.pk, reverse_data())
    allocation.refresh_from_db()
    assert allocation.status == "POSTED"


def test_nested_allocation_rolls_back_all_facts_and_audit(settings):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable")
    _, due, _, _ = facts(ctx)
    grant_cash(ctx)
    before = counts()
    with pytest.raises(Http404):
        services.cash_create_entry(
            ctx.actor,
            cash_data(
                due,
                allocations=[
                    dict(receivable_id=due.pk, amount="5.00"),
                    dict(receivable_id=999999, amount="5.00"),
                ],
            ),
        )
    assert counts() == before


def test_nested_replay_rechecks_allocate_grant_before_return(settings):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable", "bank")
    _, due, _, _ = facts(ctx)
    grant(
        ctx,
        "view_cash_journal",
        "create_cash_entry",
        "allocate_cash_entry",
        "view_settlement_invoice",
        "view_settlement_receivable",
        "view_settlement_receipt",
        "create_settlement_receipt",
    )
    allocation_grant = grant(ctx, "allocate_settlement_receipt")[0]
    data = cash_data(due)
    first = services.cash_create_entry(ctx.actor, data)
    before = counts()
    assert services.cash_create_entry(ctx.actor, data)["id"] == first["id"]
    assert counts() == before
    allocation_grant.delete()
    with pytest.raises(PermissionDenied):
        services.cash_create_entry(ctx.actor, data)
    assert counts() == before


@pytest.mark.parametrize("kind", ["invoice", "receipt", "allocation"])
@pytest.mark.parametrize("target", ["real", "absent"])
def test_invisible_write_target_does_not_disclose_existence(settings, kind, target):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable")
    invoice, _, receipt, allocation = facts(ctx)
    grant(ctx, "reverse_settlement_" + kind)
    row = dict(invoice=invoice, receipt=receipt, allocation=allocation)[kind]
    before = counts()
    with pytest.raises(Http404 if kind == "invoice" else PermissionDenied):
        getattr(services, "settlement_reverse_" + kind)(
            ctx.actor, row.pk if target == "real" else 999999, reverse_data()
        )
    assert counts() == before


def test_retired_invoice_entry_and_historical_invoice_read_without_other_capabilities(
    settings, tmp_path
):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from tests.test_controlled_files import PNG

    from modules.integration import services as file_services

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable")
    grant(ctx, "view_settlement_invoice", "create_settlement_invoice")
    file = file_services.upload_file(
        ctx.actor,
        ctx.project.pk,
        "INVOICE",
        SimpleUploadedFile("invoice.png", PNG, content_type="image/png"),
    )
    ctx.invoice_file_id = file.pk
    ctx.batch.amount = Decimal("10.00")
    ctx.batch.save(update_fields=["amount"])
    with pytest.raises(HttpError) as error:
        services.settlement_create_invoice(ctx.actor, invoice_data(ctx))
    assert error.value.status_code == 409
    assert not SettlementInvoice.objects.exists()
    ctx.batch.status = "ACCEPTED"
    ctx.batch.save(update_fields=["status"])
    from tests.legacy_invoice_helpers import seed_invoice

    with pytest.raises(HttpError) as retired:
        services.settlement_create_invoice(ctx.actor, invoice_data(ctx))
    assert retired.value.status_code == 409
    invoice = seed_invoice(ctx.actor, invoice_data(ctx))
    assert invoice["can_reverse"] is False
    assert invoice["allocations"][0]["batch_id"] == ctx.batch.pk
    assert SettlementInvoice.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_allocations_serialize_receivable_balance(settings):
    from concurrent.futures import ThreadPoolExecutor

    from django.db import close_old_connections, connections

    from modules.iam.models import User

    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable", "bank")
    _, due, _, _ = facts(ctx)
    grant_cash(ctx)
    entries = [
        services.cash_create_entry(
            ctx.actor,
            cash_data(
                due,
                income="70.00",
                idempotency_key=f"cash-{index}",
                allocations=[dict(receivable_id=due.pk, amount="1.00")],
            ),
        )
        for index in range(2)
    ]

    def allocate(entry_id):
        close_old_connections()
        try:
            actor = User.objects.get(pk=ctx.actor.pk)
            services.cash_append_allocations(
                actor,
                entry_id,
                dict(
                    version=1,
                    idempotency_key=f"append-{entry_id}",
                    allocations=[dict(receivable_id=due.pk, amount="60.00")],
                ),
            )
            return 200
        except HttpError as error:
            return error.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(allocate, [entry["id"] for entry in entries])) == [200, 409]
    assert sum(
        ReceiptAllocation.objects.filter(status="POSTED").values_list("amount", flat=True)
    ) == Decimal("72.00")


@pytest.mark.parametrize(
    "action,flag",
    [
        ("allocate_settlement_receipt", "can_allocate"),
        ("reverse_settlement_receipt", "can_reverse"),
        ("reverse_settlement_allocation", "allocation_can_reverse"),
    ],
)
def test_receipt_flags_are_independent(settings, action, flag):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable")
    _, _, _, allocation = facts(ctx)
    if action == "reverse_settlement_receipt":
        allocation.status = "REVERSED"
        allocation.save(update_fields=["status"])
    grant(ctx, "view_settlement_receipt", action)
    row = services.settlement_receipts(ctx.actor)["items"][0]
    assert row["can_allocate"] is False
    assert row["can_reverse"] is False
    assert row["allocations"][0]["can_reverse"] is False


@pytest.mark.parametrize(
    "action,method",
    [
        ("create_settlement_invoice", "settlement_create_invoice"),
        ("create_settlement_receipt", "settlement_create_receipt"),
    ],
)
def test_write_denial_overrides_old_finance_sources_and_preserves_facts(settings, action, method):
    from django.contrib.auth.models import Permission

    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable")
    grant(ctx, "view_settlement_invoice", "view_settlement_receipt", action)
    grant(ctx, action, scope="self", effect="deny")
    for code in ("view_settlement", "manage_settlement", "record_receipt"):
        ctx.actor.user_permissions.add(
            Permission.objects.get(codename=code, content_type__app_label="annotation")
        )
    before = (SettlementInvoice.objects.count(), *counts())
    with pytest.raises(
        HttpError if action == "create_settlement_invoice" else PermissionDenied
    ) as denied:
        getattr(services, method)(
            ctx.actor, invoice_data(ctx) if action.endswith("invoice") else receipt_data(ctx)
        )
    if action == "create_settlement_invoice":
        assert denied.value.status_code == 409
    assert before == (SettlementInvoice.objects.count(), *counts())
