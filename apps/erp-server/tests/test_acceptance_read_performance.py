"""Acceptance reads batch authorization and ledger facts within each call."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests.test_acceptance_v2 import setup_v2
from tests.test_quotations import create, setup_quote

from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation.models import (
    AcceptanceBatch,
    AcceptanceBillingRequest,
    AcceptanceEvent,
    ProjectQuote,
)
from modules.annotation.models.settlement import (
    InvoiceAllocation,
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceipt,
    SettlementReceivable,
)
from modules.annotation.services import (
    acceptance_detail,
    acceptance_list,
    project_settlement_summary,
)
from modules.annotation.use_cases.acceptances import _result
from modules.iam.models import LoginGrant, User

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def configure(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def clone_batch(batch, sequence):
    clone = AcceptanceBatch.objects.get(pk=batch.pk)
    clone.pk = None
    clone.sequence = sequence
    # Synthetic historical rows are distinct, not retries of the original request.
    clone.creation_key = ""
    clone.creation_hash = ""
    clone.acceptance_no = f"AP{sequence:08d}" if clone.workflow_version == 2 else None
    clone.save()
    AcceptanceEvent.objects.create(
        batch=clone,
        action="CREATE",
        before={},
        after={"sequence": sequence},
        recorded_by_id=clone.recorded_by_id,
    )
    return clone


@pytest.mark.parametrize("granular", [False, True])
@pytest.mark.parametrize("workflow_version", [1, 2])
def test_acceptance_list_queries_do_not_grow_per_batch(
    settings, granular, workflow_version, record_property
):
    if granular:
        ctx = create_settlement_context(settings)
        actor, batch = ctx.actor, ctx.batch
        grant_operation(ctx.person, "annotation.view_acceptance")
        grant_operation(ctx.person, "annotation.view_acceptance_history")
        grant_operation(ctx.person, "annotation.edit_acceptance")
        grant_operation(ctx.person, "annotation.void_acceptance")
    else:
        _, pm, _, row, _ = setup_v2()
        actor = User.objects.get(pk=pm.session["_auth_user_id"])
        batch = AcceptanceBatch.objects.get(pk=row["acceptance_id"])
    batch.workflow_version = workflow_version
    batch.save(update_fields=["workflow_version"])
    with CaptureQueriesContext(connection) as queries:
        original = acceptance_list(actor)
    assert original["count"] == 1
    baseline = len(queries)
    record_property("queries_one", baseline)
    for sequence in range(2, 6):
        clone_batch(batch, sequence)
    with CaptureQueriesContext(connection) as queries:
        result = acceptance_list(actor)
    assert result["count"] == 5
    assert len(result["items"]) == 5
    record_property("queries_five", len(queries))
    assert len(queries) <= baseline + 3
    assert len(queries) <= 60
    item = next(r for r in result["items"] if r["acceptance_id"] == batch.pk)
    assert item == original["items"][0]


def test_acceptance_detail_has_bounded_queries_and_preserves_files_source_history(record_property):
    _, pm, project, row, _ = setup_v2()
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    with CaptureQueriesContext(connection) as queries:
        detail = acceptance_detail(actor, row["acceptance_id"])
    assert len(queries) <= 60
    record_property("queries", len(queries))
    assert detail["evidence_file_name"] == "acceptance.png"
    assert detail["acceptance_file_name"] == ""
    assert detail["source"]["project_id"] == project.pk
    assert detail["source"]["customer_name"] == project.customer.customer_name
    assert detail["source"]["pm_name"] == project.pm.name
    assert detail["revisions"][0]["action"] == "CREATE"
    assert detail == acceptance_list(actor)["items"][0]


def ledger_facts(ctx, batch, suffix):
    invoice = SettlementInvoice.objects.create(
        project=ctx.project,
        actor=ctx.actor,
        amount="70.00",
        invoice_no=f"PERF-{suffix}",
        issued_on=timezone.localdate(),
        evidence_url="https://example.com/invoice",
        idempotency_key=f"invoice-{suffix}",
        request_hash="test",
    )
    line = InvoiceAllocation.objects.create(invoice=invoice, batch=batch, amount="70.00")
    receivable = SettlementReceivable.objects.create(
        project=ctx.project,
        batch=batch,
        invoice_allocation=line,
        amount="70.00",
        due_date=timezone.localdate() - timedelta(days=1),
    )
    receipt = SettlementReceipt.objects.create(
        project=ctx.project,
        actor=ctx.actor,
        amount="20.00",
        reference=f"PERF-{suffix}",
        received_on=timezone.localdate(),
        evidence_url="https://example.com/receipt",
        idempotency_key=f"receipt-{suffix}",
        request_hash="test",
    )
    ReceiptAllocation.objects.create(
        receipt=receipt,
        receivable=receivable,
        actor=ctx.actor,
        amount="20.00",
    )


def test_settlement_summary_queries_do_not_grow_per_batch_or_receivable(settings, record_property):
    ctx = create_settlement_context(settings)
    for code in (
        "view_acceptance",
        "view_acceptance_history",
        "view_settlement_summary",
        "view_settlement_receipt",
        "view_settlement_receivable",
    ):
        grant_operation(ctx.person, "annotation." + code)
    ledger_facts(ctx, ctx.batch, "1")
    with CaptureQueriesContext(connection) as queries:
        result = project_settlement_summary(ctx.actor, ctx.project.pk)
    baseline = len(queries)
    record_property("queries_one", baseline)
    assert result["invoiced_amount"] == Decimal("70.00")
    assert result["received_amount"] == Decimal("20.00")
    for sequence in range(2, 6):
        ledger_facts(ctx, clone_batch(ctx.batch, sequence), str(sequence))
    with CaptureQueriesContext(connection) as queries:
        result = project_settlement_summary(ctx.actor, ctx.project.pk)
    assert len(queries) <= baseline + 3
    assert len(queries) <= 65
    record_property("queries_five", len(queries))
    assert result["invoiced_amount"] == Decimal("350.00")
    assert result["received_amount"] == Decimal("100.00")
    for row in result["batches"]:
        assert row["invoiced_amount"] == Decimal("70.00")
        assert row["received_amount"] == Decimal("20.00")
        assert row["outstanding_amount"] == row["overdue_amount"] == Decimal("50.00")


@pytest.mark.parametrize("revoke", ["history", "deny", "login", "inactive"])
def test_acceptance_reads_recheck_same_actor_and_redact_revoked_history(settings, revoke):
    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "annotation.view_acceptance")
    history = grant_operation(ctx.person, "annotation.view_acceptance_history")
    AcceptanceEvent.objects.create(
        batch=ctx.batch,
        action="REJECT",
        before={"private": "snapshot"},
        after={},
        reason="private reason",
        recorded_by=ctx.actor,
    )
    assert acceptance_detail(ctx.actor, ctx.batch.pk)["revisions"][0]["reason"] == "private reason"
    if revoke == "history":
        history.delete()
        assert acceptance_detail(ctx.actor, ctx.batch.pk)["revisions"] == []
        assert acceptance_list(ctx.actor)["items"][0]["can_view_history"] is False
        return
    if revoke == "deny":
        grant_operation(ctx.person, "annotation.view_acceptance", effect="deny")
    elif revoke == "login":
        LoginGrant.objects.filter(user=ctx.actor).update(is_active=False)
    else:
        User.objects.filter(pk=ctx.actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        acceptance_list(ctx.actor)
    with pytest.raises((PermissionDenied, Http404)):
        acceptance_detail(ctx.actor, ctx.batch.pk)


@pytest.mark.parametrize("workflow_version", [1, 2])
@pytest.mark.parametrize(
    "status", ["DRAFT", "SUBMITTED", "INTERNAL_APPROVED", "PROCESSING", "ACCEPTED"]
)
def test_optimized_reads_preserve_status_action_and_history_projection(
    settings, workflow_version, status
):
    ctx = create_settlement_context(settings)
    for code in (
        "view_acceptance",
        "view_acceptance_history",
        "edit_acceptance",
        "submit_acceptance",
        "approve_acceptance",
        "return_acceptance",
        "confirm_acceptance",
        "return_customer_acceptance",
        "void_acceptance",
        "withdraw_acceptance",
        "retry_acceptance_billing",
    ):
        grant_operation(ctx.person, "annotation." + code)
    ctx.batch.workflow_version = workflow_version
    ctx.batch.status = status
    ctx.batch.submitted_by = ctx.other
    ctx.batch.save(update_fields=["workflow_version", "status", "submitted_by"])
    AcceptanceEvent.objects.create(
        batch=ctx.batch,
        action="CREATE",
        before={},
        after={"amount": "100.00"},
        recorded_by=ctx.other,
    )
    # The existing write-response projection independently exercises the unchanged rules.
    expected = _result(ctx.actor, AcceptanceBatch.objects.get(pk=ctx.batch.pk))
    assert acceptance_detail(ctx.actor, ctx.batch.pk) == expected
    assert acceptance_list(ctx.actor)["items"][0] == expected


def test_v2_finance_read_status_is_independent_and_fresh(settings):
    ctx = create_settlement_context(settings)
    ctx.batch.workflow_version = 2
    ctx.batch.save(update_fields=["workflow_version"])
    grant_operation(ctx.person, "annotation.view_acceptance")
    ledger_facts(ctx, ctx.batch, "v2")
    event = AcceptanceEvent.objects.create(
        batch=ctx.batch,
        action="APPROVE",
        before={},
        after={},
        recorded_by=ctx.actor,
    )
    request = AcceptanceBillingRequest.objects.create(
        batch=ctx.batch,
        project=ctx.project,
        customer=ctx.project.customer,
        pm=ctx.person,
        project_code=ctx.project.project_code,
        project_name=ctx.project.project_name,
        customer_name="测试客户",
        pm_name=ctx.person.name,
        acceptance_no="AP00000001",
        amount="100.00",
        approved_at=timezone.now(),
        source_event=event,
        created_by=ctx.actor,
    )
    row = acceptance_detail(ctx.actor, ctx.batch.pk)
    assert (row["invoice_status"], row["receipt_status"], row["billing_request_status"]) == (
        "HIDDEN",
        "HIDDEN",
        None,
    )
    invoice_read = grant_operation(ctx.person, "annotation.view_settlement_invoice")
    row = acceptance_detail(ctx.actor, ctx.batch.pk)
    assert (row["invoice_status"], row["receipt_status"], row["billing_request_status"]) == (
        "PARTIAL",
        "HIDDEN",
        "PENDING",
    )
    grant_operation(ctx.person, "annotation.view_settlement_receipt")
    request.status = "COMPLETED"
    request.save(update_fields=["status"])
    row = acceptance_list(ctx.actor)["items"][0]
    assert (row["invoice_status"], row["receipt_status"]) == ("COMPLETED", "PARTIAL")
    invoice_read.delete()
    row = acceptance_list(ctx.actor)["items"][0]
    assert (row["invoice_status"], row["receipt_status"], row["billing_request_status"]) == (
        "HIDDEN",
        "PARTIAL",
        None,
    )


def test_acceptance_source_uses_latest_successful_nonlegacy_quote_and_refreshes():
    _, pm, project, _, payload = setup_quote()
    quote = create(pm, payload)
    ProjectQuote.objects.filter(pk=quote["quote_id"]).update(status="SUCCEEDED")
    latest = ProjectQuote.objects.get(pk=quote["quote_id"])
    latest.pk = None
    latest.round = 2
    latest.unit_price = Decimal("2.500000")
    latest.idempotency_key = None
    latest.submit_idempotency_key = None
    latest.save()
    ProjectQuote.objects.create(
        project=project, round=3, status="SUCCEEDED", is_legacy=True, unit_price="999.00"
    )
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    project.status = "OPERATING"
    project.save(update_fields=["status"])
    batch = AcceptanceBatch.objects.create(
        project=project,
        sequence=1,
        title="最新报价来源",
        amount="100.00",
        workflow_version=2,
        recorded_by=actor,
    )
    for source in (
        acceptance_detail(actor, batch.pk)["source"],
        acceptance_list(actor)["items"][0]["source"],
        project_settlement_summary(actor, project.pk)["acceptance_source"],
    ):
        assert source["pricing_method"] == "计件"
        assert source["unit_price"] == "2.500000"
        assert source["currency"] == "CNY"
    latest.status = "RETURNED"
    latest.save(update_fields=["status"])
    assert acceptance_detail(actor, batch.pk)["source"]["unit_price"] == "1.123456"


@pytest.mark.parametrize(
    "reversed_record,invoiced,received,outstanding",
    [
        (None, "70.11", "20.07", "50.04"),
        ("invoice", "0.00", "0.00", "0.00"),
        ("receipt", "70.11", "0.00", "70.11"),
        ("allocation", "70.11", "0.00", "70.11"),
    ],
)
def test_batch_finance_and_summary_preserve_reversals_and_cents(
    settings, reversed_record, invoiced, received, outstanding
):
    ctx = create_settlement_context(settings)
    ctx.batch.workflow_version = 2
    ctx.batch.save(update_fields=["workflow_version"])
    for code in (
        "view_acceptance",
        "view_settlement_summary",
        "view_settlement_invoice",
        "view_settlement_receipt",
        "view_settlement_receivable",
    ):
        grant_operation(ctx.person, "annotation." + code)
    ledger_facts(ctx, ctx.batch, "cents")
    SettlementInvoice.objects.filter(project=ctx.project).update(amount="70.11")
    InvoiceAllocation.objects.filter(batch=ctx.batch).update(amount="70.11")
    SettlementReceivable.objects.filter(batch=ctx.batch).update(amount="70.11")
    SettlementReceipt.objects.filter(project=ctx.project).update(amount="20.07")
    ReceiptAllocation.objects.filter(receivable__batch=ctx.batch).update(amount="20.07")
    models = {
        "invoice": SettlementInvoice,
        "receipt": SettlementReceipt,
        "allocation": ReceiptAllocation,
    }
    if reversed_record:
        models[reversed_record].objects.update(status="REVERSED")
    expected = _result(ctx.actor, AcceptanceBatch.objects.get(pk=ctx.batch.pk))
    assert acceptance_detail(ctx.actor, ctx.batch.pk) == expected
    assert acceptance_list(ctx.actor)["items"][0] == expected
    summary = project_settlement_summary(ctx.actor, ctx.project.pk)
    assert summary["invoiced_amount"] == Decimal(invoiced)
    assert summary["received_amount"] == Decimal(received)
    batch = summary["batches"][0]
    assert batch["invoiced_amount"] == Decimal(invoiced)
    assert batch["received_amount"] == Decimal(received)
    assert batch["outstanding_amount"] == batch["overdue_amount"] == Decimal(outstanding)
