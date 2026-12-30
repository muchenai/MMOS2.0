"""Finance selectors and post-write projections reuse only fresh read authorization."""

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests import test_finance_list_performance as finance_lists
from tests.test_controlled_files import PNG
from tests.test_finance_1030_cash import default_cash_account

from finance_test_helpers import business_values, grant_finance
from granular_helpers import grant_operation
from modules.annotation import services
from modules.annotation.models import AcceptanceBatch
from modules.annotation.use_cases import acceptance_billing as billing
from modules.annotation.use_cases import acceptance_v2, acceptances, settlement_options
from modules.annotation.use_cases import settlements as ledger
from modules.annotation.use_cases.acceptance_eligibility import acceptance_project_options
from modules.annotation.use_cases.operations import cash_commands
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
    if mode == "GRANULAR":
        grant_finance(ctx.person, "cash")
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
    if read is not acceptance_project_options:
        assert item["field_access"]
        assert all(field["read"] == "full" for field in item["field_access"].values())
    item = business_values(item)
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
    # HEAD and working projections have the same fixed workspace/field-policy cost.
    budgets = {
        ledger.settlement_receivables: {"LEGACY": 28, "GRANULAR": 40},
        settlement_options.settlement_invoice_options: {"LEGACY": 25, "GRANULAR": 37},
        settlement_options.settlement_allocation_options: {"LEGACY": 25, "GRANULAR": 37},
        acceptance_project_options: {"LEGACY": 25, "GRANULAR": 25},
    }
    assert len(queries) <= budgets[read][mode]
    assert read_options(read, ctx, offset=1)["items"] == []
    assert invoice.invoice_no == "INV-1"


# 结算选项只看各自的结算权限；验收项目选项仍以查看项目为前提（FIN-019）。
READ_CODES = {
    ledger.settlement_receivables: "view_settlement_receivable",
    settlement_options.settlement_invoice_options: "create_settlement_invoice",
    settlement_options.settlement_allocation_options: "allocate_settlement_receipt",
    acceptance_project_options: "view_project",
}


