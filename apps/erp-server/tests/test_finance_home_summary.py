"""Finance home figures: receivable aging, issued against received by month, journal to-dos.

Each figure follows the list it links to: the same rows, field access and permissions.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tests.test_cash_journal import legacy
from tests.test_settlement_invoice_summary import invoice, last_month, month_start
from tests.test_settlement_ledger_summary import (
    TODAY,
    field_grants,
    grant,
    login,
    other_project,
    pay,
    receipt,
    receivable,
)

from finance_test_helpers import grant_finance
from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models.cash_journal import CashJournalAllocation
from modules.iam.finance_field_catalog import FINANCE_FIELDS
from modules.iam.models import User

pytestmark = pytest.mark.django_db

BUCKETS = ["current", "1_30", "31_60", "61_90", "over_90"]
SERIES = ("view_settlement_invoice", "view_settlement_receipt")


def amounts(aging):
    assert [bucket["key"] for bucket in aging["buckets"]] == BUCKETS
    return [bucket["amount"] for bucket in aging["buckets"]]


def deny(person, resource, field):
    grant_operation(person, FINANCE_FIELDS[resource][field].code("view"), effect="deny")


def test_aging_splits_the_outstanding_total_by_days_past_due(settings):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "receivable")
    grant(ctx, "view_settlement_receivable")
    for late, amount in [
        (-5, "1.00"),
        (0, "2.00"),
        (1, "4.00"),
        (30, "8.00"),
        (31, "16.00"),
        (60, "32.00"),
        (61, "64.00"),
        (90, "128.00"),
        (91, "256.00"),
    ]:
        receivable(ctx, amount, TODAY() - timedelta(days=late), key=f"late{late}")
    # Without a due date nothing is overdue, as in the receivable list.
    receivable(ctx, "512.00", None, key="no-due")
    long_ago = TODAY() - timedelta(days=100)
    pay(ctx, receivable(ctx, "1000.00", long_ago, key="paid"), "1000.00", key="paid")
    pay(
        ctx, receivable(ctx, "50.00", TODAY() - timedelta(days=45), key="part"), "20.00", key="part"
    )
    receivable(ctx, "99.00", long_ago, key="void", status="REVERSED")

    aging = services.settlement_receivable_aging(ctx.actor)

    assert amounts(aging) == ["515.00", "12.00", "78.00", "192.00", "256.00"]
    assert (aging["partial"], aging["as_of"]) == (False, TODAY())
    summary = services.settlement_receivable_summary(ctx.actor)
    figures = [Decimal(amount) for amount in amounts(aging)]
    assert sum(figures) == Decimal(summary["outstanding_amount"])
    assert sum(figures[1:]) == Decimal(summary["overdue_amount"])


def test_aging_leaves_out_projects_whose_figures_are_hidden(settings):
    ctx = create_settlement_context(settings)
    project, batch = other_project(ctx)
    field_grants(ctx, "receivable", scope="self")
    grant(ctx, "view_settlement_receivable")
    receivable(ctx, "80.00", TODAY() - timedelta(days=10), key="own")
    receivable(
        ctx, "60.00", TODAY() - timedelta(days=100), key="other", project=project, batch=batch
    )

    aging = services.settlement_receivable_aging(ctx.actor)

    assert amounts(aging) == ["0.00", "80.00", "0.00", "0.00", "0.00"]
    assert aging["partial"] is True


@pytest.mark.parametrize("field", ["due_date", "overdue_amount", "outstanding_amount"])
def test_aging_is_withheld_when_a_field_it_splits_by_is_hidden(settings, field):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "receivable")
    deny(ctx.person, "receivable", field)
    grant(ctx, "view_settlement_receivable")
    receivable(ctx, "80.00", TODAY() - timedelta(days=10), key="own")

    aging = services.settlement_receivable_aging(ctx.actor)

    assert amounts(aging) == [None] * 5
    assert aging["partial"] is False


@pytest.mark.parametrize(("readable", "expected"), [(True, "0.00"), (False, None)])
def test_aging_without_rows_is_zero_only_when_amounts_would_be_readable(
    settings, readable, expected
):
    ctx = create_settlement_context(settings)
    if readable:
        field_grants(ctx, "receivable")
    else:
        grant_operation(ctx.person, "iam.access_finance")
    grant(ctx, "view_settlement_receivable")

    assert amounts(services.settlement_receivable_aging(ctx.actor)) == [expected] * 5


def recent_months():
    months = [month_start()]
    while len(months) < 12:
        months.append((months[-1] - timedelta(days=1)).replace(day=1))
    return months[::-1]


def test_billing_trend_compares_issued_invoices_with_posted_bank_receipts(settings):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "invoice", "receipt")
    grant(ctx, *SERIES)
    months = recent_months()
    first, previous, current = months[0], months[-2], months[-1]
    invoice(ctx, "100.00", key="this")
    invoice(ctx, "40.00", key="reversed", reversed_on=TODAY())
    invoice(ctx, "30.00", key="last", issued_on=last_month())
    invoice(ctx, "7.00", key="oldest", issued_on=first)
    invoice(ctx, "9.00", key="too-old", issued_on=first - timedelta(days=1))
    receipt(ctx, "60.00", key="this")
    receipt(ctx, "60.00", key="same-day")
    receipt(ctx, "5.00", key="transfer", source_kind="INTERNAL_TRANSFER")
    receipt(ctx, "3.00", key="reversed", status="REVERSED")
    receipt(ctx, "20.00", key="last", received_on=last_month())
    project, _ = other_project(ctx)
    project.pm = ctx.project.pm
    project.save(update_fields=["pm"])
    receipt(ctx, "20.00", key="same-pm", project=project, received_on=last_month())
    receipt(ctx, "11.00", key="too-old", received_on=first - timedelta(days=1))

    trend = services.settlement_billing_trend(ctx.actor)

    assert (trend["partial"], trend["as_of"]) == (False, TODAY())
    assert [row["month"] for row in trend["months"]] == [m.strftime("%Y-%m") for m in months]
    expected = {
        first: ("7.00", "0.00"),
        previous: ("30.00", "40.00"),
        current: ("100.00", "120.00"),
    }
    assert [(row["issued_amount"], row["received_amount"]) for row in trend["months"]] == [
        expected.get(month, ("0.00", "0.00")) for month in months
    ]
    month = services.settlement_receipt_summary(ctx.actor)["month_received_amount"]
    assert month == trend["months"][-1]["received_amount"]


def test_billing_trend_leaves_out_projects_whose_figures_are_hidden(settings):
    ctx = create_settlement_context(settings)
    project, batch = other_project(ctx)
    field_grants(ctx, "invoice", "receipt", scope="self")
    grant(ctx, *SERIES)
    invoice(ctx, "100.00", key="own")
    invoice(ctx, "50.00", key="other", project=project, batches=[batch])
    receipt(ctx, "60.00", key="own")
    receipt(ctx, "40.00", key="other", project=project)

    trend = services.settlement_billing_trend(ctx.actor)

    latest = trend["months"][-1]
    assert (latest["issued_amount"], latest["received_amount"], trend["partial"]) == (
        "100.00",
        "60.00",
        True,
    )


@pytest.mark.parametrize(("listed", "hidden"), [(SERIES[1], "issued"), (SERIES[0], "received")])
def test_billing_trend_leaves_a_series_the_actor_cannot_list_empty(settings, listed, hidden):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "invoice", "receipt")
    grant(ctx, listed)
    invoice(ctx, "100.00", key="own")
    receipt(ctx, "60.00", key="own")

    trend = services.settlement_billing_trend(ctx.actor)

    shown = "received" if hidden == "issued" else "issued"
    assert {row[f"{hidden}_amount"] for row in trend["months"]} == {None}
    assert (
        trend["months"][-1][f"{shown}_amount"] == {"issued": "100.00", "received": "60.00"}[shown]
    )


@pytest.mark.parametrize("missing", ["workspace", "lists"])
@pytest.mark.parametrize("entry", ["settlement_receivable_aging", "settlement_billing_trend"])
def test_home_figures_require_the_finance_workspace_and_a_list(settings, entry, missing):
    ctx = create_settlement_context(settings)
    if missing == "workspace":
        grant(ctx, "view_settlement_receivable", *SERIES)
    else:
        field_grants(ctx, "receivable", "invoice", "receipt")
    with pytest.raises(PermissionDenied):
        getattr(services, entry)(ctx.actor)


def test_settlement_home_routes_return_the_figures(settings, client):
    ctx = create_settlement_context(settings)
    field_grants(ctx, "receivable", "receipt")
    grant(ctx, "view_settlement_receivable", "view_settlement_receipt")
    receivable(ctx, "80.00", TODAY() - timedelta(days=40), key="own")
    receipt(ctx, "60.00", key="own")
    login(client, ctx.actor)
    base = "/api/v1/annotation-projects/settlement"

    aging = client.get(base + "/receivables/aging")
    assert aging.status_code == 200
    assert aging.json() == {
        "buckets": [
            {"key": key, "amount": "80.00" if key == "31_60" else "0.00"} for key in BUCKETS
        ],
        "partial": False,
        "as_of": str(TODAY()),
    }
    trend = client.get(base + "/billing-trend")
    assert trend.status_code == 200
    latest = trend.json()["months"][-1]
    assert latest == {
        "month": TODAY().strftime("%Y-%m"),
        "issued_amount": None,
        "received_amount": "60.00",
    }


def cash_book(owner):
    """Entries the summary must count or leave out, beside the journal's own rows."""
    legacy(owner, key="pending")
    legacy(owner, key="pending-income", income="30.00", expense="0.00")
    posted = {"inclusion_state": "POSTED"}
    income = legacy(owner, key="income", income="1000.00", expense="0.00", **posted)
    CashJournalAllocation.objects.create(entry=income, category="项目回款", amount="600.00")
    refunded = legacy(owner, key="refunded", income="200.00", expense="0.00", **posted)
    # The refund returns unlinked income: it leaves the income and is unlinked cash out itself.
    legacy(owner, key="refund", original_entry=refunded, expense="50.00", **posted)
    expense = legacy(owner, key="expense", **posted)
    CashJournalAllocation.objects.create(entry=expense, category="人力成本", amount="30.00")
    linked = legacy(owner, key="linked", **posted)
    CashJournalAllocation.objects.create(entry=linked, category="人力成本", amount="100.00")
    over = legacy(owner, key="over", **posted)
    CashJournalAllocation.objects.create(entry=over, category="人力成本", amount="150.00")
    inactive = legacy(owner, key="inactive", **posted)
    CashJournalAllocation.objects.create(
        entry=inactive, category="人力成本", amount="100.00", is_active=False
    )
    legacy(owner, key="voided", status="VOIDED", **posted)
    legacy(owner, key="opening", income="500.00", expense="0.00", is_opening=True, **posted)
    legacy(owner, key="excluded", inclusion_state="EXCLUDED")


