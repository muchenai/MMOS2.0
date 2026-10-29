"""Approval reads avoid JIT overhead without leaking settings or changing scoped totals."""

import pytest
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, connection, transaction
from django.test.utils import CaptureQueriesContext

from granular_helpers import grant_operation
from modules.hr.models import PersonnelChange
from modules.integration import services
from modules.integration.feishu.approval_field_mapping import MAPPINGS
from modules.integration.use_cases import approval_display
from test_hr_display import allow, event
from test_hr_display import roster as display_roster  # noqa: F401 -- fixture
from test_hr_execution_display import job_for
from test_sync_queries import sync_roster  # noqa: F401 -- fixture dependency

pytestmark = pytest.mark.django_db
KINDS = ["PROBATION_CONVERSION", "POSITION_TRANSFER", "RESIGNATION"]


@pytest.fixture
def roster(request):
    return request.getfixturevalue("display_roster")


def jit_setting():
    with connection.cursor() as cursor:
        cursor.execute("SHOW jit")
        return cursor.fetchone()[0]


@pytest.mark.parametrize("change_count", [0, 2])
def test_history_link_read_only_visits_events_with_visible_personnel_changes(
    roster, monkeypatch, change_count
):
    from modules.hr import services as hr_services

    allow(roster)
    grant_operation(roster.person, "hr.view_assignment_history")
    history = [event(roster, version=version) for version in range(1, 61)]
    changes = [
        PersonnelChange.objects.create(
            person=roster.person,
            source_event=history[index],
            change_type="RESIGNATION",
            status="APPLIED",
        )
        for index in range(change_count)
    ]
    received_ids = []
    original = hr_services.personnel_change_references

    def capture(actor, source_event_ids):
        received_ids.extend(source_event_ids)
        return original(actor, source_event_ids)

    monkeypatch.setattr(hr_services, "personnel_change_references", capture)
    result = services.approval_display_page(roster.actor, limit=20)
    assert result["count"] == 1
    assert result["items"][0]["latest_event_id"] == history[-1].pk
    assert result["items"][0]["personnel_change_ids"] == [change.pk for change in changes]
    # Repeated source snapshots without an HR result must not enter the costly link read.
    assert set(received_ids) == {change.source_event_id for change in changes}


def test_history_link_read_does_not_swallow_revoked_approval_scope(roster, monkeypatch):
    def denied(actor):
        raise PermissionDenied("approval access revoked")

    monkeypatch.setattr(approval_display, "_visible", denied)
    with pytest.raises(PermissionDenied, match="approval access revoked"):
        approval_display._entries(roster.actor, [])


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("read", ["page", "detail", "references"])
def test_approval_read_plans_do_not_compile_jit_functions(roster, kind, read):
    allow(roster)
    row = event(roster, approval_code=MAPPINGS[kind].approval_code)
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL jit = on")
        cursor.execute("SET LOCAL jit_above_cost = 0")
    inspected = []

    def inspect(execute, sql, params, many, context):
        if sql.startswith("SELECT") and '"integration_inbox_event"' in sql:
            # Inspect the actual emitted query under its actual connection settings.
            # Raw cursor avoids recursively invoking this observer; EXPLAIN does not execute it.
            with connection.connection.cursor() as cursor:
                cursor.execute("EXPLAIN (FORMAT JSON) " + sql, params)
                plan = cursor.fetchone()[0][0]
            inspected.append(plan)
            assert plan.get("JIT", {}).get("Functions", 0) == 0
        return execute(sql, params, many, context)

    with connection.execute_wrapper(inspect):
        if read == "page":
            result = services.approval_display_page(roster.actor, approval_type=kind)
            assert result["count"] == 1
        elif read == "detail":
            result = services.approval_display_detail(roster.actor, row.instance_code)
            assert result["latest_event_id"] == row.pk
        else:
            result = services.approval_display_references(roster.actor, [row.pk])
            assert result == {row.pk: row.instance_code}
    assert inspected
    assert jit_setting() == "on"


