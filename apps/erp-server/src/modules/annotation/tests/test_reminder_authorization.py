import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError
from ninja.testing import TestClient
from tests.granular_helpers import attach_company_fixture, create_ready_actor, grant_operation

from modules.annotation import services
from modules.annotation.models import Project, ProjectOutputSyncJob, ReminderIncident, ReminderRead
from modules.annotation.reminder_api import router
from modules.iam.finance_field_catalog import FINANCE_FIELDS
from modules.iam.models import BusinessPermissionCutover


def incident(f, settings):
    settings.OUTPUT_RUNTIME_MONITORING_ENABLED = False
    job = f.job()
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
        status="FAILED", finished_at=timezone.now(), error_code="source_permission_denied"
    )
    services.reconcile_reminders()
    return services.reminder_list(f.actor)["items"][0]


def test_http_contract_list_count_read_and_query_validation(sync_fixture, settings):
    row = incident(sync_fixture, settings)
    client = TestClient(router)
    actor = sync_fixture.actor
    response = client.get("/reminders?status=open&limit=20&offset=0", auth=actor)
    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["id"] == row["id"]
    assert item["resolved_at"] is None
    assert item["target_url"].startswith("/outputs/")
    assert client.get("/reminders/unread-count", auth=actor).json() == {"unread_count": 1}
    assert client.post(f"/reminders/{row['id']}/read", auth=actor).json() == {"ok": True}
    assert client.get("/reminders/unread-count", auth=actor).json() == {"unread_count": 0}
    assert client.get("/reminders?status=open", auth=actor).json()["count"] == 1
    assert client.get("/reminders?status=invalid", auth=actor).status_code == 422


@pytest.mark.parametrize("field", ["is_active", "is_integration_principal"])
def test_stale_authenticated_user_is_rechecked(sync_fixture, settings, field):
    row = incident(sync_fixture, settings)
    actor = sync_fixture.actor
    changes = {field: field != "is_active"}
    if field == "is_integration_principal":
        changes["password"] = "!noninteractive-test-principal"
    type(actor).objects.filter(pk=actor.pk).update(**changes)
    for call in (
        lambda: services.reminder_list(actor),
        lambda: services.reminder_unread_count(actor),
        lambda: services.reminder_read(actor, row["id"]),
        lambda: services.reminder_read_all(actor),
    ):
        with pytest.raises(PermissionDenied):
            call()


def test_explicit_output_deny_hides_preexisting_reminder(sync_fixture, settings):
    f = sync_fixture
    row = incident(f, settings)
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    grant_operation(f.person, "annotation.view_project_output", "all")
    grant_operation(f.person, "annotation.view_project_output", "self", effect="deny")
    assert services.reminder_list(f.actor, status="all")["count"] == 0
    assert services.reminder_unread_count(f.actor) == {"unread_count": 0}
    with pytest.raises(HttpError) as denied:
        services.reminder_read(f.actor, row["id"])
    assert denied.value.status_code == 404


def test_reassigned_pm_cannot_keep_incident_by_original_initiator(sync_fixture, settings):
    f = sync_fixture
    row = incident(f, settings)
    _, new_pm = create_ready_actor(settings, suffix="reminder-new-pm")
    Project.objects.filter(pk=f.project.pk).update(pm=new_pm)
    assert services.reminder_list(f.actor, status="all")["count"] == 0
    with pytest.raises(HttpError):
        services.reminder_read(f.actor, row["id"])


def test_unrelated_global_reader_is_not_an_incident_recipient(sync_fixture, settings):
    f = sync_fixture
    incident(f, settings)
    observer, person = create_ready_actor(settings, suffix="reminder-global-observer")
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    grant_operation(person, "annotation.view_project_output", "all")
    assert services.reminder_list(observer, status="all")["count"] == 0
    assert services.reminder_unread_count(observer) == {"unread_count": 0}


def test_runtime_incidents_follow_granular_all_audit_grant_not_django_permission(db, settings):
    from django.contrib.auth.models import Permission

    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    actor, person = create_ready_actor(settings, suffix="reminder-runtime-reader")
    now = timezone.now()
    runtime = ReminderIncident.objects.create(
        key="runtime:granular-reader",
        kind="runtime",
        title="运行异常",
        reason="测试",
        first_occurred_at=now,
        last_occurred_at=now,
    )
    # A Django permission is a LEGACY source and must not open global runtime incidents.
    actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="audit", codename="view_all_audit_events")
    )
    assert services.reminder_list(actor, status="all")["count"] == 0
    assert services.reminder_unread_count(actor) == {"unread_count": 0}
    grant = grant_operation(person, "audit.view_all_audit_events")
    assert [item["id"] for item in services.reminder_list(actor)["items"]] == [runtime.pk]
    assert services.reminder_unread_count(actor) == {"unread_count": 1}
    deny = grant_operation(person, "audit.view_all_audit_events", effect="deny")
    assert services.reminder_list(actor, status="all")["count"] == 0
    deny.delete()
    grant.delete()
    assert services.reminder_unread_count(actor) == {"unread_count": 0}


def test_cost_administrator_company_scope_applies_to_count_list_and_read_all(db, settings):
    actor, person = create_ready_actor(settings, suffix="reminder-cost-admin")
    company = attach_company_fixture(person)
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    for code in ("payroll.view_position_costs", "payroll.change_position_costs"):
        grant_operation(person, code, "all")
    # Cost maintenance also requires finance field permissions.
    grant_operation(person, "iam.access_finance")
    for field in FINANCE_FIELDS["position_cost"].values():
        for action in field.actions:
            grant_operation(person, field.code(action))
    rows = []
    for company_id in (company.pk, company.pk + 10000):
        rows.append(
            ReminderIncident.objects.create(
                key=f"test-company:{company_id}",
                kind="position_cost",
                title="岗位成本待补齐",
                reason="测试",
                evidence={"company_id": company_id},
                first_occurred_at=timezone.now(),
                last_occurred_at=timezone.now(),
            )
        )
    page = services.reminder_list(actor)
    assert [item["id"] for item in page["items"]] == [rows[0].pk]
    assert page["items"][0]["target_url"] == "/position-costs"
    assert services.reminder_unread_count(actor) == {"unread_count": 1}
    services.reminder_read_all(actor)
    assert list(ReminderRead.objects.filter(user=actor).values_list("incident_id", flat=True)) == [
        rows[0].pk
    ]
    with pytest.raises(HttpError):
        services.reminder_read(actor, rows[1].pk)
