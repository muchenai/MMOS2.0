"""Real PostgreSQL list growth and fresh finance authorization regressions."""

from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests import test_granular_project_operations as granular_projects
from tests.test_controlled_files import PNG

from finance_test_helpers import business_values, grant_finance
from granular_helpers import grant_operation
from modules.annotation.models import AcceptanceBillingRequest, Project
from modules.annotation.models.acceptance import AcceptanceBatch, AcceptanceEvent
from modules.annotation.models.settlement import (
    InvoiceAllocation,
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceipt,
    SettlementReceivable,
)
from modules.annotation.use_cases import acceptance_billing as billing
from modules.annotation.use_cases import settlements as ledger
from modules.iam.models import BusinessPermissionCutover, LoginGrant, User

pytestmark = pytest.mark.django_db
ctx = granular_projects.ctx
READS = ("view_project", "view_settlement_invoice", "view_settlement_receipt")
WRITES = (
    "create_settlement_invoice",
    "reverse_settlement_invoice",
    "allocate_settlement_receipt",
    "reverse_settlement_receipt",
    "reverse_settlement_allocation",
)
LISTS = (billing.billing_requests, ledger.settlement_invoices, ledger.settlement_receipts)


def authorize(ctx, mode, scope="all"):
    BusinessPermissionCutover.objects.filter(pk=1).update(mode=mode)
    if mode == "GRANULAR":
        grant_finance(ctx.person, "invoice", "receipt", "receivable")
    codes = (
        READS + WRITES
        if mode == "GRANULAR"
        else ("view_project", "view_settlement", "manage_settlement", "record_receipt")
    )
    grants = {
        code: grant_operation(
            ctx.person, "annotation." + code, "all" if scope == "all_except_self" else scope
        )
        for code in codes
    }
    if scope == "all_except_self":
        for code in codes:
            grant_operation(ctx.person, "annotation." + code, "self", effect="deny")
    return grants


def records(ctx, number, *, project=None, zero=False):
    project = project or ctx.project
    today = timezone.localdate()
    batch = AcceptanceBatch.objects.create(
        project=project,
        sequence=number,
        title=f"Batch {number}",
        delivery_scope="scope",
        amount="0.00" if zero else "100.03",
        workflow_version=2,
        status="ACCEPTED",
        recorded_by=ctx.actor,
    )
    event = AcceptanceEvent.objects.create(batch=batch, action="APPROVE", recorded_by=ctx.actor)
    request = AcceptanceBillingRequest.objects.create(
        batch=batch,
        project=project,
        customer=ctx.customer,
        pm=project.pm,
        project_code=project.project_code,
        project_name=project.project_name,
        customer_name="Customer snapshot",
        pm_name="PM snapshot",
        acceptance_no=f"A{number}",
        amount="0.00" if zero else "100.03",
        approved_at=timezone.now(),
        source_event=event,
        created_by=ctx.actor,
    )
    if zero:
        return request, None, None, None
    invoice = SettlementInvoice.objects.create(
        project=project,
        actor=ctx.actor,
        invoice_no=f"INV-{number}",
        issued_on=today,
        amount="20.01",
        evidence_url="https://example.com/invoice",
        idempotency_key=f"invoice-{number}",
        request_hash="hash",
    )
    line = InvoiceAllocation.objects.create(invoice=invoice, batch=batch, amount="20.01")
    receivable = SettlementReceivable.objects.create(
        project=project,
        batch=batch,
        invoice_allocation=line,
        amount="20.01",
        due_date=today,
    )
    receipt = SettlementReceipt.objects.create(
        project=project,
        actor=ctx.actor,
        reference=f"BANK-{number}",
        received_on=today,
        amount="20.02",
        evidence_url="https://example.com/receipt",
        idempotency_key=f"receipt-{number}",
        request_hash="hash",
    )
    allocation = ReceiptAllocation.objects.create(
        receipt=receipt,
        receivable=receivable,
        amount="10.01",
        actor=ctx.actor,
    )
    return request, invoice, receipt, allocation


