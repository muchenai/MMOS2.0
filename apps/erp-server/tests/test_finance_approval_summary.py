"""Finance approval ledger totals follow the paid and unpaid columns of the list."""

from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests.granular_helpers import grant_operation
from tests.test_finance_approval_records import (
    actor as actor,
)
from tests.test_finance_approval_records import (
    config as config,
)
from tests.test_finance_approval_records import (
    configure as configure,
)
from tests.test_finance_approval_records import granular_actor
from tests.test_finance_payment_targets import cash, record

from modules.integration import services

pytestmark = pytest.mark.django_db
URL = "/api/v1/integrations/finance-approvals/summary"


def row(config, kind, code, **changes):
    return record(config, kind, source_instance_code=f"summary-{code}", **changes)


def ledger(config, actor):
    """Approved, settled, rejected, unknown and excluded records with real cash."""
    project = row(config, "PROJECT_PAYMENT", "project")
    cash(actor, project, amount="30.00")
    loan = row(config, "LOAN_REQUEST", "loan", approved_amount=Decimal("200.00"))
    cash(actor, loan, amount="50.00")
    settled = row(config, "CORPORATE_PAYMENT", "settled", approved_amount=Decimal("50.00"))
    cash(actor, settled, amount="50.00")
    overpaid = row(config, "CORPORATE_PAYMENT", "overpaid", approved_amount=Decimal("20.00"))
    cash(actor, overpaid, amount="30.00")
    unknown = row(config, "CORPORATE_PAYMENT", "unknown", approved_amount=None)
    cash(actor, unknown, amount="10.00")
    row(config, "CORPORATE_PAYMENT", "rejected", conclusion="REJECTED")
    foreign = row(config, "CORPORATE_PAYMENT", "foreign", currency="USD")
    cash(actor, foreign, amount="40.00")
    unread = row(config, "LOAN_REQUEST", "unread", last_success_at=None)
    cash(actor, unread, amount="60.00")


def test_totals_match_the_ledger_paid_and_unpaid_columns(config, actor):
    ledger(config, actor)
    summary = services.finance_approval_payment_summary(actor)
    assert summary == {
        "unpaid_amount": "220.00",
        "unpaid_count": 2,
        "paid_amount": "170.00",
        "as_of": timezone.localdate(),
    }
    items = services.finance_approval_records(actor, limit=100)["items"]
    paid = sum(Decimal(item["paid_amount"]) for item in items if item["paid_amount"])
    pending = [
        Decimal(item["unpaid_amount"])
        for item in items
        if item["conclusion"] == "APPROVED"
        and item["unpaid_amount"]
        and Decimal(item["unpaid_amount"])
    ]
    assert format(paid, ".2f") == summary["paid_amount"]
    assert (format(sum(pending), ".2f"), len(pending)) == ("220.00", 2)


def test_type_filter_limits_the_totals(config, actor):
    ledger(config, actor)
    loans = services.finance_approval_payment_summary(actor, approval_type="LOAN_REQUEST")
    assert (loans["unpaid_amount"], loans["unpaid_count"], loans["paid_amount"]) == (
        "150.00",
        1,
        "50.00",
    )
    empty = services.finance_approval_payment_summary(actor, approval_type="EXPENSE_CLAIM")
    assert (empty["unpaid_amount"], empty["unpaid_count"], empty["paid_amount"]) == (
        "0.00",
        0,
        "0.00",
    )


def test_expense_claims_count_loan_offsets_as_settled(config, actor, monkeypatch):
    from modules.annotation import services as annotation

    partial = row(config, "EXPENSE_CLAIM", "partial")
    cash(actor, partial, amount="30.00")
    offset = row(config, "EXPENSE_CLAIM", "offset")
    offsets = {partial.pk: Decimal("50.00"), offset.pk: Decimal("100.00")}
    monkeypatch.setattr(
        annotation,
        "expense_loan_offset_totals",
        lambda ids: {pk: offsets[pk] for pk in ids if pk in offsets},
    )
    summary = services.finance_approval_payment_summary(actor, approval_type="EXPENSE_CLAIM")
    assert (summary["unpaid_amount"], summary["unpaid_count"], summary["paid_amount"]) == (
        "20.00",
        1,
        "30.00",
    )
    assert services.finance_approval_detail(actor, partial.pk)["unpaid_amount"] == "20.00"
    assert services.finance_approval_detail(actor, offset.pk)["unpaid_amount"] == "0.00"


def test_query_count_does_not_grow_with_the_ledger(config, actor):
    def queries():
        with CaptureQueriesContext(connection) as captured:
            services.finance_approval_payment_summary(actor)
        return len(captured)

    for kind in ("EXPENSE_CLAIM", "PROJECT_PAYMENT"):
        cash(actor, row(config, kind, f"first-{kind}"))
    queries()  # Warm the permission caches before comparing.
    first = queries()
    for index in range(4):
        for kind in ("EXPENSE_CLAIM", "PROJECT_PAYMENT"):
            cash(actor, row(config, kind, f"more-{kind}-{index}"))
    assert queries() == first


def test_revoked_permission_cannot_read_totals(config, actor):
    ledger(config, actor)
    actor.user_permissions.clear()
    with pytest.raises(PermissionDenied):
        services.finance_approval_payment_summary(actor)


@pytest.mark.parametrize(
    "denied,unpaid,paid",
    [
        ("conclusion", None, "170.00"),
        ("unpaid_amount", None, "170.00"),
        ("currency", None, "170.00"),
        ("paid_amount", None, None),
        ("approval_type", "220.00", "170.00"),
    ],
)
def test_withheld_fields_hide_the_totals_they_build(config, settings, denied, unpaid, paid):
    actor, person = granular_actor(settings)
    grant_operation(person, "integration.view_finance_approval", "all")
    ledger(config, actor)
    grant_operation(person, f"iam.fin_finance_approval_{denied}_view", effect="deny")
    summary = services.finance_approval_payment_summary(actor)
    assert (summary["unpaid_amount"], summary["paid_amount"]) == (unpaid, paid)
    assert summary["unpaid_count"] == (2 if unpaid else None)


def test_type_filter_requires_a_readable_type(config, settings):
    actor, person = granular_actor(settings)
    grant_operation(person, "integration.view_finance_approval", "all")
    ledger(config, actor)
    assert services.finance_approval_payment_summary(actor, approval_type="LOAN_REQUEST")
    grant_operation(person, "iam.fin_finance_approval_approval_type_view", effect="deny")
    with pytest.raises(PermissionDenied):
        services.finance_approval_payment_summary(actor, approval_type="LOAN_REQUEST")


def test_summary_route_is_not_taken_for_a_record(config, settings, client):
    from modules.iam.models import FeishuIdentity

    actor, person = granular_actor(settings)
    grant_operation(person, "integration.view_finance_approval", "all")
    ledger(config, actor)
    settings.SESSION_COOKIE_SECURE = False
    client.force_login(actor)
    session = client.session
    session["iam_auth_version"] = actor.auth_version
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session.save()
    response = client.get(URL, {"approval_type": "PROJECT_PAYMENT"})
    assert response.status_code == 200, response.content
    assert response.json() == {
        "unpaid_amount": "70.00",
        "unpaid_count": 1,
        "paid_amount": "30.00",
        "as_of": timezone.localdate().isoformat(),
    }
    assert client.get(URL, {"approval_type": "OTHER"}).status_code == 422
    grant_operation(person, "iam.fin_finance_approval_approval_type_view", effect="deny")
    assert client.get(URL, {"approval_type": "PROJECT_PAYMENT"}).status_code == 403
