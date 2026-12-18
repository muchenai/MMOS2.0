from datetime import date
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tests.test_cash_journal import legacy
from tests.test_finance_1030_cash import finance  # noqa: F401, F811
from tests.test_granular_settlement import grant_cash
from tests.test_settlement_ledger_summary import field_grants, pay, receivable

from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models.settlement import ReceiptAllocation
from modules.annotation.use_cases.operations import cash_queries

pytestmark = pytest.mark.django_db


@pytest.fixture
def finance_user(request):
    return request.getfixturevalue("finance")


def test_income_targets_sum_posted_receipts_once_per_page(settings):
    ctx = create_settlement_context(settings)
    grant_cash(ctx)
    field_grants(ctx, "cash", "invoice", "receivable")
    dues = [receivable(ctx, "80.00", None, key=f"due-{i}") for i in range(50)]
    pay(ctx, dues[0], "10.00", key="first")
    pay(ctx, dues[0], "10.00", key="second")
    pay(ctx, dues[0], "5.00", key="reversed-line", status="REVERSED")
    pay(ctx, dues[0], "4.00", key="reversed-receipt", receipt_status="REVERSED")
    pay(ctx, dues[-1], "12.75", key="last")
    expected = ["60.00", *(["80.00"] * 48), "67.25"]
    counts = []
    for limit in (1, 10, 50):
        with CaptureQueriesContext(connection) as queries:
            result = services.cash_targets(ctx.actor, direction="income", limit=limit)
        counts.append(len(queries))
        assert result["total"] == 50
        assert [row["available_amount"] for row in result["items"]] == expected[:limit]
        sums = sum(
            "SUM(" in query["sql"] and ReceiptAllocation._meta.db_table in query["sql"]
            for query in queries
        )
        assert sums == 1
    assert max(counts) == counts[0]


def test_cash_journal_list_does_not_lock_cash_book(finance_user):
    legacy(finance_user, key="read-performance-lock")

    with CaptureQueriesContext(connection) as queries:
        result = services.cash_entries(finance_user, date_from=date.today(), date_to=date.today())

    assert result["total"] == 1
    assert not any("FOR UPDATE" in query["sql"].upper() for query in queries.captured_queries)


def test_journal_projects_transfer_legs_in_page_query(finance_user):
    from modules.annotation.models import BankTransfer

    outgoing = legacy(finance_user, key="transfer-out")
    incoming = legacy(finance_user, key="transfer-in", income=100, expense=0)
    transfer = BankTransfer.objects.create(
        outgoing_entry=outgoing, incoming_entry=incoming, actor=finance_user
    )
    with CaptureQueriesContext(connection) as queries:
        page = services.cash_entries(finance_user)
    assert [(row["transfer_id"], row["transfer_status"]) for row in page["items"]] == [
        (transfer.pk, "PAIRED"),
        (transfer.pk, "PAIRED"),
    ]
    transfer_reads = [
        query["sql"] for query in queries if 'FROM "annotation_banktransfer' in query["sql"]
    ]
    assert transfer_reads
    assert all('FROM "annotation_cashjournalentry"' in sql for sql in transfer_reads)


def test_cash_read_uses_finance_grants_without_project_memberships(settings, mocker):
    from django.core.exceptions import PermissionDenied

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.annotation.use_cases import member_permissions

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="cash-reader")
    grant_operation(person, "iam.access_finance")
    view = grant_operation(person, "annotation.view_cash_journal")
    memberships = mocker.spy(member_permissions, "member_permissions_by_project")

    assert services.cash_entries(actor)["items"] == []
    view.delete()
    with pytest.raises(PermissionDenied):
        services.cash_entries(actor)
    memberships.assert_not_called()


def test_cash_journal_detail_does_not_lock_cash_book(finance_user):
    entry = legacy(finance_user, key="read-performance-detail")

    with CaptureQueriesContext(connection) as queries:
        result = services.cash_entry(finance_user, entry.pk)

    assert result["id"] == entry.pk
    assert not any("FOR UPDATE" in query["sql"].upper() for query in queries.captured_queries)


def test_cash_overview_only_snapshots_rows_in_requested_date_range(finance_user, monkeypatch):
    legacy(
        finance_user,
        key="read-performance-old",
        business_date=date(2026, 1, 1),
        inclusion_state="POSTED",
    )
    current = legacy(
        finance_user,
        key="read-performance-current",
        business_date=date(2026, 1, 2),
        inclusion_state="POSTED",
    )
    captured_ids = []
    original = cash_queries.entry_snapshot

    def capture(entry):
        captured_ids.append(entry.pk)
        return original(entry)

    monkeypatch.setattr(cash_queries, "entry_snapshot", capture)
    result = services.cash_overview(
        finance_user,
        date_from=date(2026, 1, 2),
        date_to=date(2026, 1, 2),
    )

    assert result["count"] == 1
    assert captured_ids == [current.pk]


def test_cash_overview_amounts_match_journal_rows_for_same_date_filter(finance_user):
    day = date(2026, 1, 2)
    legacy(
        finance_user,
        key="read-performance-income",
        business_date=day,
        income="100.00",
        expense="0.00",
        inclusion_state="POSTED",
    )
    legacy(
        finance_user,
        key="read-performance-expense",
        business_date=day,
        income="0.00",
        expense="40.00",
        inclusion_state="POSTED",
    )

    overview = services.cash_overview(finance_user, date_from=day, date_to=day)
    journal = services.cash_entries(finance_user, date_from=day, date_to=day)

    assert overview["income"] == "100.00"
    assert overview["expense"] == "40.00"
    assert sum((Decimal(item["income"]) for item in journal["items"]), Decimal("0")) == Decimal(
        "100.00"
    )
    assert sum((Decimal(item["expense"]) for item in journal["items"]), Decimal("0")) == Decimal(
        "40.00"
    )