def attach_invoice_file(ctx, invoice, number):
    from modules.integration.services import upload_file

    invoice.invoice_file = upload_file(
        ctx.actor, invoice.project_id, "INVOICE", SimpleUploadedFile(f"invoice-{number}.png", PNG)
    )
    invoice.save(update_fields=["invoice_file"])


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize("read", LISTS, ids=["billing", "invoices", "receipts"])
@pytest.mark.parametrize("paid", [True, False], ids=["posted-payment", "reversed-allocation"])
def test_finance_list_query_budget_is_bounded_with_rows(ctx, mode, read, paid, settings, tmp_path):
    # Per-row permission checks, ledger totals, or allocation reads regress this budget.
    authorize(ctx, mode)
    ctx.project.status = "OPERATING"
    ctx.project.save(update_fields=["status"])
    first_records = records(ctx, 1)
    if read is ledger.settlement_invoices:
        settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
        settings.MEDIA_ROOT = tmp_path
        attach_invoice_file(ctx, first_records[1], 1)
    if not paid:
        ReceiptAllocation.objects.filter(pk=first_records[3].pk).update(status="REVERSED")
    with CaptureQueriesContext(connection) as queries:
        first = read(ctx.actor)
    baseline = len(queries)
    assert first["count"] == 1
    for number in range(2, 6):
        new_records = records(ctx, number)
        if read is ledger.settlement_invoices:
            attach_invoice_file(ctx, new_records[1], number)
        if not paid:
            ReceiptAllocation.objects.filter(pk=new_records[3].pk).update(status="REVERSED")
    with CaptureQueriesContext(connection) as queries:
        result = read(ctx.actor)
    print(f"{mode} {read.__name__}: {baseline} -> {len(queries)} SQL")
    assert result["count"] == 5
    assert len(result["items"]) == 5
    assert len(queries) <= baseline + 2
    assert len(queries) <= 40
    item = result["items"][0]
    if read is billing.billing_requests:
        assert item["amount"] == Decimal("100.03")
        assert item["invoice_status"] == "PARTIAL"
        assert item["receipt_status"] == ("PARTIAL" if paid else "UNPAID")
        assert item["can_complete_zero"] is False
        assert result["summary"] == {"PENDING": 5, "ALL": 5}
    elif read is ledger.settlement_invoices:
        assert item["invoice_file_name"] == "invoice-5.png"
        assert item["invoice_file_id"] is not None
        assert item["amount"] == "20.01"
        assert item["can_reverse"] is (not paid)
        assert item["allocations"][0]["amount"] == "20.01"
    else:
        assert item["amount"] == "20.02"
        assert item["unallocated_amount"] == ("10.01" if paid else "20.02")
        # Legacy receipt correction endpoints were retired before this feature.
        assert (item["can_allocate"], item["can_reverse"]) == (False, False)
        assert item["allocations"][0]["can_reverse"] is False


@pytest.mark.parametrize("read", LISTS, ids=["billing", "invoices", "receipts"])
@pytest.mark.parametrize("scope,expected", [("self", "GP"), ("all_except_self", "OTHER")])
def test_finance_lists_intersect_project_and_operation_scopes(ctx, read, scope, expected):
    authorize(ctx, "GRANULAR", scope)
    other = Project.objects.create(
        project_code="OTHER",
        project_name="Other",
        customer=ctx.customer,
        requirement=ctx.requirement,
        pm=ctx.other_person,
        is_legacy=False,
        status="OPERATING",
    )
    own = records(ctx, 1)
    theirs = records(ctx, 2, project=other)
    result = read(ctx.actor)
    assert result["count"] == 1
    assert result["items"][0]["project_id"] == (ctx.project.pk if expected == "GP" else other.pk)
    assert result["items"][0]["id"] in [row.pk for row in (own if expected == "GP" else theirs)[:3]]
    if read is billing.billing_requests:
        visible, hidden = (own[0], theirs[0]) if expected == "GP" else (theirs[0], own[0])
        selected = read(ctx.actor, billing_request_id=visible.pk)["items"]
        assert [item["id"] for item in selected] == [visible.pk]
        assert read(ctx.actor, billing_request_id=hidden.pk)["items"] == []


# 开票申请仍以查看项目为前提；发票、回款台账只看各自的查看权限（FIN-019）。
LIST_READ_CODES = {
    billing.billing_requests: "view_project",
    ledger.settlement_invoices: "view_settlement_invoice",
    ledger.settlement_receipts: "view_settlement_receipt",
}


