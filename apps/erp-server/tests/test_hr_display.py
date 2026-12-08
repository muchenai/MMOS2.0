"""Read-only HR projections enforce both grants before totals and pagination."""

import json
from contextlib import suppress
from datetime import datetime, timedelta

import httpx
import pytest
from django.utils import timezone

from granular_helpers import grant_operation
from modules.hr.models import PersonnelChange
from modules.iam.models import BusinessPermissionCutover
from modules.integration import services
from modules.integration.feishu.approval_client import FeishuApprovalClient
from modules.integration.feishu.approval_field_mapping import MAPPINGS
from modules.integration.models import FeishuPersonMapping, IntegrationInboxEvent
from test_sync_queries import sync_roster  # noqa: F401 -- fixture

pytestmark = pytest.mark.django_db
BASE = "/api/v1/integrations/feishu/approvals"
CODE = MAPPINGS["RESIGNATION"].approval_code


def test_hr_app_cutover_keeps_history_and_deduplicates_same_instance(roster, settings):
    from modules.integration.models import FeishuSyncConfig

    r = roster
    allow(r)
    original = event(r)
    historical = event(r, instance="old-only")
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "cli_hr_separate"
    new_config = FeishuSyncConfig.objects.create(
        app_id="cli_hr_separate",
        tenant=r.tenant,
        company=r.company,
        read_enabled=True,
    )
    recent = event(r, version=200, config=new_config, app_id=new_config.app_id)
    data = r.client.get(BASE).json()
    assert data["count"] == 2
    assert {row["latest_event_id"] for row in data["items"]} == {historical.pk, recent.pk}
    detail = r.client.get(f"{BASE}/synthetic-instance").json()
    assert {row["id"] for row in detail["timeline"]} == {original.pk, recent.pk}


def test_hr_app_cutover_keeps_legacy_personnel_change_status_in_list(roster, settings):
    from modules.integration.models import FeishuSyncConfig

    r = roster
    allow(r)
    grant_operation(r.person, "hr.view_assignment_history")
    original = event(r)
    PersonnelChange.objects.create(
        person=r.person, source_event=original, status="APPLIED", change_type="RESIGNATION"
    )
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "cli_hr_separate"
    target = FeishuSyncConfig.objects.create(
        app_id="cli_hr_separate",
        tenant=r.tenant,
        company=r.company,
        read_enabled=True,
    )
    event(r, version=200, config=target, app_id=target.app_id)
    result = r.client.get(BASE, {"erp_status": "APPLIED"}).json()
    assert result["count"] == 1
    assert result["items"][0]["erp_status"] == "APPLIED"
    assert r.client.get(f"{BASE}/synthetic-instance").json()["erp_status"] == "APPLIED"


@pytest.fixture
def roster(request, settings):
    r = request.getfixturevalue("sync_roster")
    settings.FEISHU_CLIENT_SECRET = "synthetic-secret"
    r.config.read_enabled = True
    r.config.save()
    return r


def event(r, *, instance="synthetic-instance", version=100, state="APPROVED", **overrides):
    values = dict(
        config=r.config,
        config_version=r.config.version,
        tenant=r.tenant,
        app_id=r.config.app_id,
        external_event_id=f"event-{instance}-{version}",
        event_id=f"event-{instance}-{version}",
        instance_code=instance,
        approval_code=CODE,
        approval_status=state,
        event_version=version,
        provider="FEISHU_APPROVAL_V1",
        transport="SDK_WEBSOCKET",
        status="OBSERVED",
        verified_at=timezone.now(),
        occurred_at=timezone.now(),
        payload_hash="a" * 64,
        correlation_key=instance,
    )
    values.update(overrides)
    return IntegrationInboxEvent.objects.create(**values)


def allow(r, approval_scope="all", people_scope="all"):
    grant_operation(r.person, "integration.view_approval_events", approval_scope)
    grant_operation(r.person, "hr.view_people", people_scope)


def metadata_client(settings, *, open_id="ou_visible", private="private-body", status="APPROVED"):
    def respond(request):
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic-token"})
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": dict(
                    instance_code="synthetic-instance",
                    approval_code=CODE,
                    status=status,
                    reverted=False,
                    open_id=open_id,
                    serial_number="202610130001",
                    form=json.dumps(
                        [
                            {
                                "id": "widget16510500562920001",
                                "type": "date",
                                "value": "2026-10-15T00:00:00+08:00",
                            },
                            {"id": "private-unmapped", "type": "input", "value": private},
                        ]
                    ),
                    comment_list=[{"comment": private}],
                ),
            },
        )

    return FeishuApprovalClient(httpx.MockTransport(respond))


def map_person(r, person=None, open_id="ou_visible"):
    p = person or r.person
    return FeishuPersonMapping.objects.create(
        app_id=r.config.app_id,
        tenant=r.tenant,
        person=p,
        open_id=open_id,
        employee_no_snapshot=p.employee_no,
    )


