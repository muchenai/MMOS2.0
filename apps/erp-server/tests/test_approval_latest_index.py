import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.integration.models import IntegrationInboxEvent
from modules.integration.use_cases.approval_display_access import display_events
from modules.integration.use_cases.approval_display_latest import latest_display_ids
from test_hr_display import event
from test_hr_display import roster as display_roster  # noqa: F401
from test_sync_queries import sync_roster  # noqa: F401

pytestmark = pytest.mark.django_db


def test_latest_instance_scan_uses_ordered_index(request, record_property):
    roster = request.getfixturevalue("display_roster")
    seed = event(roster)
    fields = {
        f.attname: getattr(seed, f.attname) for f in seed._meta.concrete_fields if not f.primary_key
    }
    fields.update(event_id=None, event_key=None)
    IntegrationInboxEvent.objects.bulk_create(
        [
            IntegrationInboxEvent(
                **(
                    fields
                    | {
                        "instance_code": f"perf-{i:03}",
                        "event_version": v,
                        "event_id": f"synthetic-{i}-{v}",
                    }
                )
            )
            for i in range(40)
            for v in range(1, 251)
        ],
        batch_size=1000,
    )
    query = (
        display_events()
        .order_by("tenant_id", "instance_code", "-event_version", "-pk")
        .distinct("tenant_id", "instance_code")
        .values_list("pk", flat=True)
    )
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE integration_inbox_event")
        cursor.execute("SET LOCAL jit=off")
    with CaptureQueriesContext(connection) as captured:
        ids = latest_display_ids()
    assert ids == list(query)
    assert len(ids) == 41
    assert len(captured) == 2
    with connection.cursor() as cursor:
        cursor.execute("EXPLAIN (ANALYZE, FORMAT JSON, TIMING OFF) " + captured[1]["sql"])
        plan = cursor.fetchone()[0][0]

    def nodes(node):
        yield node
        for child in node.get("Plans", []):
            yield from nodes(child)

    indexes = {n.get("Index Name") for n in nodes(plan["Plan"])}
    record_property("execution_ms", plan["Execution Time"])
    assert "inbox_approval_latest_idx" in indexes
    assert any(n["Node Type"] == "Recursive Union" for n in nodes(plan["Plan"]))
    assert not any("Sort" in n["Node Type"] and n["Actual Rows"] > 100 for n in nodes(plan["Plan"]))


def test_latest_instance_scan_includes_api_poll_records(request):
    roster = request.getfixturevalue("display_roster")
    row = event(roster)
    row.pk = None
    row.instance_code = "api-poll-instance"
    row.event_id = "api-poll-event"
    row.event_key = "api-poll-key"
    row.transport = "API_POLL"
    row.save(force_insert=True)

    assert row.pk in latest_display_ids()
