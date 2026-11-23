from datetime import date
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tests.test_cash_journal import legacy
from tests.test_finance_1030_cash import finance  # noqa: F401, F811

from modules.annotation import services
from modules.annotation.use_cases.operations import cash_queries

pytestmark = pytest.mark.django_db


@pytest.fixture
def finance_user(request):
    return request.getfixturevalue("finance")


def test_cash_journal_list_does_not_lock_cash_book(finance_user):
    legacy(finance_user, key="read-performance-lock")

    with CaptureQueriesContext(connection) as queries:
        result = services.cash_entries(finance_user, date_from=date.today(), date_to=date.today())

    assert result["total"] == 1
    assert not any("FOR UPDATE" in query["sql"].upper() for query in queries.captured_queries)


def test_cash_journal_detail_does_not_lock_cash_book(finance_user):
    entry = legacy(finance_user, key="read-performance-detail")

    with CaptureQueriesContext(connection) as queries:
        result = services.cash_entry(finance_user, entry["id"])

    assert result["id"] == entry["id"]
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
