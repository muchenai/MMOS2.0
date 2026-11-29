"""Contract ledger counts follow the contract dates inside the list's scope and fields."""

from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation import services
from modules.annotation.models import ContractReadRecord
from test_contract_api import login
from test_contract_filter_options import foreign_source as foreign_source
from test_contract_filter_options import scoped_actor, write
from test_contract_projection import source as source

pytestmark = pytest.mark.django_db

URL = "/api/v1/annotation-projects/contracts/summary"


def dated(source, record_id, start, end):
    """Write a contract whose dates are offsets in days from today, or None."""
    today = timezone.localdate()
    return write(
        source,
        record_id,
        {
            "合同开始日期": None if start is None else (today + timedelta(days=start)).isoformat(),
            "合同到期日期": None if end is None else (today + timedelta(days=end)).isoformat(),
        },
    )


def test_counts_follow_the_contract_dates_in_the_actors_company(settings, source, foreign_source):
    dated(source, "running", -10, 200)
    dated(source, "long", -1, 400)
    dated(source, "ending", -100, 30)
    dated(source, "ends-today", -5, 0)
    dated(source, "edge", -1, 90)
    dated(source, "beyond", -1, 91)
    dated(source, "ended", -300, -1)
    dated(source, "not-started", 10, 60)
    dated(source, "no-start", None, 20)
    dated(source, "no-end", -10, None)
    gone = dated(source, "gone", -10, 10)
    ContractReadRecord.objects.filter(pk=gone.pk).update(missing_from_scan=True)
    dated(foreign_source, "foreign", -10, 10)
    actor, _ = scoped_actor(settings, source.company)

    assert services.contract_summary(actor) == {
        # running, long, ending, ends-today, edge and beyond have begun and not yet ended.
        "active_count": 6,
        # ending, ends-today, edge, not-started and no-start end within 90 days.
        "expiring_count": 5,
        "expiring_days": 90,
        "as_of": timezone.localdate(),
    }
    # The list keeps every row of the company, including the one missing from the scan.
    assert services.list_contracts(actor)["count"] == 11


def test_query_count_does_not_grow_with_the_ledger(settings, source):
    actor, _ = scoped_actor(settings, source.company)

    def queries():
        with CaptureQueriesContext(connection) as captured:
            services.contract_summary(actor)
        return len(captured)

    dated(source, "first", -1, 10)
    few = queries()
    for index in range(5):
        dated(source, f"more{index}", -1, 10)
    assert queries() == few


@pytest.mark.parametrize(
    ("denied", "active", "expiring"),
    [("start_date", None, 1), ("end_date", None, None), ("status", 1, 1)],
)
def test_withheld_dates_hide_the_counts_they_build(settings, source, denied, active, expiring):
    dated(source, "row", -1, 10)
    actor, person = scoped_actor(settings, source.company)
    grant_operation(person, f"iam.fin_contract_{denied}_view", effect="deny")

    summary = services.contract_summary(actor)
    assert (summary["active_count"], summary["expiring_count"]) == (active, expiring)


def test_totals_require_the_list_permission(settings, source):
    from finance_test_helpers import grant_finance

    dated(source, "row", -1, 10)
    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    person.company = source.company
    person.save(update_fields=["company"])
    grant_finance(person, "contract")
    with pytest.raises(PermissionDenied):
        services.contract_summary(actor)

    grant = grant_operation(person, "annotation.view_contracts")
    assert services.contract_summary(actor)["active_count"] == 1
    grant.is_active = False
    grant.save(update_fields=["is_active"])
    with pytest.raises(PermissionDenied):
        services.contract_summary(actor)


def test_http_route_is_not_taken_for_a_record_and_rejects_queries(client, settings, source):
    dated(source, "row", -1, 10)
    actor, _ = create_ready_actor(settings)
    login(client, actor)
    assert client.get(URL).status_code == 403
    actor.is_superuser = True
    actor.save()
    response = client.get(URL)
    assert response.status_code == 200
    assert response.json() == {
        "active_count": 1,
        "expiring_count": 1,
        "expiring_days": 90,
        "as_of": timezone.localdate().isoformat(),
    }
    assert client.get(URL, {"status": "履行中"}).status_code == 422
