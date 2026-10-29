"""Finance selectors and post-write projections reuse only fresh read authorization."""

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests import test_finance_list_performance as finance_lists
from tests.test_controlled_files import PNG

from granular_helpers import grant_operation
from modules.annotation.models import AcceptanceBatch
from modules.annotation.use_cases import acceptance_billing as billing
from modules.annotation.use_cases import acceptance_v2, acceptances, settlement_options
from modules.annotation.use_cases import settlements as ledger
from modules.annotation.use_cases.acceptance_eligibility import acceptance_project_options
from modules.iam.models import LoginGrant, User

pytestmark = pytest.mark.django_db
ctx = finance_lists.ctx
authorize = finance_lists.authorize
records = finance_lists.records
READS = (
    ledger.settlement_receivables,
    settlement_options.settlement_invoice_options,
    settlement_options.settlement_allocation_options,
    acceptance_project_options,
)


def grants(ctx, mode):
    result = authorize(ctx, mode)
    for code in (
        (
            "view_settlement_receivable",
            "create_settlement_receipt",
            "create_acceptance",
            "edit_acceptance",
            "submit_acceptance",
            "void_acceptance",
            "view_acceptance_history",
            "view_acceptance",
        )
        if mode == "GRANULAR"
        else ("change_project",)
    ):
        result[code] = grant_operation(ctx.person, "annotation." + code, "all")
    ctx.project.status = "OPERATING"
    ctx.project.save(update_fields=["status"])
    return result


def read_options(read, ctx, **kwargs):
    if read is acceptance_project_options:
        return read(ctx.actor, **kwargs)
    return read(ctx.actor, project_id=ctx.project.pk, **kwargs)


def invoice_candidate(ctx):
    return AcceptanceBatch.objects.create(
        project=ctx.project,
        sequence=2,
        title="Unbilled acceptance",
        delivery_scope="scope",
        amount="10.03",
        workflow_version=2,
        status="ACCEPTED",
        recorded_by=ctx.actor,
    )


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize("read", READS)
def test_finance_selector_fixed_authorization_budget(ctx, mode, read):
    grants(ctx, mode)
    request, invoice, _, allocation = records(ctx, 1)
    candidate = (
        invoice_candidate(ctx) if read is settlement_options.settlement_invoice_options else None
    )
    with CaptureQueriesContext(connection) as queries:
        result = read_options(read, ctx)
    print(f"{mode} {read.__name__}: {len(queries)} SQL")
    assert result["count"] == 1
    item = result["items"][0]
    if read is ledger.settlement_receivables:
        allocation.receivable.refresh_from_db()
        assert item == ledger._receivable_out(allocation.receivable)
        assert item["outstanding_amount"] == "10.00"
    elif read is settlement_options.settlement_invoice_options:
        assert item == {
            "id": candidate.pk,
            "sequence": 2,
            "title": "Unbilled acceptance",
            "available_amount": "10.03",
        }
    elif read is settlement_options.settlement_allocation_options:
        assert item == {
            "id": allocation.receivable_id,
            "label": "INV-1 · 第1期 Batch 1",
            "outstanding_amount": "10.00",
        }
    else:
        assert item == {"id": ctx.project.pk, "label": "GP · 项目"}
    assert len(queries) <= 25
    assert read_options(read, ctx, offset=1)["items"] == []
    assert invoice.invoice_no == "INV-1"