def test_observed_instances_aggregate_by_version_without_hr_execution(roster):
    r = roster
    allow(r)
    newest = event(r, version=200, state="CANCELED")
    event(r, version=100)
    response = r.client.get(BASE)
    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 1
    assert data["summary"] == {"OBSERVED": 1}
    assert data["items"][0]["latest_event_id"] == newest.pk
    assert data["items"][0]["feishu_status"] == "CANCELED"
    assert data["items"][0]["erp_status"] == "OBSERVED"
    assert data["items"][0]["metadata_status"] == "NOT_READ"
    detail = r.client.get(f"{BASE}/synthetic-instance").json()
    assert [row["event_version"] for row in detail["timeline"]] == [100, 200]
    assert detail["personnel_change_ids"] == []
    assert not PersonnelChange.objects.exists()


def test_department_intersection_hides_unmatched_and_other_people_before_count(roster, settings):
    r = roster
    allow(r, "all", "department")
    row = event(r)
    map_person(r)
    services.enrich_approval_display(row.pk, client=metadata_client(settings))
    event(r, instance="unmatched")
    assert r.client.get(BASE).json()["count"] == 1
    assert r.client.get(f"{BASE}/unmatched").status_code == 404
    assert r.client.get(BASE, {"q": "隐藏"}).json()["count"] == 0
    mapping = FeishuPersonMapping.objects.get(open_id="ou_visible")
    mapping.person = r.outsider
    mapping.employee_no_snapshot = r.outsider.employee_no
    mapping.version += 1
    mapping.save()
    assert r.client.get(BASE).json()["count"] == 0
    assert r.client.get(f"{BASE}/synthetic-instance").status_code == 404


def test_metadata_is_separate_safe_idempotent_and_never_uses_names(roster, settings):
    r = roster
    allow(r)
    row = event(r)
    original = {f.attname: getattr(row, f.attname) for f in row._meta.fields}
    services.enrich_approval_display(row.pk, client=metadata_client(settings))
    detail = r.client.get(f"{BASE}/synthetic-instance").json()
    assert detail["serial_number"] == "202610130001"
    assert detail["person_id"] is None
    assert datetime.fromisoformat(detail["effective_at"]) == datetime.fromisoformat(
        "2026-10-16T00:00:00+08:00"
    )
    assert "private-body" not in json.dumps(detail)
    row.refresh_from_db()
    assert {f.attname: getattr(row, f.attname) for f in row._meta.fields} == original
    from modules.integration.models import ApprovalDisplayMetadata, ApprovalEvidence

    services.enrich_approval_display(row.pk, client=metadata_client(settings))
    assert ApprovalDisplayMetadata.objects.count() == 1
    assert not ApprovalEvidence.objects.exists()
    assert not PersonnelChange.objects.exists()


@pytest.mark.parametrize("gate", ["grant", "hr", "legacy", "read", "app", "tenant"])
def test_missing_or_stale_authorization_never_exposes_approval(roster, settings, gate):
    r = roster
    event(r)
    if gate != "grant":
        grant_operation(r.person, "integration.view_approval_events")
    if gate != "hr":
        grant_operation(r.person, "hr.view_people")
    if gate == "legacy":
        BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    elif gate == "read":
        r.config.read_enabled = False
        r.config.save()
    elif gate == "app":
        IntegrationInboxEvent.objects.update(app_id="foreign")
    elif gate == "tenant":
        settings.FEISHU_ALLOWED_TENANT_KEYS = ["foreign"]
    response = r.client.get(BASE)
    assert response.status_code in {200, 401, 403}
    if response.status_code == 200:
        assert response.json()["count"] == 0
    assert r.client.get(f"{BASE}/synthetic-instance").status_code in {401, 403, 404}


def test_local_deny_masks_unmatched_and_revoked_grant_removes_cached_projection(roster, settings):
    r = roster
    allow(r)
    row = event(r)
    map_person(r)
    services.enrich_approval_display(row.pk, client=metadata_client(settings))
    event(r, instance="unmatched")
    deny = grant_operation(r.person, "integration.view_approval_events", "people", effect="deny")
    deny.people.add(r.outsider)
    assert r.client.get(BASE).json()["count"] == 1
    grant_operation(r.person, "hr.view_people", "all", effect="deny")
    assert r.client.get(BASE).status_code == 403


