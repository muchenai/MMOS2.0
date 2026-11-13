"""Approval reads avoid repeated history work while retaining current scoped proofs."""

import json

import pytest
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, connection, transaction
from django.test.utils import CaptureQueriesContext

from granular_helpers import grant_operation
from modules.hr.models import PersonnelChange
from modules.integration import services
from modules.integration.feishu.approval_field_mapping import MAPPINGS
from modules.integration.models import FeishuPersonMapping, FeishuSyncConfig
from modules.integration.use_cases import approval_display
from modules.integration.use_cases.approval_display_access import display_events
from test_hr_display import allow, event, map_person, metadata_client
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


def test_current_config_receipt_lookup_does_not_sort_its_entire_history(roster):
    for version in range(1, 257):
        latest = event(roster, version=version)
    query = (
        display_events()
        .filter(
            config_id=roster.config.pk,
            instance_code=latest.instance_code,
        )
        .order_by("-event_version", "-pk")[:1]
    )
    assert list(query.values_list("pk", flat=True)) == [latest.pk]
    plan = json.loads(query.explain(format="JSON"))[0]["Plan"]

    def nodes(node):
        yield node
        for child in node.get("Plans", []):
            yield from nodes(child)

    assert not any(node["Node Type"] in {"Sort", "Incremental Sort"} for node in nodes(plan))


@pytest.mark.parametrize("size", [1, 5, 20])
def test_page_resolves_latest_history_once_and_keeps_query_cost_bounded(roster, size):
    # A page must not repeat the all-history DISTINCT scan for its count and rows,
    # or repeat permission reads for each use of the same current visibility.
    roster.actor.is_superuser = True
    roster.actor.save(update_fields=["is_superuser"])
    expected = []
    for index in range(size):
        for version in range(1, 21):
            row = event(roster, instance=f"bounded-{index}", version=version)
        expected.append(row.pk)
        job_for(roster, row, state="WAITING")
        PersonnelChange.objects.create(
            person=roster.person,
            source_event=row,
            change_type="RESIGNATION",
            status="APPLIED",
        )

    with CaptureQueriesContext(connection) as queries:
        result = services.approval_display_page(roster.actor, limit=size)

    assert result["count"] == size
    assert result["summary"] == {"WAITING": size}
    assert {item["latest_event_id"] for item in result["items"]} == set(expected)
    assert all(len(item["personnel_change_ids"]) == 1 for item in result["items"])
    latest_scans = sum(query["sql"].count("WITH RECURSIVE latest_receipts") for query in queries)
    assert latest_scans == 1
    assert len(queries) <= 36


@pytest.mark.parametrize("cutover", [False, True])
def test_new_receipt_during_page_read_cannot_reuse_old_person_proof(roster, settings, cutover):
    allow(roster, "department", "department")
    old = event(roster)
    map_person(roster)
    services.enrich_approval_display(old.pk, client=metadata_client(settings))
    config = roster.config
    if cutover:
        settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
        settings.FEISHU_HR_APP_ID = "cli_hr_concurrent"
        config = FeishuSyncConfig.objects.create(
            app_id=settings.FEISHU_HR_APP_ID,
            tenant=roster.tenant,
            company=roster.company,
            read_enabled=True,
        )
    inserted = False

    def insert_after_latest_scan(execute, sql, params, many, context):
        nonlocal inserted
        result = execute(sql, params, many, context)
        if "WITH RECURSIVE latest_receipts" in sql and not inserted:
            inserted = True
            # The new receipt has not been enriched yet: the old metadata remains
            # readable only if the query incorrectly assumes its event is latest.
            event(roster, version=200, config=config, app_id=config.app_id)
        return result

    with connection.execute_wrapper(insert_after_latest_scan):
        result = services.approval_display_page(roster.actor)
    assert inserted
    assert result["count"] == 0
    assert result["items"] == []


def test_page_rechecks_historical_subject_proof_before_erp_status(roster, settings, monkeypatch):
    allow(roster, "department", "department")
    grant_operation(roster.person, "hr.view_assignment_history", "department")
    old = event(roster)
    map_person(roster)
    services.enrich_approval_display(old.pk, client=metadata_client(settings))
    PersonnelChange.objects.create(
        person=roster.person, source_event=old, change_type="RESIGNATION", status="APPLIED"
    )
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "cli_hr_concurrent_history"
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    config = FeishuSyncConfig.objects.create(
        app_id=settings.FEISHU_HR_APP_ID,
        tenant=roster.tenant,
        company=roster.company,
        read_enabled=True,
    )
    FeishuPersonMapping.objects.create(
        app_id=config.app_id,
        tenant=roster.tenant,
        person=roster.person,
        open_id="ou_visible",
        employee_no_snapshot=roster.person.employee_no,
    )
    latest = event(roster, version=300, config=config, app_id=config.app_id)
    services.enrich_approval_display(latest.pk, client=metadata_client(settings))
    original = approval_display._changes

    def insert_after_source_read(actor, visible):
        changes = original(actor, visible)
        # This invalidates only the legacy app's subject proof. The globally
        # latest receipt in the new app remains visible to this department.
        event(roster, version=200)
        return changes

    monkeypatch.setattr(approval_display, "_changes", insert_after_source_read)
    result = services.approval_display_page(roster.actor)
    assert result["count"] == 1
    assert result["summary"] == {"OBSERVED": 1}
    assert result["items"][0]["latest_event_id"] == latest.pk
    assert result["items"][0]["personnel_change_ids"] == []
    assert result["items"][0]["erp_status"] == "OBSERVED"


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


def test_full_scope_count_avoids_repeated_subject_proof_subqueries(roster):
    roster.actor.is_superuser = True
    roster.actor.save(update_fields=["is_superuser"])
    event(roster)
    with CaptureQueriesContext(connection) as queries:
        count = approval_display._visible(roster.actor).count()
    assert count == 1
    count_query = next(q["sql"] for q in queries if "COUNT(*)" in q["sql"])
    assert "feishu_approval_evidence" not in count_query
    assert "feishu_person_mapping" not in count_query


@pytest.mark.parametrize("offset", [0, 99])
def test_page_materializes_eligible_rows_once(roster, offset):
    allow(roster)
    event(roster)
    with CaptureQueriesContext(connection) as queries:
        result = services.approval_display_page(roster.actor, offset=offset, limit=1)
    assert result["count"] == 1
    assert len(result["items"]) == (1 if offset == 0 else 0)
    materialized = [q["sql"] for q in queries if "AS MATERIALIZED" in q["sql"]]
    assert len(materialized) == 1
