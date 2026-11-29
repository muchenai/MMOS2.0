"""Invoice ledger totals: 待开票 matters plus this month's issued and reversed invoices."""

from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests.test_acceptance_v2 import post
from tests.test_billing_applications import BASE, accepted_pair, application_payload
from tests.test_settlement_ledger_summary import TODAY, field_grants, grant, login, other_project

from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models import AcceptanceBatch, AcceptanceBillingRequest
from modules.annotation.models.acceptance import AcceptanceEvent
from modules.annotation.models.settlement import InvoiceAllocation, SettlementInvoice

pytestmark = pytest.mark.django_db

LIST = "view_settlement_invoice"


def month_start():
    return TODAY().replace(day=1)


def last_month():
    return month_start() - timedelta(days=1)


def invoice(ctx, amount, *, key, issued_on=None, reversed_on=None, project=None, batches=None):
    """An invoice allocated in equal parts to ``batches``; ``reversed_on`` reverses it."""
    project = project or ctx.project
    batches = batches or [ctx.batch if project == ctx.project else None]
    row = SettlementInvoice.objects.create(
        project=project,
        actor=ctx.actor,
        invoice_no="INV-" + key,
        amount=amount,
        issued_on=issued_on or TODAY(),
        evidence_url="https://example.com/invoice",
        idempotency_key="invoice-" + key,
        request_hash="seed",
        status="REVERSED" if reversed_on else "ISSUED",
        reversed_at=timezone.make_aware(datetime.combine(reversed_on, time(12)))
        if reversed_on
        else None,
    )
    share = Decimal(amount) / len(batches)
    for batch in batches:
        if batch is not None:
            InvoiceAllocation.objects.create(invoice=row, batch=batch, amount=share)
    return row


def request(ctx, amount, *, batch=None, current_target_amount=None):
    """A historical billing request PMO need not arrange, listed as a 待开票 matter."""
    batch = batch or ctx.batch
    event = AcceptanceEvent.objects.create(
        batch=batch, action="APPROVE", before={}, after={}, recorded_by=ctx.actor
    )
    return AcceptanceBillingRequest.objects.create(
        batch=batch,
        project=batch.project,
        customer=batch.project.customer,
        pm=batch.project.pm,
        project_code=batch.project.project_code,
        project_name=batch.project.project_name,
        customer_name="测试客户",
        amount=amount,
        current_target_amount=current_target_amount,
        approved_at=timezone.now(),
        created_by=ctx.actor,
        source_event=event,
    )


def batch(ctx, sequence, project=None):
    """A fresh batch, so a request on it is not already partly invoiced."""
    return AcceptanceBatch.objects.create(
        project=project or ctx.project,
        sequence=sequence,
        title=f"第{sequence}期",
        delivery_scope="测试交付范围",
        amount=Decimal("100.00"),
        recorded_by=ctx.actor,
    )


def pending_listed(actor):
    listing = services.invoice_matters(actor, status="PENDING", limit=100)
    assert listing["count"] == len(listing["items"])
    return sum((Decimal(str(row["total_amount"])) for row in listing["items"]), Decimal("0.00"))


def test_month_totals_count_live_invoices_issued_and_invoices_reversed_this_month(settings):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "invoice")
    grant(ctx, LIST)
    invoice(ctx, "10.00", key="today")
    invoice(ctx, "5.25", key="first", issued_on=month_start())
    invoice(ctx, "20.00", key="last-month", issued_on=last_month())
    # Reversed this month: leaves 本月已开票 whenever it was issued.
    invoice(ctx, "7.00", key="old-reversed", issued_on=last_month(), reversed_on=TODAY())
    invoice(ctx, "3.00", key="new-reversed", reversed_on=TODAY())
    invoice(ctx, "4.00", key="reversed-before", issued_on=last_month(), reversed_on=last_month())

    assert services.settlement_invoice_summary(ctx.actor) == {
        "pending_amount": "0.00",
        "month_issued_amount": "15.25",
        "month_reversed_amount": "10.00",
        "partial": False,
        "as_of": TODAY(),
    }


def test_pending_amount_uses_the_current_target_of_each_pending_request(settings):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "invoice")
    grant(ctx, LIST)
    request(ctx, "100.00")
    request(ctx, "60.00", batch=batch(ctx, 2), current_target_amount="45.50")

    summary = services.settlement_invoice_summary(ctx.actor)

    assert summary["pending_amount"] == "145.50"
    assert Decimal(summary["pending_amount"]) == pending_listed(ctx.actor)


@pytest.fixture
def review_login(settings):
    """The billing-application fixtures sign in through Feishu review accounts."""
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


@pytest.mark.usefixtures("review_login")
def test_pending_amount_matches_the_pending_matter_list_across_sources():
    pmo, _, _, _, rows = accepted_pair()
    assert post(pmo, BASE, application_payload(rows[:1])).status_code == 200
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    listing = services.invoice_matters(actor, limit=100)
    # One application waits for 开票; the other batch's request is still being arranged.
    assert {row["status"] for row in listing["items"]} == {"PENDING", "PROCESSING"}

    summary = services.settlement_invoice_summary(actor)

    assert Decimal(summary["pending_amount"]) == pending_listed(actor) > 0
    assert summary["partial"] is False