def test_hr_details_and_changes_read_structured_records_not_legacy_json(roster):
    r = roster
    grant_operation(r.person, "hr.view_people", "department")
    grant_operation(r.person, "hr.view_assignment_history", "department")
    assignment = r.person.assignments.get()
    change = PersonnelChange.objects.create(
        person=r.person,
        assignment=assignment,
        status="APPLIED",
        result_version=1,
        details={"before": {"name": "private-body"}},
    )
    PersonnelChange.objects.create(person=r.outsider, status="APPLIED")
    legacy = PersonnelChange.objects.create(details={"person_id": r.person.pk})
    response = r.client.get(f"/api/v1/hr/people/{r.person.pk}")
    assert response.status_code == 200
    assert response.json()["person_id"] == r.person.pk
    assert response.json()["assignment_status"] == "VALID"
    assert r.client.get(f"/api/v1/hr/people/{r.outsider.pk}").status_code == 404
    data = r.client.get("/api/v1/hr/personnel-changes").json()
    assert data["count"] == 1
    assert data["items"][0]["id"] == change.pk
    detail = r.client.get(f"/api/v1/hr/personnel-changes/{change.pk}").json()
    assert detail["after"]["department_id"] == r.person.organization_id
    assert "private-body" not in json.dumps(detail)
    assert r.client.get(f"/api/v1/hr/personnel-changes/{legacy.pk}").status_code == 404


def test_legacy_people_admin_can_read_list_but_not_new_detail(roster):
    from django.contrib.auth.models import Permission

    r = roster
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    r.actor.user_permissions.add(Permission.objects.get(codename="manage_people"))
    response = r.client.get("/api/v1/annotation-projects/capabilities")
    assert response.status_code == 200
    assert response.json()["permissions_mode"] == "LEGACY"
    assert response.json()["operations"]["hr.view_people"] is True
    assert r.client.get("/api/v1/hr/people").status_code == 200
    assert r.client.get(f"/api/v1/hr/people/{r.person.pk}").status_code == 403


@pytest.mark.parametrize(
    "params", [{"limit": 0}, {"offset": -1}, {"q": "x" * 129}, {"approval_type": "BOGUS"}]
)
def test_query_validation(roster, params):
    allow(roster)
    assert roster.client.get(BASE, params).status_code == 422


def test_summary_is_for_all_visible_instances_and_filters_are_after_latest_event(roster, settings):
    r = roster
    allow(r)
    event(r, version=100, state="PENDING")
    row = event(r, version=200, state="APPROVED")
    map_person(r)
    services.enrich_approval_display(row.pk, client=metadata_client(settings))
    event(r, instance="second", state="PENDING")
    data = r.client.get(BASE, {"limit": 1}).json()
    assert data["count"] == 2
    assert len(data["items"]) == 1
    assert data["statistics"] == {
        "pending": 1,
        "approved": 1,
        "waiting": 0,
        "needs_attention": 0,
        "observed": 2,
    }
    assert r.client.get(BASE, {"feishu_status": "PENDING"}).json()["count"] == 1
    assert r.client.get(BASE, {"person_id": r.person.pk}).json()["count"] == 1
    assert r.client.get(BASE, {"q": "202610130001"}).json()["count"] == 1


def test_enrichment_network_failures_are_bounded_and_redacted(roster):
    from modules.integration.feishu.approval_client import ApprovalReadError
    from modules.integration.models import ApprovalDisplayMetadata

    row = event(roster)
    calls = []

    class FailingClient:
        def fetch_display_metadata(self, instance, code):
            calls.append(instance)
            raise ApprovalReadError("private-upstream-body", retryable=True)

    for _ in range(6):
        with suppress(ApprovalReadError):
            services.enrich_approval_display(row.pk, client=FailingClient())
    projection = ApprovalDisplayMetadata.objects.get()
    assert projection.status == "FAILED"
    assert projection.attempt_count == 4
    assert len(calls) == 4
    assert projection.error_code == "approval_display_invalid"
    row.refresh_from_db()
    assert row.status == "OBSERVED"
    assert row.attempt_count == 0


def test_enrichment_rechecks_config_after_network_and_never_stores_a_stale_read(roster, settings):
    from modules.integration.models import ApprovalDisplayMetadata

    row = event(roster)
    real = metadata_client(settings)

    class ChangingClient:
        def fetch_display_metadata(self, instance, code):
            value = real.fetch_display_metadata(instance, code)
            roster.config.read_enabled = False
            roster.config.save()
            return value

    assert services.enrich_approval_display(row.pk, client=ChangingClient()) is None
    assert ApprovalDisplayMetadata.objects.get().serial_number is None


def test_metadata_adapter_drops_narratives_even_before_persistence(settings):
    settings.FEISHU_CLIENT_ID = "synthetic-app"
    settings.FEISHU_CLIENT_SECRET = "synthetic-secret"
    value = metadata_client(settings).fetch_display_metadata("synthetic-instance", CODE)
    assert "private-body" not in repr(value.instance.controls)
    assert value.serial_number == "202610130001"


