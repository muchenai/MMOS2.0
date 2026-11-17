"""Legacy company facts stay readable; new writes are account-bound."""

from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from tests.test_cash_journal import legacy
from tests.test_finance_1030_cash import default_cash_account
from tests.test_finance_1030_cash import finance as finance

from modules.annotation import services
from modules.annotation.models.cash_balance import CashBook
from modules.iam.models import User

pytestmark = pytest.mark.django_db


def opening(actor, **changes):
    account = default_cash_account()
    services.bank_account_opening(
        actor,
        account.pk,
        dict(
            opening_date=changes.get("opening_date", "2026-01-01"),
            opening_amount=changes.get("opening_amount", "1000.00"),
            reason=changes.get("reason", "核实"),
            evidence_reference="bank-test",
            version=account.version,
            idempotency_key=f"opening-{account.version}",
        ),
    )
    return services.cash_balance(actor)


def test_legacy_unconfirmed_is_unknown(finance):
    assert services.legacy_cash_balance(finance)["current_balance"] is None


def test_archive_does_not_include_new_entries_or_bank_openings(finance):
    old = legacy(
        finance,
        income="20.00",
        expense="0",
        inclusion_state="POSTED",
        business_date=date(2026, 1, 2),
    )
    CashBook.objects.create(
        pk=1,
        opening_date=date(2026, 1, 1),
        opening_amount=Decimal("100"),
        archived_through_entry_id=old.pk,
    )
    legacy(
        finance,
        key="new",
        income="900",
        expense="0",
        inclusion_state="POSTED",
        business_date=date(2026, 1, 3),
    )
    opening(finance)
    result = services.legacy_cash_balance(finance)
    assert result["current_balance"] == "120.00"
    assert result["can_confirm_opening"] is False
    assert result["can_correct_opening"] is False
    assert result["can_reconcile_balance"] is False
    assert services.cash_balance(finance)["current_balance"] == "1000.00"


@pytest.mark.parametrize(
    "method", ["preview_cash_opening", "confirm_cash_opening", "cash_reconcile_balance"]
)
def test_retired_company_writes_cannot_change_evidence(finance, method):
    book = CashBook.objects.create(
        pk=1, opening_date=date(2026, 1, 1), opening_amount=Decimal("888")
    )
    with pytest.raises(HttpError, match="只读"):
        getattr(services, method)(finance, {})
    book.refresh_from_db()
    assert book.opening_amount == Decimal("888") and book.version == 0


def test_legacy_view_remains_independently_authorized():
    user = User.objects.create_user(username="no-legacy-balance")
    with pytest.raises(PermissionDenied):
        services.legacy_cash_balance(user)