@pytest.mark.parametrize("read", READS)
@pytest.mark.parametrize("revoke", ["permission", "deny", "login", "inactive"])
def test_finance_selectors_refresh_authorization(ctx, read, revoke):
    assigned = grants(ctx, "GRANULAR")
    records(ctx, 1)
    if read is settlement_options.settlement_invoice_options:
        invoice_candidate(ctx)
    assert read_options(read, ctx)["count"] == 1
    if revoke == "permission":
        assigned["view_project"].delete()
    elif revoke == "deny":
        grant_operation(ctx.person, "annotation.view_project", "all", effect="deny")
    elif revoke == "login":
        LoginGrant.objects.filter(user=ctx.actor).update(is_active=False)
    else:
        User.objects.filter(pk=ctx.actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        read_options(read, ctx)


def capture_after(monkeypatch, module, name, callback=None):
    """Keep real mutation/audit effects, and measure only its response projection."""
    original = getattr(module, name)
    queries = CaptureQueriesContext(connection)

    def boundary(*args, **kwargs):
        result = original(*args, **kwargs)
        if callback:
            callback()
        queries.__enter__()
        return result

    monkeypatch.setattr(module, name, boundary)
    return queries


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize("version", [1, 2])
def test_acceptance_create_response_budget_and_full_output(ctx, mode, version, monkeypatch):
    grants(ctx, mode)
    ctx.project.commercial_workflow_version = version
    ctx.project.save(update_fields=["commercial_workflow_version"])
    module = acceptance_v2 if version == 2 else acceptances
    queries = capture_after(monkeypatch, module, "_event")
    try:
        result = acceptances.acceptance_create(
            ctx.actor,
            {
                "project_id": ctx.project.pk,
                **({"idempotency_key": "performance-create-v2"} if version == 2 else {}),
                "title": "Created",
                "delivery_scope": "scope",
                "amount": "100.03",
                "is_final": False,
            },
        )
    finally:
        queries.__exit__(None, None, None)
    print(f"{mode} acceptance v{version} response: {len(queries)} SQL")
    assert len(queries) <= 30
    batch = AcceptanceBatch.objects.get(pk=result["acceptance_id"])
    assert result == acceptances._result(ctx.actor, batch, created=version == 1)
    assert result["status"] == "DRAFT"
    assert result["amount"] == "100.03"
    assert result["can_edit"] and result["can_submit"]
    assert result["can_view_history"] is (version == 2)


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_receipt_write_response_budget_does_not_grow_with_allocations(ctx, mode, monkeypatch):
    grants(ctx, mode)
    for number in range(1, 6):
        records(ctx, number)
    lines = [
        {"receivable_id": row["id"], "amount": "1.01"}
        for row in ledger.settlement_receivables(ctx.actor)["items"]
    ]
    queries = capture_after(monkeypatch, ledger, "_audit")
    try:
        result = ledger.settlement_create_receipt(
            ctx.actor,
            {
                "project_id": ctx.project.pk,
                "reference": "NEW",
                "received_on": timezone.localdate(),
                "amount": "10.03",
                "evidence_url": "https://example.com/new",
                "idempotency_key": "new",
                "allocations": lines,
            },
        )
    finally:
        queries.__exit__(None, None, None)
    print(f"{mode} receipt 5-allocation response: {len(queries)} SQL")
    assert len(queries) <= 25
    row = ledger.SettlementReceipt.objects.get(pk=result["id"])
    assert result == ledger._receipt_out(ctx.actor, row)
    assert result["unallocated_amount"] == "4.98"
    assert all(line["can_reverse"] for line in result["allocations"])


def test_acceptance_response_rechecks_permissions_after_mutation(ctx, monkeypatch):
    assigned = grants(ctx, "GRANULAR")
    queries = capture_after(monkeypatch, acceptances, "_event", assigned["edit_acceptance"].delete)
    try:
        result = acceptances.acceptance_create(
            ctx.actor,
            {
                "project_id": ctx.project.pk,
                "title": "Created",
                "delivery_scope": "scope",
                "amount": "100.03",
                "is_final": False,
            },
        )
    finally:
        queries.__exit__(None, None, None)
    assert result["can_edit"] is False
    assert result["can_submit"] is True


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_zero_billing_response_budget_and_post_mutation_status(ctx, mode, monkeypatch):
    grants(ctx, mode)
    request, _, _, _ = records(ctx, 1, zero=True)
    # Closure aggregation is now the final business mutation, before response projection.
    queries = capture_after(monkeypatch, billing, "sync_project_billing_closure")
    try:
        result = billing.complete_zero_request(ctx.actor, request.pk, {"reason": "No invoice"})
    finally:
        queries.__exit__(None, None, None)
    print(f"{mode} zero billing response: {len(queries)} SQL")
    assert len(queries) <= 25
    request.refresh_from_db()
    assert result == billing.billing_request_out(request, ctx.actor)
    assert result["status"] == "COMPLETED"
    assert result["invoice_status"] == "NO_INVOICE_REQUIRED"
    assert result["can_complete_zero"] is False


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_invoice_write_response_budget_and_default_output(
    ctx, mode, monkeypatch, settings, tmp_path
):
    from modules.integration.services import upload_file

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    grants(ctx, mode)
    ctx.customer.customer_full_name = "测试客户有限公司"
    ctx.customer.taxpayer_id = "TEST-TAX-001"
    ctx.customer.save(update_fields=["customer_full_name", "taxpayer_id"])
    batch = invoice_candidate(ctx)
    file = upload_file(ctx.actor, ctx.project.pk, "INVOICE", SimpleUploadedFile("invoice.png", PNG))
    queries = capture_after(monkeypatch, ledger, "_audit")
    try:
        result = ledger.settlement_create_invoice(
            ctx.actor,
            {
                "project_id": ctx.project.pk,
                "invoice_no": "NEW",
                "issued_on": timezone.localdate(),
                "amount": "10.03",
                "invoice_file_id": file.pk,
                "evidence_url": "https://example.com/new",
                "idempotency_key": "new-invoice",
                "allocations": [
                    {
                        "batch_id": batch.pk,
                        "amount": "10.03",
                        "due_date": timezone.localdate(),
                    }
                ],
            },
        )
    finally:
        queries.__exit__(None, None, None)
    print(f"{mode} invoice response: {len(queries)} SQL")
    assert len(queries) <= 25
    row = ledger.SettlementInvoice.objects.get(pk=result["id"])
    assert result == ledger._invoice_out(ctx.actor, row)
    assert result["amount"] == "10.03"
    assert result["can_reverse"] is True


def test_receipt_response_uses_post_mutation_operation_scope(ctx, monkeypatch):
    assigned = grants(ctx, "GRANULAR")
    queries = capture_after(
        monkeypatch, ledger, "_audit", assigned["allocate_settlement_receipt"].delete
    )
    try:
        result = ledger.settlement_create_receipt(
            ctx.actor,
            {
                "project_id": ctx.project.pk,
                "reference": "Fresh",
                "received_on": timezone.localdate(),
                "amount": "10.03",
                "evidence_url": "https://example.com/new",
                "idempotency_key": "fresh",
                "allocations": [],
            },
        )
    finally:
        queries.__exit__(None, None, None)
    assert result["can_allocate"] is False
    assert result["can_reverse"] is True


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_zero_billing_completes_single_finance_todo_without_cash(ctx, mode):
    from modules.annotation.models import (
        CashJournalEntry,
        ProjectWorkItem,
        SettlementInvoice,
        SettlementReceipt,
    )
    from modules.annotation.use_cases.project_work_items import _target_url

    grants(ctx, mode)
    request, _, _, _ = records(ctx, 1, zero=True)
    work = billing.ensure_single_billing_work(request)
    assert work.status == "OPEN"
    assert _target_url(work) == f"/invoices?billing_request_id={request.pk}"
    invoice_count = SettlementInvoice.objects.count()
    receipt_count = SettlementReceipt.objects.count()
    journal_count = CashJournalEntry.objects.count()

    result = billing.complete_zero_request(ctx.actor, request.pk, {"reason": "No invoice"})

    request.refresh_from_db()
    work = ProjectWorkItem.objects.get(pk=work.pk)
    assert result["status"] == request.status == "COMPLETED"
    assert work.status == "DONE" and work.completed_at is not None
    assert work.evidence["members"][0]["status"] == "COMPLETED"
    assert SettlementInvoice.objects.count() == invoice_count
    assert SettlementReceipt.objects.count() == receipt_count
    assert CashJournalEntry.objects.count() == journal_count


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_billing_request_id_filter_keeps_visible_scope(ctx, mode):
    grants(ctx, mode)
    first, _, _, _ = records(ctx, 1, zero=True)
    second, _, _, _ = records(ctx, 2, zero=True)
    result = billing.billing_requests(ctx.actor, billing_request_id=first.pk)
    assert [row["id"] for row in result["items"]] == [first.pk]
    assert billing.billing_requests(ctx.actor, billing_request_id=second.pk + 100)["items"] == []
