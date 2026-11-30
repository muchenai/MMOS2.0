"""Receipt and receivable ledger totals follow list visibility and per-project field access."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models import AcceptanceBatch, Project
from modules.annotation.models.settlement import (
    InvoiceAllocation,
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceipt,
    SettlementReceivable,
)
from modules.iam.finance_field_catalog import FINANCE_FIELDS
from modules.iam.models import FeishuIdentity

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate
LISTS = ("view_settlement_receipt", "view_settlement_receivable")


def grant(ctx, *codes, scope="all"):
    for code in codes:
        grant_operation(ctx.person, "annotation." + code, scope)


def field_grants(ctx, *resources, scope="all"):
    """``all_except_self`` is not stored; it is an "all" grant minus a "self" deny."""
    grant_operation(ctx.person, "iam.access_finance")
    for resource in resources:
        for field in FINANCE_FIELDS[resource].values():
            for action in field.actions:
                code = field.code(action)
                grant_operation(ctx.person, code, "all" if scope == "all_except_self" else scope)
                if scope == "all_except_self":
                    grant_operation(ctx.person, code, "self", effect="deny")


def other_project(ctx):
    project = Project.objects.create(
        project_code="P-other-summary",
        project_name="他人项目",
        customer=ctx.project.customer,
        requirement=ctx.project.requirement,
        pm=ctx.other_person,
        status="OPERATING",
        is_legacy=False,
    )
    batch = AcceptanceBatch.objects.create(
        project=project,
        sequence=1,
        title="第一期",
        delivery_scope="测试交付范围",
        amount=Decimal("100.00"),
        recorded_by=ctx.actor,
    )
    return project, batch


def receivable(ctx, amount, due_date, *, key, project=None, batch=None, status="ISSUED"):
    project, batch = project or ctx.project, batch or ctx.batch
    invoice = SettlementInvoice.objects.create(
        project=project,
        actor=ctx.actor,
        invoice_no="INV-" + key,
        amount=amount,
        issued_on=TODAY(),
        evidence_url="https://example.com/invoice",
        idempotency_key="invoice-" + key,
        request_hash="seed",
        status=status,
    )
    line = InvoiceAllocation.objects.create(invoice=invoice, batch=batch, amount=amount)
    return SettlementReceivable.objects.create(
        project=project, batch=batch, invoice_allocation=line, amount=amount, due_date=due_date
    )


def receipt(ctx, amount, *, key, project=None, received_on=None, **changes):
    return SettlementReceipt.objects.create(
        project=project or ctx.project,
        actor=ctx.actor,
        reference="bank-" + key,
        amount=amount,
        received_on=received_on or TODAY(),
        evidence_url="https://example.com/receipt",
        idempotency_key="receipt-" + key,
        request_hash="seed",
        **changes,
    )


def pay(ctx, due, amount, *, key, status="POSTED", receipt_status="POSTED"):
    source = receipt(ctx, amount, key=key, project=due.project, status=receipt_status)
    return ReceiptAllocation.objects.create(
        receipt=source, receivable=due, amount=amount, actor=ctx.actor, status=status
    )


def test_month_received_counts_only_posted_bank_receipts_of_this_month(settings):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "receipt")
    grant(ctx, "view_settlement_receipt")
    month_start = TODAY().replace(day=1)
    receipt(ctx, "10.00", key="today")
    receipt(ctx, "5.25", key="first", received_on=month_start)
    receipt(ctx, "7.00", key="transfer", source_kind="INTERNAL_TRANSFER")
    receipt(ctx, "3.00", key="reversed", status="REVERSED")
    receipt(ctx, "20.00", key="last-month", received_on=month_start - timedelta(days=1))
    receipt(
        ctx, "4.00", key="next-month", received_on=(month_start + timedelta(days=32)).replace(day=1)
    )

    assert services.settlement_receipt_summary(ctx.actor) == {
        "month_received_amount": "15.25",
        "partial": False,
        "as_of": TODAY(),
    }


def test_receivable_totals_match_the_outstanding_and_overdue_lists(settings):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "receivable")
    grant(ctx, "view_settlement_receivable")
    past, future = TODAY() - timedelta(days=1), TODAY() + timedelta(days=1)
    pay(ctx, receivable(ctx, "80.00", past, key="part"), "10.00", key="part")
    receivable(ctx, "50.00", future, key="later")
    receivable(ctx, "15.00", TODAY(), key="due-today")
    receivable(ctx, "12.00", None, key="no-due")
    pay(ctx, receivable(ctx, "30.00", past, key="paid"), "30.00", key="paid")
    undone = receivable(ctx, "40.00", past, key="undone")
    pay(ctx, undone, "40.00", key="undone-line", status="REVERSED")
    pay(ctx, undone, "40.00", key="undone-receipt", receipt_status="REVERSED")
    receivable(ctx, "99.00", past, key="void", status="REVERSED")

    summary = services.settlement_receivable_summary(ctx.actor)

    assert summary == {
        "outstanding_amount": "187.00",
        "overdue_amount": "110.00",
        "partial": False,
        "as_of": TODAY(),
    }
    outstanding = services.settlement_receivables(ctx.actor, outstanding_only=True, limit=50)
    overdue = services.settlement_receivables(ctx.actor, overdue_only=True, limit=50)
    assert sum(Decimal(row["outstanding_amount"]) for row in outstanding["items"]) == Decimal(
        summary["outstanding_amount"]
    )
    assert outstanding["count"] == 5
    assert sorted(row["invoice_no"] for row in overdue["items"]) == ["INV-part", "INV-undone"]
    assert sum(Decimal(row["overdue_amount"]) for row in overdue["items"]) == Decimal("110.00")


def test_totals_leave_out_projects_whose_figures_are_hidden_without_dating_them(settings):
    ctx = create_settlement_context(settings)
    project, batch = other_project(ctx)
    field_grants(ctx, "receipt", "receivable", scope="self")
    grant(ctx, *LISTS)
    past = TODAY() - timedelta(days=1)
    receipt(ctx, "10.00", key="own")
    hidden = receipt(ctx, "99.00", key="other", project=project)
    receivable(ctx, "80.00", past, key="own")
    receivable(ctx, "60.00", past, key="other", project=project, batch=batch)

    expected_receipts = {"month_received_amount": "10.00", "partial": True, "as_of": TODAY()}
    assert services.settlement_receipt_summary(ctx.actor) == expected_receipts
    assert services.settlement_receivable_summary(ctx.actor) == {
        "outstanding_amount": "80.00",
        "overdue_amount": "80.00",
        "partial": True,
        "as_of": TODAY(),
    }
    # A hidden project's receipt date must not change whether the total is partial.
    SettlementReceipt.objects.filter(pk=hidden.pk).update(
        received_on=TODAY().replace(day=1) - timedelta(days=1)
    )
    assert services.settlement_receipt_summary(ctx.actor) == expected_receipts


def test_totals_are_withheld_when_no_visible_amount_is_readable(settings):
    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "iam.access_finance")
    grant(ctx, *LISTS)
    receipt(ctx, "10.00", key="own")
    receivable(ctx, "80.00", TODAY() - timedelta(days=1), key="own")

    assert services.settlement_receipt_summary(ctx.actor)["month_received_amount"] is None
    assert services.settlement_receivable_summary(ctx.actor) == {
        "outstanding_amount": None,
        "overdue_amount": None,
        "partial": False,
        "as_of": TODAY(),
    }


def test_hidden_overdue_field_withholds_only_the_overdue_total(settings):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "receivable")
    grant_operation(ctx.person, "iam.fin_receivable_overdue_amount_view", effect="deny")
    grant(ctx, "view_settlement_receivable")
    receivable(ctx, "80.00", TODAY() - timedelta(days=1), key="own")

    summary = services.settlement_receivable_summary(ctx.actor)

    assert (summary["outstanding_amount"], summary["overdue_amount"]) == ("80.00", None)
    with pytest.raises(PermissionDenied):
        services.settlement_receivables(ctx.actor, overdue_only=True)


@pytest.mark.parametrize("scope", ["all", "self", "all_except_self"])
def test_totals_are_zero_without_rows_when_amounts_would_be_readable(settings, scope):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "receipt", "receivable", scope=scope)
    grant(ctx, *LISTS)

    assert services.settlement_receipt_summary(ctx.actor)["month_received_amount"] == "0.00"
    summary = services.settlement_receivable_summary(ctx.actor)
    assert (summary["outstanding_amount"], summary["overdue_amount"], summary["partial"]) == (
        "0.00",
        "0.00",
        False,
    )


def test_totals_without_rows_stay_withheld_when_amounts_are_not_granted(settings):
    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "iam.access_finance")
    grant(ctx, *LISTS)

    assert services.settlement_receipt_summary(ctx.actor)["month_received_amount"] is None
    assert services.settlement_receivable_summary(ctx.actor)["outstanding_amount"] is None


@pytest.mark.parametrize("missing", ["workspace", "list"])
@pytest.mark.parametrize(
    ("entry", "code"),
    [
        ("settlement_receipt_summary", "view_settlement_receipt"),
        ("settlement_receivable_summary", "view_settlement_receivable"),
    ],
)
def test_totals_require_the_finance_workspace_and_the_list_permission(
    settings, entry, code, missing
):
    ctx = create_settlement_context(settings)
    if missing == "workspace":
        grant(ctx, code)
    else:
        field_grants(ctx, "receipt", "receivable")
    with pytest.raises(PermissionDenied):
        getattr(services, entry)(ctx.actor)


def login(client, actor):
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()


def test_summary_routes_return_totals_and_reject_actors_without_the_list(settings, client):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "receipt", "receivable")
    grant(ctx, "view_settlement_receivable")
    due = receivable(ctx, "80.00", TODAY() - timedelta(days=1), key="own")
    login(client, ctx.actor)
    base = "/api/v1/annotation-projects/settlement"

    response = client.get(base + "/receivables/summary")
    assert response.status_code == 200
    assert response.json() == {
        "outstanding_amount": "80.00",
        "overdue_amount": "80.00",
        "partial": False,
        "as_of": str(TODAY()),
    }
    overdue = client.get(base + "/receivables", {"overdue_only": "true"})
    assert overdue.status_code == 200
    assert [row["id"] for row in overdue.json()["items"]] == [due.pk]
    assert client.get(base + "/receipts/summary").status_code == 403