def test_queue_is_bounded_and_only_current_accepted_instances_are_selected(
    roster, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration.tasks import enrich_approval_display_task

    selected = []
    monkeypatch.setattr(enrich_approval_display_task, "delay", selected.append)
    rows = [event(roster, instance=f"bounded-{i}") for i in range(4)]
    event(roster, instance="foreign", app_id="other-app")
    with django_capture_on_commit_callbacks(execute=True):
        assert services.queue_approval_display_reads(limit=2) == 2
    assert set(selected) <= {r.pk for r in rows}
    assert len(set(selected)) == 2


@pytest.mark.parametrize("scope", ["department", "department_tree", "departments", "people"])
def test_approval_object_scopes_are_not_expanded_to_all(roster, settings, scope):
    r = roster
    grant = grant_operation(r.person, "integration.view_approval_events", scope)
    if scope == "departments":
        grant.departments.add(r.person.organization)
    if scope == "people":
        grant.people.add(r.person)
    grant_operation(r.person, "hr.view_people")
    row = event(r)
    map_person(r)
    services.enrich_approval_display(row.pk, client=metadata_client(settings))
    event(r, instance="unmatched")
    assert r.client.get(BASE).json()["count"] == 1


def test_changes_require_history_scope_and_support_person_filter(roster):
    r = roster
    grant_operation(r.person, "hr.view_people")
    assert r.client.get("/api/v1/hr/personnel-changes").status_code == 403
    grant_operation(r.person, "hr.view_assignment_history")
    change = PersonnelChange.objects.create(
        person=r.person, assignment=r.person.assignments.get(), result_version=1, status="APPLIED"
    )
    PersonnelChange.objects.create(
        person=r.outsider,
        assignment=r.outsider.assignments.get(),
        result_version=1,
        status="APPLIED",
    )
    data = r.client.get("/api/v1/hr/personnel-changes", {"person_id": r.person.pk}).json()
    assert data["count"] == 1
    assert data["items"][0]["id"] == change.pk


def test_new_current_config_can_rebuild_display_projection_without_rewriting_event(
    roster, settings
):
    from modules.integration.models import ApprovalDisplayMetadata

    first = event(roster)
    services.enrich_approval_display(first.pk, client=metadata_client(settings))
    roster.config.version += 1
    roster.config.save()
    second = event(roster, version=200)
    services.enrich_approval_display(second.pk, client=metadata_client(settings))
    assert ApprovalDisplayMetadata.objects.get().config_version == roster.config.version
    first.refresh_from_db()
    assert first.config_version == 1


def test_duplicate_enrichment_during_network_read_is_inert(roster, settings):
    row = event(roster)
    real = metadata_client(settings)

    class ReentrantClient:
        def fetch_display_metadata(self, instance, code):
            assert services.enrich_approval_display(row.pk, client=real) is None
            return real.fetch_display_metadata(instance, code)

    assert services.enrich_approval_display(row.pk, client=ReentrantClient()) is not None


def test_lifecycle_summary_uses_its_own_structured_assignment_and_statuses(roster):
    from modules.hr.models import PersonLifecycleHistory

    r = roster
    grant_operation(r.person, "hr.view_people")
    grant_operation(r.person, "hr.view_assignment_history")
    change = PersonnelChange.objects.create(
        person=r.person,
        assignment=r.person.assignments.get(),
        change_type="RESIGNATION",
        status="APPLIED",
    )
    PersonLifecycleHistory.objects.create(
        person=r.person,
        change=change,
        before_employment_status="EMPLOYED",
        after_employment_status="LEFT",
    )
    detail = r.client.get(f"/api/v1/hr/personnel-changes/{change.pk}").json()
    assert detail["before"]["department_id"] == r.person.organization_id
    assert detail["before"]["employment_status"] == "EMPLOYED"
    assert detail["after"]["employment_status"] == "LEFT"


def test_new_event_requires_fresh_subject_projection_and_is_queued_for_read(
    roster, settings, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration.tasks import enrich_approval_display_task

    r = roster
    allow(r, "department", "department")
    first = event(r)
    map_person(r)
    services.enrich_approval_display(first.pk, client=metadata_client(settings))
    assert r.client.get(BASE).json()["count"] == 1
    second = event(r, version=200, state="PENDING")
    assert r.client.get(BASE).json()["count"] == 0
    selected = []
    monkeypatch.setattr(enrich_approval_display_task, "delay", selected.append)
    with django_capture_on_commit_callbacks(execute=True):
        assert services.queue_approval_display_reads() == 1
    assert selected == [second.pk]
    services.enrich_approval_display(second.pk, client=metadata_client(settings, status="PENDING"))
    data = r.client.get(BASE).json()
    assert data["count"] == 1
    assert data["items"][0]["latest_event_id"] == second.pk


def test_late_read_cannot_overwrite_new_event_subject_or_reveal_old_scope(roster, settings):
    from modules.integration.models import ApprovalDisplayMetadata

    r = roster
    allow(r, "department", "department")
    first = event(r)
    map_person(r)
    map_person(r, r.outsider, "ou_hidden")
    real = metadata_client(settings)
    new_rows = []

    class RacingClient:
        def fetch_display_metadata(self, instance, code):
            old = real.fetch_display_metadata(instance, code)
            new_rows.append(event(r, version=200))
            return old

    assert services.enrich_approval_display(first.pk, client=RacingClient()) is None
    assert r.client.get(BASE).json()["count"] == 0
    assert (
        services.enrich_approval_display(
            new_rows[0].pk, client=metadata_client(settings, open_id="ou_hidden")
        )
        is not None
    )
    projection = ApprovalDisplayMetadata.objects.get()
    assert projection.source_event_id == new_rows[0].pk
    assert projection.person_mapping.person_id == r.outsider.pk
    assert services.enrich_approval_display(first.pk, client=real) is None
    projection.refresh_from_db()
    assert projection.source_event_id == new_rows[0].pk
    assert r.client.get(BASE).json()["count"] == 0


def test_config_only_version_change_retains_receipts_and_links_but_invalidates_metadata(
    roster, settings, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration.tasks import enrich_approval_display_task

    r = roster
    allow(r)
    first = event(r)
    map_person(r)
    services.enrich_approval_display(first.pk, client=metadata_client(settings))
    r.config.version += 1
    r.config.save()
    data = r.client.get(BASE).json()
    assert data["count"] == 1
    assert data["items"][0]["metadata_status"] == "NOT_READ"
    assert data["items"][0]["person_id"] is None
    assert services.approval_display_references(r.actor, [first.pk]) == {
        first.pk: "synthetic-instance"
    }
    detail = r.client.get(f"{BASE}/synthetic-instance").json()
    assert [item["id"] for item in detail["timeline"]] == [first.pk]
    queued = []
    monkeypatch.setattr(enrich_approval_display_task, "delay", queued.append)
    with django_capture_on_commit_callbacks(execute=True):
        assert services.queue_approval_display_reads() == 1
    assert queued == [first.pk]
    services.enrich_approval_display(first.pk, client=metadata_client(settings))
    assert r.client.get(BASE).json()["items"][0]["person_id"] == r.person.pk
    second = event(r, version=200)
    detail = r.client.get(f"{BASE}/synthetic-instance").json()
    assert [item["id"] for item in detail["timeline"]] == [first.pk, second.pk]
    first.refresh_from_db()
    assert first.config_version == 1


def test_config_only_version_change_cannot_reuse_stale_department_binding(roster, settings):
    r = roster
    allow(r, "department", "department")
    first = event(r)
    map_person(r)
    services.enrich_approval_display(first.pk, client=metadata_client(settings))
    r.config.version += 1
    r.config.save()
    assert r.client.get(BASE).json()["count"] == 0
    services.enrich_approval_display(first.pk, client=metadata_client(settings))
    assert r.client.get(BASE).json()["count"] == 1


def transfer_metadata_client():
    mapping = MAPPINGS["POSITION_TRANSFER"]

    def respond(request):
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic-token"})
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": dict(
                    instance_code="synthetic-instance",
                    approval_code=mapping.approval_code,
                    status="APPROVED",
                    reverted=False,
                    open_id="ou_initiator",
                    serial_number="202610130002",
                    form=json.dumps(
                        [
                            {
                                "id": mapping.subject_widget_id,
                                "type": "contact",
                                "open_ids": ["ou_visible"],
                                "value": [],
                            },
                            {
                                "id": mapping.fields["department"],
                                "type": "input",
                                "value": "confirmed-option",
                            },
                            {
                                "id": mapping.fields["effective_date"],
                                "type": "date",
                                "value": "2026-10-15T00:00:00+08:00",
                            },
                            {
                                "id": "private-unmapped",
                                "type": "input",
                                "value": "private-transfer-body",
                            },
                        ]
                    ),
                ),
            },
        )

    return FeishuApprovalClient(httpx.MockTransport(respond))