@pytest.mark.parametrize("original", ["on", "off"])
@pytest.mark.parametrize("failure", [None, "python", "database"])
def test_jit_scope_restores_callers_transaction_even_after_failed_reads(
    roster, monkeypatch, original, failure
):
    allow(roster)
    event(roster)
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('jit', %s, true)", [original])
        if failure:

            def fail(*args, **kwargs):
                if failure == "database":
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT 1 / 0")
                raise RuntimeError("read interrupted")

            monkeypatch.setattr(approval_display, "_entries", fail)
            error = DatabaseError if failure == "database" else RuntimeError
            with pytest.raises(error):
                services.approval_display_page(roster.actor)
        else:
            assert services.approval_display_page(roster.actor)["count"] == 1
        # The caller must retain both its setting and a usable outer transaction.
        assert jit_setting() == original
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            assert cursor.fetchone()[0] == 1


@pytest.mark.parametrize("kind", KINDS)
def test_one_aggregation_preserves_latest_instance_totals_before_pagination(roster, kind):
    allow(roster)
    grant_operation(roster.person, "hr.view_assignment_history")
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL jit = off")
    states = [None, "WAITING", "FAILED", "CONFLICT", "REVIEW_REQUIRED", "COMPENSATION_REQUIRED"]
    for index in range(12):
        for version in [100, 200, 300, 400]:
            row = event(
                roster,
                instance=f"performance-{index}",
                version=version,
                state=("APPROVED" if index % 2 == 0 else "PENDING")
                if version == 400
                else "CANCELED",
                approval_code=MAPPINGS[kind].approval_code,
            )
        if states[index % 6] == "CONFLICT":
            PersonnelChange.objects.create(
                person=roster.person, source_event=row, status="CONFLICT", change_type=kind
            )
        elif states[index % 6]:
            job_for(roster, row, state=states[index % 6])
    other_kind = next(value for value in KINDS if value != kind)
    event(roster, instance="other-type", approval_code=MAPPINGS[other_kind].approval_code)

    with CaptureQueriesContext(connection) as queries:
        result = services.approval_display_page(roster.actor, approval_type=kind, offset=2, limit=2)
    assert result["count"] == 12
    assert len(result["items"]) == 2
    assert result["summary"] == {
        "OBSERVED": 2,
        "WAITING": 2,
        "FAILED": 2,
        "CONFLICT": 2,
        "REVIEW_REQUIRED": 2,
        "COMPENSATION_REQUIRED": 2,
    }
    assert result["statistics"] == {
        "pending": 6,
        "approved": 6,
        "waiting": 2,
        "needs_attention": 8,
        "observed": 2,
    }
    aggregations = [
        query
        for query in queries
        if '"integration_inbox_event"' in query["sql"] and "COUNT(" in query["sql"].upper()
    ]
    assert len(aggregations) == 1
    filtered = services.approval_display_page(
        roster.actor, approval_type=kind, erp_status="WAITING"
    )
    assert filtered["count"] == 2
    assert filtered["summary"] == {"WAITING": 2}
    assert filtered["statistics"] == {
        "pending": 2,
        "approved": 0,
        "waiting": 2,
        "needs_attention": 0,
        "observed": 0,
    }


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("failure", [None, "python", "database"])
def test_autocommit_connection_remains_usable_for_the_next_read(roster, monkeypatch, failure):
    allow(roster)
    event(roster)
    assert connection.get_autocommit()
    original = jit_setting()
    raw_connection = connection.connection
    if failure:

        def fail(*args, **kwargs):
            if failure == "database":
                with connection.cursor() as cursor:
                    cursor.execute("SELECT 1 / 0")
            raise RuntimeError("read interrupted")

        with monkeypatch.context() as patched:
            patched.setattr(approval_display, "_entries", fail)
            with pytest.raises(DatabaseError if failure == "database" else RuntimeError):
                services.approval_display_page(roster.actor)
    else:
        assert services.approval_display_page(roster.actor)["count"] == 1
    assert connection.get_autocommit()
    assert jit_setting() == original
    assert services.approval_display_page(roster.actor)["count"] == 1
    assert connection.connection is raw_connection
    assert connection.get_autocommit()
    assert jit_setting() == original