@pytest.mark.parametrize("read", LISTS, ids=["billing", "invoices", "receipts"])
@pytest.mark.parametrize("revoke", ["permission", "deny", "login", "inactive"])
def test_finance_list_authorization_is_fresh_for_same_actor(ctx, read, revoke):
    grants = authorize(ctx, "GRANULAR")
    records(ctx, 1)
    assert read(ctx.actor)["count"] == 1
    code = LIST_READ_CODES[read]
    if revoke == "permission":
        grants[code].delete()
    elif revoke == "deny":
        grant_operation(ctx.person, "annotation." + code, "all", effect="deny")
    elif revoke == "login":
        LoginGrant.objects.filter(user=ctx.actor).update(is_active=False)
    else:
        User.objects.filter(pk=ctx.actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        read(ctx.actor)


def test_billing_hides_receipts_and_retired_zero_completion(ctx):
    grant_finance(ctx.person, "invoice")
    grant_operation(ctx.person, "annotation.view_project", "all")
    grant_operation(ctx.person, "annotation.view_settlement_invoice", "all")
    create = grant_operation(ctx.person, "annotation.create_settlement_invoice", "all")
    row, _, _, _ = records(ctx, 1, zero=True)
    item = billing.billing_requests(ctx.actor)["items"][0]
    assert item["receipt_status"] == "HIDDEN"
    assert item["can_complete_zero"] is False
    create.delete()
    assert billing.billing_requests(ctx.actor)["items"][0]["can_complete_zero"] is False
    AcceptanceBillingRequest.objects.filter(pk=row.pk).update(status="COMPLETED")
    assert (
        billing.billing_requests(ctx.actor)["items"][0]["invoice_status"] == "NO_INVOICE_REQUIRED"
    )


def test_finance_list_reversal_facts_match_default_outputs(ctx):
    authorize(ctx, "GRANULAR")
    ctx.project.status = "OPERATING"
    ctx.project.save(update_fields=["status"])
    request, invoice, receipt, allocation = records(ctx, 1)
    # Reversing an allocation restores advance cash and invoice reversibility.
    ReceiptAllocation.objects.filter(pk=allocation.pk).update(status="REVERSED")
    for read, default, row in (
        (ledger.settlement_invoices, ledger._invoice_out, invoice),
        (ledger.settlement_receipts, ledger._receipt_out, receipt),
    ):
        row.refresh_from_db()
        projected = read(ctx.actor)["items"][0]
        assert projected["field_access"]
        assert business_values(projected) == business_values(default(ctx.actor, row))
    assert ledger.settlement_invoices(ctx.actor)["items"][0]["can_reverse"] is True
    item = ledger.settlement_receipts(ctx.actor)["items"][0]
    assert item["unallocated_amount"] == "20.02"
    assert item["can_reverse"] is False
    assert item["allocations"][0]["can_reverse"] is False
    SettlementReceipt.objects.filter(pk=receipt.pk).update(status="REVERSED")
    item = ledger.settlement_receipts(ctx.actor)["items"][0]
    assert item["unallocated_amount"] == "0.00"
    assert (item["can_allocate"], item["can_reverse"]) == (False, False)
    SettlementInvoice.objects.filter(pk=invoice.pk).update(status="REVERSED")
    item = billing.billing_requests(ctx.actor)["items"][0]
    assert (item["invoice_status"], item["receipt_status"]) == ("PENDING", "NOT_APPLICABLE")
    assert business_values(item) == business_values(
        billing.billing_request_out(
            AcceptanceBillingRequest.objects.select_related("batch", "project").get(pk=request.pk),
            ctx.actor,
        )
    )


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_receipt_list_budget_does_not_grow_with_allocations(ctx, mode):
    authorize(ctx, mode)
    ctx.project.status = "OPERATING"
    ctx.project.save(update_fields=["status"])
    _, _, receipt, _ = records(ctx, 1)
    with CaptureQueriesContext(connection) as queries:
        first = ledger.settlement_receipts(ctx.actor, search="BANK-1")
    assert first["items"][0]["unallocated_amount"] == "10.01"
    baseline = len(queries)
    ids = []
    for number in range(2, 6):
        _, _, _, allocation = records(ctx, number)
        ids.append(
            ReceiptAllocation.objects.create(
                receipt=receipt,
                receivable_id=allocation.receivable_id,
                amount="1.01",
                actor=ctx.actor,
            ).pk
        )
    with CaptureQueriesContext(connection) as queries:
        result = ledger.settlement_receipts(ctx.actor, search="BANK-1")
    print(f"{mode} receipt allocations: {baseline} -> {len(queries)} SQL")
    assert len(queries) <= baseline + 2
    assert result["count"] == 1
    item = result["items"][0]
    assert item["unallocated_amount"] == "5.97"
    assert len(item["allocations"]) == 5
    assert [line["id"] for line in item["allocations"]][1:] == ids
    assert all(not line["can_reverse"] for line in item["allocations"])
    receipt.refresh_from_db()
    assert item["field_access"]
    assert business_values(item) == business_values(ledger._receipt_out(ctx.actor, receipt))


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize("read", LISTS, ids=["billing", "invoices", "receipts"])
def test_empty_finance_list_has_bounded_authorization_cost(ctx, mode, read):
    authorize(ctx, mode)
    with CaptureQueriesContext(connection) as queries:
        result = read(ctx.actor)
    print(f"{mode} empty {read.__name__}: {len(queries)} SQL")
    assert result["count"] == 0
    assert result["items"] == []
    assert len(queries) <= 40
    if read is billing.billing_requests:
        assert result["summary"] == {"ALL": 0}


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_invoice_allocation_growth_preserves_default_order_and_output(ctx, mode):
    authorize(ctx, mode)
    _, invoice, _, _ = records(ctx, 1)
    with CaptureQueriesContext(connection) as queries:
        ledger.settlement_invoices(ctx.actor, search="INV-1")
    baseline = len(queries)
    for number in range(2, 6):
        request, _, _, _ = records(ctx, number)
        line = InvoiceAllocation.objects.create(
            invoice=invoice, batch=request.batch, amount="20.01"
        )
        SettlementReceivable.objects.create(
            project=ctx.project,
            batch=request.batch,
            invoice_allocation=line,
            amount="20.01",
            due_date=timezone.localdate(),
        )
    SettlementInvoice.objects.filter(pk=invoice.pk).update(amount="100.05")
    with CaptureQueriesContext(connection) as queries:
        result = ledger.settlement_invoices(ctx.actor, search="INV-1")
    print(f"{mode} invoice allocations: {baseline} -> {len(queries)} SQL")
    assert len(queries) <= baseline + 2
    assert result["count"] == 1
    item = result["items"][0]
    assert item["amount"] == "100.05"
    assert len(item["allocations"]) == 5
    assert [line["amount"] for line in item["allocations"]] == ["20.01"] * 5
    invoice.refresh_from_db()
    assert item["field_access"]
    assert business_values(item) == business_values(ledger._invoice_out(ctx.actor, invoice))


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize("read", LISTS[:2], ids=["billing", "invoices"])
@pytest.mark.parametrize("company_kind", ["direct", "historical", "missing"])
def test_company_attribution_and_distinct_projects_have_bounded_queries(
    ctx, mode, read, company_kind
):
    from modules.annotation.models import (
        CompanyHistoricalAttribution,
        CompanyHistoricalReview,
        CustomerCompany,
    )
    from modules.annotation.use_cases.customer_companies import basic_company_snapshot

    authorize(ctx, mode)
    company = CustomerCompany.objects.create(
        customer=ctx.customer,
        company_code="PERF",
        short_name="Company",
        full_name="Company Ltd",
        taxpayer_id="PERF-TAX",
        payment_terms_days=30,
    )
    snapshot = basic_company_snapshot(company)
    for number in range(1, 6):
        project = Project.objects.create(
            project_code=f"PERF-{number}",
            project_name=f"Project {number}",
            customer=ctx.customer,
            requirement=ctx.requirement,
            pm=ctx.person,
            is_legacy=False,
            status="OPERATING",
        )
        request, invoice, _, _ = records(ctx, number, project=project)
        record = request if read is billing.billing_requests else invoice
        if company_kind == "direct":
            type(record).objects.filter(pk=record.pk).update(
                company=company, company_snapshot=snapshot
            )
        elif company_kind == "historical":
            review = CompanyHistoricalReview.objects.create(
                batch_key="PERF",
                item_key=str(number),
                manifest_digest="0" * 64,
                source_model=record._meta.model_name,
                source_id=record.pk,
                reviewer=ctx.actor,
                executor=ctx.actor,
                reviewed_at=timezone.now(),
                status="APPLIED",
            )
            CompanyHistoricalAttribution.objects.create(
                source_model=record._meta.model_name,
                source_id=record.pk,
                company=company,
                company_snapshot=snapshot,
                review=review,
            )
        if number == 1:
            with CaptureQueriesContext(connection) as first:
                read(ctx.actor)
            baseline = len(first)
    with CaptureQueriesContext(connection) as queries:
        result = read(ctx.actor)
    assert result["count"] == 5
    assert len(queries) <= baseline + 2
    assert len(queries) <= 40
    for item in result["items"]:
        if read is billing.billing_requests:
            assert item["payment_terms_days"] == (None if company_kind == "missing" else 30)
        else:
            assert item["company_id"] == (None if company_kind == "missing" else company.pk)