@pytest.mark.parametrize("initial_target", ["MISSING", "A"])
def test_transfer_targets_are_automatically_refreshed_after_mapping_add_or_correction(
    roster, initial_target, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration.models import ApprovalDisplayMetadata
    from modules.integration.tasks import enrich_approval_display_task

    r = roster
    allow(r)
    for permission in [
        "integration.view_sync",
        "integration.manage_mapping",
        "organization.view_departments",
        "organization.edit_department",
    ]:
        grant_operation(r.person, permission)

    def save_target(target, expected=None):
        return services.save_approval_target_mapping(
            r.actor,
            r.config.pk,
            "departments",
            dict(
                config_version=r.config.version,
                external_value="confirmed-option",
                target_id=target.pk,
                target_version=target.version,
                expected_version=expected,
            ),
        )

    existing = save_target(r.person.organization) if initial_target == "A" else None
    first = event(r, approval_code=MAPPINGS["POSITION_TRANSFER"].approval_code)
    map_person(r)
    services.enrich_approval_display(first.pk, client=transfer_metadata_client())
    detail = r.client.get(f"{BASE}/synthetic-instance").json()
    assert detail["target"]["department_id"] == (r.person.organization_id if existing else None)
    save_target(r.other, expected=existing["version"] if existing else None)
    r.config.refresh_from_db()
    assert r.config.version == 1
    read_at = ApprovalDisplayMetadata.objects.get().read_at
    monkeypatch.setattr(timezone, "now", lambda: read_at + timedelta(minutes=5, seconds=1))
    queued = []
    monkeypatch.setattr(enrich_approval_display_task, "delay", queued.append)
    with django_capture_on_commit_callbacks(execute=True):
        assert services.queue_approval_display_reads() == 1
    assert queued == [first.pk]
    services.enrich_approval_display(first.pk, client=transfer_metadata_client())
    detail = r.client.get(f"{BASE}/synthetic-instance").json()
    assert detail["target"]["department_id"] == r.other.pk
    assert detail["target"]["department_name"] == "隐藏部门"
    assert "private-transfer-body" not in json.dumps(detail)
    assert detail["erp_status"] == "OBSERVED"
    assert not PersonnelChange.objects.exists()


def test_received_date_filter_uses_inclusive_business_days_for_rows_and_statistics(roster):
    r = roster
    allow(r)
    for index, stamp in enumerate(
        [
            "2026-10-12T23:59:59.999999+08:00",
            "2026-10-13T00:00:00+08:00",
            "2026-10-13T23:59:59.999999+08:00",
            "2026-10-14T00:00:00+08:00",
        ]
    ):
        row = event(r, instance=f"boundary-{index}")
        IntegrationInboxEvent.objects.filter(pk=row.pk).update(
            created_at=datetime.fromisoformat(stamp)
        )
    data = r.client.get(
        BASE, {"received_from": "2026-10-13", "received_to": "2026-10-13", "limit": 1}
    ).json()
    assert data["count"] == 2
    assert len(data["items"]) == 1
    assert data["summary"] == {"OBSERVED": 2}
    assert data["statistics"]["approved"] == 2
    assert data["statistics"]["observed"] == 2
    assert r.client.get(BASE, {"received_from": "2026-10-14"}).json()["count"] == 1
    assert r.client.get(BASE, {"received_to": "2026-10-12"}).json()["count"] == 1


def test_received_date_query_rejects_reversed_bounds(roster):
    allow(roster)
    assert (
        roster.client.get(
            BASE, {"received_from": "2026-10-14", "received_to": "2026-10-13"}
        ).status_code
        == 422
    )


class FormDetailClient:
    """测试替身：直接给出读取器归一后的请假/加班明细。"""

    def __init__(
        self,
        instance,
        approval_code,
        fields,
        *,
        controls=(),
        status="APPROVED",
        open_id="ou_visible",
    ):
        from modules.integration.feishu.approval_client import (
            ApprovalDisplayDetail,
            ApprovalInstanceDetail,
        )

        self.payload = ApprovalDisplayDetail(
            ApprovalInstanceDetail(
                instance_code=instance,
                approval_code=approval_code,
                status=status,
                reverted=False,
                initiator_open_id=open_id,
                controls=tuple(controls),
            ),
            "202611230041",
            fields,
        )

    def fetch_display_metadata(self, instance_code, approval_code):
        return self.payload


def test_leave_detail_is_read_only_and_reaches_the_person_approval_list(roster, settings):
    from modules.integration.feishu.attendance_forms import LEAVE_CODE
    from modules.integration.models import ApprovalDisplayMetadata

    r = roster
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = r.config.app_id
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    allow(r)
    row = event(r, instance="leave-1", approval_code=LEAVE_CODE)
    map_person(r)
    services.enrich_approval_display(
        row.pk,
        client=FormDetailClient(
            "leave-1",
            LEAVE_CODE,
            {
                "leave_type": "事假",
                "start_at": "2026-11-20T10:00:00+08:00",
                "end_at": "2026-11-20T19:00:00+08:00",
                "duration": "8",
                "duration_unit": "HOUR",
                "reason": "家中有事",
            },
        ),
    )
    projection = ApprovalDisplayMetadata.objects.get()
    assert projection.outing_fields["feishu_status"] == "APPROVED"
    assert projection.effective_at is None
    detail = r.client.get(f"{BASE}/leave-1").json()
    assert detail["form_detail"] == {
        "leave_type": "事假",
        "start_at": "2026-11-20T10:00:00+08:00",
        "end_at": "2026-11-20T19:00:00+08:00",
        "duration": "8",
        "duration_unit": "HOUR",
        "reason": "家中有事",
    }
    assert detail["person_id"] == r.person.pk
    assert detail["read_only"] is True and detail["execution_job_id"] is None
    assert (
        r.client.get(BASE, {"person_id": r.person.pk, "approval_type": "LEAVE"}).json()["count"]
        == 1
    )
    assert (
        r.client.get(BASE, {"person_id": r.person.pk, "approval_type": "OVERTIME"}).json()["count"]
        == 0
    )
    assert not PersonnelChange.objects.exists()


def test_overtime_without_a_worker_widget_belongs_to_the_initiator(roster, settings):
    from modules.integration.feishu.attendance_forms import OVERTIME_CODE

    r = roster
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = r.config.app_id
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    allow(r)
    row = event(r, instance="overtime-1", approval_code=OVERTIME_CODE)
    map_person(r)
    services.enrich_approval_display(
        row.pk,
        client=FormDetailClient(
            "overtime-1",
            OVERTIME_CODE,
            {"overtime_type": "工作日加班", "duration": "2", "duration_unit": "HOUR"},
        ),
    )
    detail = r.client.get(f"{BASE}/overtime-1").json()
    # 「加班人」非必填：控件为空时按发起人归属，才看得到本人的加班记录。
    assert detail["person_id"] == r.person.pk
    assert detail["form_detail"]["duration"] == "2"


def test_overtime_uses_the_declared_worker_contact_when_present(roster, settings):
    from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS

    r = roster
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = r.config.app_id
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    allow(r)
    map_person(r)
    code = DISPLAY_MAPPINGS["OVERTIME"].approval_code
    row = event(r, instance="overtime-2", approval_code=code)
    worker = {
        "id": "widgetWorkGroup",
        "type": "workGroup",
        "value": [
            {
                "id": "widgetWorkGroupOvertimeWorkers",
                "type": "contact",
                "value": ["合成员工"],
                "open_ids": ["ou_visible"],
            }
        ],
    }
    services.enrich_approval_display(
        row.pk,
        client=FormDetailClient(
            "overtime-2", code, {"overtime_type": "工作日加班"}, controls=(worker,)
        ),
    )
    assert r.client.get(f"{BASE}/overtime-2").json()["person_id"] == r.person.pk


def test_failed_detail_read_hides_form_fields_without_blocking_the_record(roster, settings):
    from modules.integration.feishu.attendance_forms import LEAVE_CODE

    r = roster
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = r.config.app_id
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    allow(r)
    row = event(r, instance="leave-2", approval_code=LEAVE_CODE)
    map_person(r)
    # 组控件形态不符时读取器返回 None，记录仍按「谁、何时、什么状态」留档。
    services.enrich_approval_display(row.pk, client=FormDetailClient("leave-2", LEAVE_CODE, {}))
    detail = r.client.get(f"{BASE}/leave-2").json()
    assert detail["metadata_status"] == "READ"
    assert detail["form_detail"] is None


def test_repeated_capped_scans_refresh_every_expired_instance_and_prioritize_new_unread(
    roster, monkeypatch, django_capture_on_commit_callbacks
):
    """Real SQL scan of 121 expired transfers over two hours; successful worker timestamps
    are advanced at the external delivery boundary, never by mocking the eligibility query.
    """
    from collections import Counter

    from modules.integration.models import ApprovalDisplayMetadata, ApprovalEvidence
    from modules.integration.tasks import enrich_approval_display_task

    r = roster
    start = timezone.now()
    clock = [start]
    monkeypatch.setattr(timezone, "now", lambda: clock[0])
    mapping = map_person(r)
    rows = [
        event(
            r,
            instance=f"fair-transfer-{index:03d}",
            approval_code=MAPPINGS["POSITION_TRANSFER"].approval_code,
        )
        for index in range(121)
    ]
    ApprovalDisplayMetadata.objects.bulk_create(
        [
            ApprovalDisplayMetadata(
                config=r.config,
                config_version=r.config.version,
                instance_code=row.instance_code,
                approval_code=row.approval_code,
                source_event=row,
                source_event_version=row.event_version,
                person_mapping=mapping,
                mapping_version=mapping.version,
                status="READ",
                read_at=start - timedelta(minutes=10),
            )
            for row in rows
        ]
    )
    original_receipts = list(IntegrationInboxEvent.objects.order_by("pk").values())
    batches, queued, refreshes = [], [], Counter()
    monkeypatch.setattr(enrich_approval_display_task, "delay", queued.append)
    new_row = None
    for tick in range(120):
        clock[0] = start + timedelta(seconds=60 * tick)
        if tick == 6:
            new_row = event(
                r,
                instance="later-unread-transfer",
                approval_code=MAPPINGS["POSITION_TRANSFER"].approval_code,
            )
        queued.clear()
        with django_capture_on_commit_callbacks(execute=True):
            result = services.queue_approval_display_reads()
        assert result == len(queued)
        assert len(queued) <= 50
        assert len(set(queued)) == len(queued)
        batches.append(list(queued))
        refreshes.update(queued)
        if new_row and new_row.pk in queued:
            ApprovalDisplayMetadata.objects.get_or_create(
                config=r.config,
                instance_code=new_row.instance_code,
                defaults=dict(
                    config_version=r.config.version,
                    approval_code=new_row.approval_code,
                    source_event=new_row,
                    source_event_version=new_row.event_version,
                    person_mapping=mapping,
                    mapping_version=mapping.version,
                    status="READ",
                ),
            )
        # A completed background read has precisely this scheduler-visible state.
        ApprovalDisplayMetadata.objects.filter(source_event_id__in=queued).update(
            status="READ", read_at=clock[0] + timedelta(seconds=1)
        )
    assert refreshes[rows[-1].pk] >= 2
    assert set(row.pk for row in rows) <= refreshes.keys()
    assert min(refreshes[row.pk] for row in rows) >= 2
    assert new_row.pk in batches[6]
    assert set(refreshes) == {row.pk for row in rows} | {new_row.pk}
    assert (
        list(
            IntegrationInboxEvent.objects.filter(pk__in=[r["id"] for r in original_receipts])
            .order_by("pk")
            .values()
        )
        == original_receipts
    )
    assert not PersonnelChange.objects.exists()
    assert not ApprovalEvidence.objects.exists()


def test_form_kind_options_and_filtering_respect_scope(roster, settings):
    from modules.hr.models import EmploymentAssignment, Person
    from modules.integration.models import ApprovalDisplayMetadata, FeishuPersonMapping
    from modules.organization.models import Organization, Position

    r = roster
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = r.config.app_id
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    allow(r, approval_scope="department", people_scope="department")
    mapping = map_person(r)

    other_dept = Organization.objects.create(
        organization_code="OTHER-DEPT",
        organization_name="其他部门",
        organization_type="DEPARTMENT",
        company=r.company,
        parent=r.company,
    )
    other_pos = Position.objects.create(
        position_code="OTHER-POS",
        position_name="其他岗位",
        company=r.company,
        department=other_dept,
    )
    outsider = Person.objects.create(
        employee_no="OUT-1",
        name="跨部门员工",
        company=r.company,
        person_type="INTERNAL",
    )
    EmploymentAssignment.objects.create(
        person=outsider,
        company=r.company,
        organization=other_dept,
        position=other_pos,
        is_primary=True,
        status="ACTIVE",
        effective_from=timezone.localdate() - timedelta(days=10),
    )
    outsider_mapping = FeishuPersonMapping.objects.create(
        app_id=r.config.app_id,
        tenant=r.tenant,
        person=outsider,
        employee_no_snapshot=outsider.employee_no,
        open_id="ou_outsider",
        user_id="u_outsider",
    )

    leave_code = MAPPINGS["LEAVE"].approval_code if "LEAVE" in MAPPINGS else None
    from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS

    leave_code = leave_code or DISPLAY_MAPPINGS["LEAVE"].approval_code
    personal_code = DISPLAY_MAPPINGS["PERSONAL_INFO_CHANGE"].approval_code

    e1 = event(r, instance="leave-personal-1", approval_code=leave_code)
    e2 = event(r, instance="leave-annual-1", approval_code=leave_code)
    e3 = event(r, instance="leave-hidden-1", approval_code=leave_code)
    e4 = event(r, instance="info-1", approval_code=personal_code)

    ApprovalDisplayMetadata.objects.create(
        config=r.config,
        config_version=r.config.version,
        instance_code=e1.instance_code,
        approval_code=leave_code,
        source_event=e1,
        source_event_version=e1.event_version,
        person_mapping=mapping,
        mapping_version=mapping.version,
        status="READ",
        outing_fields={"leave_type": "事假", "duration": "4"},
    )
    ApprovalDisplayMetadata.objects.create(
        config=r.config,
        config_version=r.config.version,
        instance_code=e2.instance_code,
        approval_code=leave_code,
        source_event=e2,
        source_event_version=e2.event_version,
        person_mapping=mapping,
        mapping_version=mapping.version,
        status="READ",
        outing_fields={"leave_type": "年假", "duration": "8"},
    )
    ApprovalDisplayMetadata.objects.create(
        config=r.config,
        config_version=r.config.version,
        instance_code=e3.instance_code,
        approval_code=leave_code,
        source_event=e3,
        source_event_version=e3.event_version,
        person_mapping=outsider_mapping,
        mapping_version=outsider_mapping.version,
        status="READ",
        outing_fields={"leave_type": "哺乳假", "duration": "1"},
    )
    ApprovalDisplayMetadata.objects.create(
        config=r.config,
        config_version=r.config.version,
        instance_code=e4.instance_code,
        approval_code=personal_code,
        source_event=e4,
        source_event_version=e4.event_version,
        person_mapping=mapping,
        mapping_version=mapping.version,
        status="READ",
        outing_fields={"change_types": "毕业院校、银行卡", "bank_name": "招商银行"},
    )

    page = r.client.get(BASE, {"approval_type": "LEAVE", "form_kind": "事假"}).json()
    assert page["form_kind_options"] == ["事假", "年假"]
    assert [row["instance_code"] for row in page["items"]] == ["leave-personal-1"]

    personal = r.client.get(
        BASE, {"approval_type": "PERSONAL_INFO_CHANGE", "form_kind": "银行卡"}
    ).json()
    assert personal["form_kind_options"] == ["毕业院校", "银行卡"]
    assert [row["instance_code"] for row in personal["items"]] == ["info-1"]