def test_cash_summary_matches_the_journal_rows_it_links_to():
    owner = User.objects.create_superuser(username="cash-summary-owner")
    cash_book(owner)

    summary = services.cash_summary(owner)

    assert summary == {
        "pending_review_count": 2,
        "unallocated_income_amount": "550.00",
        "unallocated_expense_amount": "220.00",
        "as_of": TODAY(),
    }
    pending = services.cash_entries(owner, inclusion_state="PENDING_REVIEW")
    assert pending["total"] == summary["pending_review_count"]
    rows = services.cash_entries(owner, effective_only=True, limit=200)["items"]
    for direction in ("income", "expense"):
        total = sum(
            Decimal(row["unallocated_amount"]) for row in rows if Decimal(row[direction]) > 0
        )
        assert total == Decimal(summary[f"unallocated_{direction}_amount"])


def cash_viewer(settings):
    activate_granular_permissions()
    viewer, person = create_ready_actor(settings, suffix="cash-summary")
    grant_finance(person, "cash")
    grant_operation(person, "annotation.view_cash_journal")
    return viewer, person


def test_cash_summary_withholds_figures_whose_fields_are_hidden(settings):
    owner = User.objects.create_superuser(username="cash-summary-owner")
    cash_book(owner)
    viewer, person = cash_viewer(settings)
    readable = services.cash_summary(viewer)
    assert (
        readable["pending_review_count"],
        readable["unallocated_income_amount"],
        readable["unallocated_expense_amount"],
    ) == (2, "550.00", "220.00")

    deny(person, "cash", "unallocated_amount")
    hidden = services.cash_summary(viewer)
    assert (
        hidden["pending_review_count"],
        hidden["unallocated_income_amount"],
        hidden["unallocated_expense_amount"],
    ) == (2, None, None)

    deny(person, "cash", "inclusion_state")
    assert services.cash_summary(viewer)["pending_review_count"] is None


def test_cash_summary_requires_the_journal(settings):
    activate_granular_permissions()
    viewer, person = create_ready_actor(settings, suffix="cash-summary-denied")
    grant_finance(person, "cash")
    with pytest.raises(PermissionDenied):
        services.cash_summary(viewer)


def test_cash_summary_reads_a_fixed_number_of_queries():
    owner = User.objects.create_superuser(username="cash-summary-owner")
    legacy(owner, key="first", inclusion_state="POSTED")
    services.cash_summary(owner)  # Warm per-process caches before counting.
    with CaptureQueriesContext(connection) as small:
        services.cash_summary(owner)
    cash_book(owner)
    with CaptureQueriesContext(connection) as large:
        services.cash_summary(owner)
    assert len(large) == len(small)


def test_cash_summary_route(settings, client):
    owner = User.objects.create_superuser(username="cash-summary-owner")
    cash_book(owner)
    viewer, _person = cash_viewer(settings)
    login(client, viewer)

    response = client.get("/api/v1/annotation-projects/cash-journal/summary")

    assert response.status_code == 200
    assert response.json() == {
        "pending_review_count": 2,
        "unallocated_income_amount": "550.00",
        "unallocated_expense_amount": "220.00",
        "as_of": str(TODAY()),
    }