@pytest.mark.parametrize("read", READS)
@pytest.mark.parametrize("revoke", ["permission", "deny", "login", "inactive"])
def test_finance_selectors_refresh_authorization(ctx, read, revoke):
    assigned = grants(ctx, "GRANULAR")
    records(ctx, 1)
    if read is settlement_options.settlement_invoice_options:
        invoice_candidate(ctx)
    assert read_options(read, ctx)["count"] == 1
    code = READ_CODES[read]
    if revoke == "permission":
        assigned[code].delete()
    elif revoke == "deny":
        grant_operation(ctx.person, "annotation." + code, "all", effect="deny")
    elif revoke == "login":
        LoginGrant.objects.filter(user=ctx.actor).update(is_active=False)
    else:
        User.objects.filter(pk=ctx.actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        read_options(read, ctx)


class _CaptureAfterBoundary(CaptureQueriesContext):
    """Exit is a no-op until the boundary started capture, so earlier errors surface."""

    entered = False

    def __enter__(self):
        self.entered = True
        return super().__enter__()

    def __exit__(self, exc_type, exc_value, traceback):
        if self.entered:
            self.entered = False
            super().__exit__(exc_type, exc_value, traceback)


def capture_after(monkeypatch, module, name, callback=None):
    """Keep real mutation/audit effects, and measure only its response projection."""
    original = getattr(module, name)
    queries = _CaptureAfterBoundary(connection)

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
    queries = capture_after(monkeypatch, acceptance_v2, "_event")
    try:
        result = acceptances.acceptance_create(
            ctx.actor,
            {
                "project_id": ctx.project.pk,
                "idempotency_key": f"performance-create-v{version}",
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
    assert result == acceptances._result(ctx.actor, batch, created=False)
    assert result["workflow_version"] == 2
    assert result["status"] == "DRAFT"
    assert result["amount"] == "100.03"
    assert result["can_edit"] and result["can_submit"]
    assert result["can_view_history"] is True


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_receipt_write_response_budget_does_not_grow_with_allocations(ctx, mode, monkeypatch):
    grants(ctx, mode)
    for code in (
        ("view_cash_journal", "create_cash_entry", "allocate_cash_entry")
        if mode == "GRANULAR"
        else ("view_cash_journal", "manage_cash_journal")
    ):
        grant_operation(ctx.person, "annotation." + code, "all")
    # Bank fields are manual-only in both modes; a cash entry must name its account.
    if mode == "GRANULAR":
        grant_finance(ctx.person, "bank")
    else:
        from django.contrib.auth.models import Permission

        ctx.actor.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="iam",
                codename__in=[
                    "fin_bank_bank_id_view",
                    "fin_bank_name_view",
                    "fin_cash_bank_account_id_view",
                    "fin_cash_bank_account_id_edit",
                ],
            )
        )
    for number in range(1, 6):
        records(ctx, number)
    lines = [
        {"receivable_id": row["id"], "amount": "1.01"}
        for row in ledger.settlement_receivables(ctx.actor)["items"]
    ]
    queries = capture_after(monkeypatch, cash_commands, "_revision")
    try:
        result = services.cash_create_entry(
            ctx.actor,
            {
                "business_date": timezone.localdate(),
                "payer": "客户",
                "summary": "实际收入",
                "bank_account_id": default_cash_account().pk,
                "income": "10.03",
                "idempotency_key": "new",
                "allocations": lines,
            },
        )
    finally:
        queries.__exit__(None, None, None)
    print(f"{mode} receipt 5-allocation response: {len(queries)} SQL")
    # The response re-checks entry capabilities, source links and field policy, so its
    # fixed cost is high: 1 and 5 allocations both measure 239 LEGACY / 319 GRANULAR SQL.
    # Keep the margin below one per-line regression (>= 3 SQL per extra line).
    assert len(queries) <= {"LEGACY": 245, "GRANULAR": 325}[mode]
    assert result == services.cash_entry(ctx.actor, result["id"])
    assert result["unallocated_amount"] == "4.98"
    assert all(line["receivable_id"] for line in result["allocations"])


def test_acceptance_response_rechecks_permissions_after_mutation(ctx, monkeypatch):
    assigned = grants(ctx, "GRANULAR")
    queries = capture_after(
        monkeypatch, acceptance_v2, "_event", assigned["edit_acceptance"].delete
    )
    try:
        result = acceptances.acceptance_create(
            ctx.actor,
            {
                "project_id": ctx.project.pk,
                "idempotency_key": "performance-recheck-v2",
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
def test_retired_zero_write_preserves_pending_facts_with_bounded_queries(ctx, mode, monkeypatch):
    from ninja.errors import HttpError

    grants(ctx, mode)
    request, _, _, _ = records(ctx, 1, zero=True)
    with CaptureQueriesContext(connection) as queries, pytest.raises(HttpError) as retired:
        billing.complete_zero_request(ctx.actor, request.pk, {"reason": "No invoice"})
    assert retired.value.status_code == 409
    assert len(queries) <= 25
    request.refresh_from_db()
    assert request.status == "PENDING"
    assert billing.billing_request_out(request, ctx.actor)["can_complete_zero"] is False


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_historical_invoice_response_budget_and_default_output(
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
    from tests.legacy_invoice_helpers import seed_invoice

    result = seed_invoice(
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
    row = ledger.SettlementInvoice.objects.get(pk=result["id"])
    with CaptureQueriesContext(connection) as queries:
        result = ledger._invoice_write_result(ctx.actor, row)
    print(f"{mode} invoice response: {len(queries)} SQL")
    # Cold historical reads include project/file loading and field-policy checks.
    assert len(queries) <= {"LEGACY": 27, "GRANULAR": 39}[mode]
    assert result == services.settlement_invoice_detail(ctx.actor, row.pk)
    assert result["amount"] == "10.03"
    assert result["can_reverse"] is True


def test_receipt_response_uses_post_mutation_operation_scope(ctx, monkeypatch):
    assigned = grants(ctx, "GRANULAR")
    _, _, receipt, _ = records(ctx, 1)
    assigned["allocate_settlement_receipt"].delete()
    result = services.settlement_receipt_detail(ctx.actor, receipt.pk)
    assert result["can_allocate"] is False
    assert result["can_reverse"] is False


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_unarranged_zero_billing_creates_no_finance_todo_or_cash(ctx, mode):
    from ninja.errors import HttpError

    from modules.annotation.models import (
        CashJournalEntry,
        ProjectWorkItem,
        SettlementInvoice,
        SettlementReceipt,
    )

    grants(ctx, mode)
    request, _, _, _ = records(ctx, 1, zero=True)
    assert not ProjectWorkItem.objects.filter(kind="ACCEPTANCE_BILLING_FINANCE").exists()
    before = (
        SettlementInvoice.objects.count(),
        SettlementReceipt.objects.count(),
        CashJournalEntry.objects.count(),
    )
    with pytest.raises(HttpError) as retired:
        billing.complete_zero_request(ctx.actor, request.pk, {"reason": "No invoice"})
    assert retired.value.status_code == 409
    request.refresh_from_db()
    assert request.status == "PENDING"
    assert not ProjectWorkItem.objects.filter(kind="ACCEPTANCE_BILLING_FINANCE").exists()
    assert before == (
        SettlementInvoice.objects.count(),
        SettlementReceipt.objects.count(),
        CashJournalEntry.objects.count(),
    )


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_billing_request_id_filter_keeps_visible_scope(ctx, mode):
    grants(ctx, mode)
    first, _, _, _ = records(ctx, 1, zero=True)
    second, _, _, _ = records(ctx, 2, zero=True)
    result = billing.billing_requests(ctx.actor, billing_request_id=first.pk)
    assert [row["id"] for row in result["items"]] == [first.pk]
    assert billing.billing_requests(ctx.actor, billing_request_id=second.pk + 100)["items"] == []