@pytest.mark.usefixtures("review_login")
def test_pending_group_amount_counts_only_members_not_reserved_elsewhere():
    from tests.test_rev7_group_invoices import approved_group

    pmo, _, _, _, _, batches, _ = approved_group()
    for row in AcceptanceBillingRequest.objects.filter(batch__in=batches):
        AcceptanceEvent.objects.filter(pk=row.source_event_id).update(after={})
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    listing = services.invoice_matters(actor, status="PENDING", limit=100)
    assert [row["source_type"] for row in listing["items"]] == ["GROUP"]
    assert len(listing["items"][0]["members"]) == 2

    assert Decimal(services.settlement_invoice_summary(actor)["pending_amount"]) == (
        pending_listed(actor)
    )


def test_totals_leave_out_projects_whose_figures_are_hidden_without_dating_them(settings):
    ctx = create_settlement_context(settings)
    project, other_batch = other_project(ctx)
    field_grants(ctx, "invoice", scope="self")
    grant(ctx, LIST)
    invoice(ctx, "10.00", key="own")
    hidden = invoice(ctx, "99.00", key="other", project=project, batches=[other_batch])
    # Shared with a hidden project, so the list masks it as a whole.
    invoice(ctx, "30.00", key="shared", batches=[ctx.batch, other_batch])
    request(ctx, "40.00", batch=batch(ctx, 2))
    request(ctx, "70.00", batch=batch(ctx, 2, project))

    expected = {
        "pending_amount": "40.00",
        "month_issued_amount": "10.00",
        "month_reversed_amount": "0.00",
        "partial": True,
        "as_of": TODAY(),
    }
    assert services.settlement_invoice_summary(ctx.actor) == expected
    # A hidden invoice's date or status must not change whether the totals are partial.
    SettlementInvoice.objects.filter(pk=hidden.pk).update(issued_on=last_month())
    assert services.settlement_invoice_summary(ctx.actor) == expected
    SettlementInvoice.objects.filter(pk=hidden.pk).update(
        status="REVERSED", reversed_at=timezone.now()
    )
    assert services.settlement_invoice_summary(ctx.actor) == expected


def test_totals_are_withheld_when_no_visible_amount_is_readable(settings):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "receipt")
    grant(ctx, LIST)
    invoice(ctx, "10.00", key="own")
    request(ctx, "40.00")

    assert services.settlement_invoice_summary(ctx.actor) == {
        "pending_amount": None,
        "month_issued_amount": None,
        "month_reversed_amount": None,
        "partial": False,
        "as_of": TODAY(),
    }


def test_hidden_issue_date_withholds_only_the_issued_total(settings):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "invoice")
    grant_operation(ctx.person, "iam.fin_invoice_issued_on_view", effect="deny")
    grant(ctx, LIST)
    invoice(ctx, "10.00", key="own")
    request(ctx, "40.00", batch=batch(ctx, 2))

    summary = services.settlement_invoice_summary(ctx.actor)

    assert (summary["pending_amount"], summary["month_issued_amount"]) == ("40.00", None)
    assert summary["month_reversed_amount"] == "0.00"


@pytest.mark.parametrize("scope", ["all", "self", "all_except_self"])
def test_totals_are_zero_without_rows_when_amounts_would_be_readable(settings, scope):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "invoice", scope=scope)
    grant(ctx, LIST)

    summary = services.settlement_invoice_summary(ctx.actor)

    assert summary == {
        "pending_amount": "0.00",
        "month_issued_amount": "0.00",
        "month_reversed_amount": "0.00",
        "partial": False,
        "as_of": TODAY(),
    }


@pytest.mark.parametrize("missing", ["workspace", "list"])
def test_totals_require_the_finance_workspace_and_the_invoice_list(settings, missing):
    ctx = create_settlement_context(settings)
    if missing == "workspace":
        grant(ctx, LIST)
    else:
        field_grants(ctx, "invoice")
    with pytest.raises(PermissionDenied):
        services.settlement_invoice_summary(ctx.actor)


def test_pending_total_reads_a_fixed_number_of_queries(settings):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "invoice")
    grant(ctx, LIST)
    request(ctx, "10.00", batch=batch(ctx, 2))
    invoice(ctx, "1.00", key="one")
    services.settlement_invoice_summary(ctx.actor)
    with CaptureQueriesContext(connection) as single:
        services.settlement_invoice_summary(ctx.actor)
    for sequence in range(3, 7):
        request(ctx, "10.00", batch=batch(ctx, sequence))
        invoice(ctx, "1.00", key=f"more-{sequence}")
    with CaptureQueriesContext(connection) as many:
        summary = services.settlement_invoice_summary(ctx.actor)

    assert (summary["pending_amount"], summary["month_issued_amount"]) == ("50.00", "5.00")
    assert len(many.captured_queries) == len(single.captured_queries)


def test_summary_route_returns_totals_and_rejects_actors_without_the_list(settings, client):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "invoice")
    grant(ctx, LIST)
    invoice(ctx, "10.00", key="own")
    request(ctx, "40.00", batch=batch(ctx, 2))
    login(client, ctx.actor)
    url = "/api/v1/annotation-projects/settlement/invoices/summary"

    response = client.get(url)

    assert response.status_code == 200
    assert response.json() == {
        "pending_amount": "40.00",
        "month_issued_amount": "10.00",
        "month_reversed_amount": "0.00",
        "partial": False,
        "as_of": str(TODAY()),
    }
    other = create_settlement_context(settings, suffix="invoice-summary-denied")
    field_grants(other, "invoice")
    client.logout()
    login(client, other.actor)
    assert client.get(url).status_code == 403
