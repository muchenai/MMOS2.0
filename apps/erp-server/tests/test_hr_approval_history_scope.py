"""Approval history links retain source versions and intersect current read scopes."""

import pytest

from granular_helpers import grant_operation
from modules.hr.models import PersonnelChange
from modules.integration import services
from modules.integration.models import FeishuPersonMapping, FeishuSyncConfig
from test_hr_display import (
    BASE,
    allow,
    event,
    map_person,
    metadata_client,
    roster,  # noqa: F401 -- fixture
)
from test_sync_queries import sync_roster  # noqa: F401 -- fixture

pytestmark = pytest.mark.django_db


@pytest.fixture
def history_roster(request):
    return request.getfixturevalue("roster")


def _change(person, source_event, status="APPLIED"):
    return PersonnelChange.objects.create(
        person=person,
        source_event=source_event,
        change_type="RESIGNATION",
        status=status,
    )


def _hr_config(r, settings):
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "cli_hr_history_scope"
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    return FeishuSyncConfig.objects.create(
        app_id=settings.FEISHU_HR_APP_ID,
        tenant=r.tenant,
        company=r.company,
        read_enabled=True,
    )


def _single_entry(r):
    response = r.client.get(BASE)
    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 1
    return data["items"][0]


def test_latest_receipt_keeps_changes_from_multiple_older_versions(history_roster):
    r = history_roster
    allow(r)
    grant_operation(r.person, "hr.view_assignment_history")
    first = event(r, version=100)
    second = event(r, version=200)
    latest = event(r, version=300)
    applied = _change(r.person, first)
    corrected = _change(r.person, second, "COMPENSATION_REQUIRED")

    entry = _single_entry(r)
    assert entry["latest_event_id"] == latest.pk
    assert entry["personnel_change_ids"] == [applied.pk, corrected.pk]
    assert entry["erp_status"] == "COMPENSATION_REQUIRED"
    detail = r.client.get(f"{BASE}/synthetic-instance").json()
    assert detail["personnel_change_ids"] == [applied.pk, corrected.pk]
    assert [row["id"] for row in detail["timeline"]] == [first.pk, second.pk, latest.pk]


def test_app_cutover_preserves_old_and_new_source_links_for_same_instance(history_roster, settings):
    r = history_roster
    allow(r)
    grant_operation(r.person, "hr.view_assignment_history")
    original = event(r)
    original_change = _change(r.person, original)
    config = _hr_config(r, settings)
    recent = event(r, version=200, config=config, app_id=config.app_id)
    recent_change = _change(r.person, recent, "COMPENSATION_REQUIRED")
    latest = event(r, version=300, config=config, app_id=config.app_id)

    entry = _single_entry(r)
    assert entry["latest_event_id"] == latest.pk
    assert entry["personnel_change_ids"] == [original_change.pk, recent_change.pk]
    detail = r.client.get(f"{BASE}/synthetic-instance").json()
    assert detail["personnel_change_ids"] == [original_change.pk, recent_change.pk]
    assert {row["id"] for row in detail["timeline"]} == {original.pk, recent.pk, latest.pk}


def test_approval_reader_without_history_permission_gets_no_historical_links(history_roster):
    r = history_roster
    allow(r)
    original = event(r)
    _change(r.person, original)
    latest = event(r, version=200)

    entry = _single_entry(r)
    assert entry["latest_event_id"] == latest.pk
    assert entry["personnel_change_ids"] == []
    assert entry["erp_status"] == "OBSERVED"
    detail = r.client.get(f"{BASE}/synthetic-instance").json()
    assert detail["personnel_change_ids"] == []
    assert {row["id"] for row in detail["timeline"]} == {original.pk, latest.pk}


def test_history_scope_excludes_other_department_changes_from_visible_instance(history_roster):
    r = history_roster
    allow(r)
    grant_operation(r.person, "hr.view_assignment_history", "department")
    original = event(r)
    visible_change = _change(r.person, original)
    second = event(r, version=200)
    _change(r.outsider, second, "COMPENSATION_REQUIRED")
    event(r, version=300)

    entry = _single_entry(r)
    assert entry["personnel_change_ids"] == [visible_change.pk]
    assert entry["erp_status"] == "APPLIED"
    assert r.client.get(f"{BASE}/synthetic-instance").json()["personnel_change_ids"] == [
        visible_change.pk
    ]


def test_visible_new_app_subject_does_not_reveal_hidden_old_app_history(history_roster, settings):
    r = history_roster
    allow(r, "department", "all")
    grant_operation(r.person, "hr.view_assignment_history")
    original = event(r)
    map_person(r, r.outsider)
    services.enrich_approval_display(original.pk, client=metadata_client(settings))
    _change(r.outsider, original)
    config = _hr_config(r, settings)
    FeishuPersonMapping.objects.create(
        app_id=config.app_id,
        tenant=r.tenant,
        person=r.person,
        open_id="ou_visible",
        employee_no_snapshot=r.person.employee_no,
    )
    latest = event(r, version=200, config=config, app_id=config.app_id)
    services.enrich_approval_display(latest.pk, client=metadata_client(settings))

    entry = _single_entry(r)
    assert entry["latest_event_id"] == latest.pk
    assert entry["personnel_change_ids"] == []
    assert entry["erp_status"] == "OBSERVED"
    detail = r.client.get(f"{BASE}/synthetic-instance").json()
    assert detail["personnel_change_ids"] == []
    assert [row["id"] for row in detail["timeline"]] == [latest.pk]


def test_stale_subject_projection_hides_links_until_current_version_is_read(
    history_roster, settings
):
    r = history_roster
    allow(r, "department", "department")
    grant_operation(r.person, "hr.view_assignment_history", "department")
    original = event(r)
    change = _change(r.person, original)
    latest = event(r, version=200)
    map_person(r)
    services.enrich_approval_display(latest.pk, client=metadata_client(settings))
    assert _single_entry(r)["personnel_change_ids"] == [change.pk]

    r.config.version += 1
    r.config.save()
    assert r.client.get(BASE).json()["count"] == 0
    assert r.client.get(f"{BASE}/synthetic-instance").status_code == 404

    services.enrich_approval_display(latest.pk, client=metadata_client(settings))
    assert _single_entry(r)["personnel_change_ids"] == [change.pk]
    assert r.client.get(f"{BASE}/synthetic-instance").json()["personnel_change_ids"] == [change.pk]


def test_revoking_history_permission_removes_previously_visible_source_links(history_roster):
    r = history_roster
    allow(r)
    history = grant_operation(r.person, "hr.view_assignment_history")
    original = event(r)
    change = _change(r.person, original)
    event(r, version=200)
    assert _single_entry(r)["personnel_change_ids"] == [change.pk]

    history.delete()
    entry = _single_entry(r)
    assert entry["personnel_change_ids"] == []
    assert entry["erp_status"] == "OBSERVED"
    assert r.client.get(f"{BASE}/synthetic-instance").json()["personnel_change_ids"] == []
