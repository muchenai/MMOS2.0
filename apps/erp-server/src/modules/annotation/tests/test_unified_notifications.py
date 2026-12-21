from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from ninja.errors import HttpError
from ninja.testing import TestClient
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.annotation import services
from modules.annotation.models import (
    ProjectNotification,
    ProjectNotificationRead,
    ProjectOutputNotice,
    ProjectOutputSyncJob,
    ReminderIncident,
)
from modules.iam.models import BusinessPermissionCutover


def failure(f, settings):
    settings.OUTPUT_RUNTIME_MONITORING_ENABLED = False
    job = f.job()
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
        status="FAILED", finished_at=timezone.now()
    )
    return ProjectOutputNotice.objects.create(job=job, recipient=f.actor, summary={})


def test_project_history_and_read_all_preserve_legacy_state(output_fixture):
    f = output_fixture
    get_user_model().objects.filter(pk=f.actor.pk).update(is_superuser=True)
    type(f.project).objects.filter(pk=f.project.pk).update(
        is_legacy=False, project_origin="HISTORICAL_IMPORT", status="OPERATING"
    )
    old = ProjectNotification.objects.create(project=f.project, actor=f.actor, event="PAUSE")
    new = ProjectNotification.objects.create(project=f.project, actor=f.actor, event="RESUME")
    ProjectNotificationRead.objects.create(notification=old, user=f.actor)
    page = services.notification_center_list(f.actor)
    assert page["count"] == 2 and page["unread_count"] == 1
    assert {row["id"]: row["is_read"] for row in page["items"]} == {
        f"project:{old.pk}": True,
        f"project:{new.pk}": False,
    }
    assert all(not row["is_anomaly"] for row in page["items"])
    assert services.notification_center_list(f.actor, status="open")["count"] == 0
    services.notification_center_read_all(f.actor)
    assert ProjectNotificationRead.objects.filter(user=f.actor).count() == 2
    assert services.notification_center_unread_count(f.actor) == {"unread_count": 0}


def test_output_dedup_keeps_read_but_new_generation_is_unread(sync_fixture, settings):
    f = sync_fixture
    old = failure(f, settings)
    services.read_output_notice(f.actor, old.pk)
    services.reconcile_reminders()
    page = services.notification_center_list(f.actor)
    assert page["count"] == 1 and page["unread_count"] == 0
    assert page["items"][0]["is_read"]
    newer = failure(f, settings)
    services.reconcile_reminders()
    page = services.notification_center_list(f.actor)
    assert page["count"] == page["unread_count"] == 1
    assert services.notification_center_unread_count(f.actor) == {"unread_count": 1}
    assert not page["items"][0]["is_read"]
    services.notification_center_read(f.actor, page["items"][0]["id"])
    newer.refresh_from_db()
    assert newer.read_at is not None
    assert services.notification_center_unread_count(f.actor) == {"unread_count": 0}


def test_reviewer_notice_survives_inaccessible_incident(sync_fixture, settings):
    f = sync_fixture
    notice = failure(f, settings)
    services.reconcile_reminders()
    reviewer, person = create_ready_actor(settings, suffix="unified-reviewer")
    grant_operation(person, "annotation.review_project_output_backfill", "all")
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    notice.recipient = reviewer
    notice.save(update_fields=["recipient"])
    page = services.notification_center_list(reviewer)
    assert page["count"] == page["unread_count"] == 1
    assert services.notification_center_unread_count(reviewer) == {"unread_count": 1}
    assert page["items"][0]["id"] == f"output:{notice.pk}"
    assert page["items"][0]["target_url"] == ""
    assert not page["items"][0]["is_anomaly"]
    assert services.notification_center_list(reviewer, status="open")["count"] == 0
    services.notification_center_read_all(reviewer)
    notice.refresh_from_db()
    assert notice.read_at is not None
    grant_operation(person, "annotation.review_project_output_backfill", "all", effect="deny")
    assert services.notification_center_list(reviewer)["count"] == 0
    with pytest.raises(HttpError):
        services.notification_center_read(reviewer, f"output:{notice.pk}")


def test_unread_total_counts_all_authorized_sources_in_one_statement(sync_fixture, settings):
    from django.contrib.auth.models import Permission
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.annotation.models import PersonnelScheduleEvent, PersonnelScheduleNotice
    from modules.annotation.use_cases.notification_center import _sources, _unread
    from modules.approval.services import open_business_task
    from modules.hr.models import ProjectTrainingReminder
    from modules.iam.read_scope import read_scope

    f = sync_fixture
    settings.HR_ONBOARDING_ENABLED = True
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    for code in (
        "annotation.view_project",
        "annotation.view_project_output",
        "annotation.view_project_notifications",
        "hr.assess_onboarding_candidates",
    ):
        grant_operation(f.person, code, "all")
    f.actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="audit", codename="view_all_audit_events")
    )
    type(f.project).objects.filter(pk=f.project.pk).update(
        is_legacy=False, project_origin="HISTORICAL_IMPORT", status="OPERATING", flow_revision=7
    )
    notice = failure(f, settings)
    ProjectNotification.objects.create(project=f.project, actor=f.actor, event="QUOTE_READY")
    stamp = timezone.now()
    ReminderIncident.objects.create(
        key="unread-runtime", kind="runtime", first_occurred_at=stamp, last_occurred_at=stamp
    )
    reminder = ProjectTrainingReminder.objects.create(project=f.project, deadline_on=stamp.date())
    reminder.task = open_business_task(
        approval_type="HR_PROJECT_TRAINING",
        object_type="project_training_reminder",
        object_id=reminder.pk,
        initiator_id=None,
        round=1,
        snapshot={},
    )
    reminder.save(update_fields=["task"])
    event = PersonnelScheduleEvent.objects.create(
        event_key="unread-total-transfer", action="transfer_activated"
    )
    PersonnelScheduleNotice.objects.create(
        pk=notice.pk,
        event=event,
        person=f.person,
        title="长期使用已生效",
        target_url="/project-people",
    )
    with read_scope():
        _, sources, _, _, _ = _sources(f.actor)
        counts = {
            key: rows.filter(
                is_read=False, **({"resolved_at__isnull": True} if key == "reminder" else {})
            ).count()
            for key, rows in sources.items()
        }
        assert counts == {
            "delegated": 0,
            "project": 1,
            "output": 1,
            "reminder": 1,
            "schedule": 1,
            "training": 1,
            "payroll": 0,
            "payroll_subsidy": 0,
            "payroll_social_security": 0,
        }
        with CaptureQueriesContext(connection) as queries:
            assert _unread(sources) == sum(counts.values())
        assert len(queries) == 1
    assert services.notification_center_unread_count(f.actor) == {"unread_count": 5}
    assert services.notification_center_list(f.actor, status="unread")["count"] == 5


def test_stable_union_pagination_and_resolved_count(output_fixture):
    f = output_fixture
    get_user_model().objects.filter(pk=f.actor.pk).update(is_superuser=True)
    type(f.project).objects.filter(pk=f.project.pk).update(
        is_legacy=False, project_origin="HISTORICAL_IMPORT", status="OPERATING"
    )
    stamp = timezone.now() - timedelta(days=1)
    projects = [
        ProjectNotification.objects.create(project=f.project, actor=f.actor, event="PAUSE")
        for _ in range(3)
    ]
    ProjectNotification.objects.filter(pk__in=[p.pk for p in projects]).update(created_at=stamp)
    ReminderIncident.objects.create(
        key="runtime:test",
        kind="runtime",
        title="Runtime",
        reason="",
        first_occurred_at=stamp,
        last_occurred_at=stamp,
        resolved_at=timezone.now(),
    )
    page = services.notification_center_list(f.actor, limit=2)
    second = services.notification_center_list(f.actor, offset=2, limit=2)
    assert page["count"] == second["count"] == 4
    ids = [item["id"] for item in page["items"] + second["items"]]
    assert len(set(ids)) == 4
    assert ids == [item["id"] for item in services.notification_center_list(f.actor)["items"]]
    assert page["unread_count"] == 3
    assert services.notification_center_list(f.actor, status="resolved")["count"] == 1
    assert services.notification_center_list(f.actor, category="project")["count"] == 3


def test_http_list_is_read_only_and_validates_filters(sync_fixture, settings):
    from modules.annotation.notification_center_api import router

    f = sync_fixture
    notice = failure(f, settings)
    client = TestClient(router)
    response = client.get("/notifications?category=output&status=all", auth=f.actor)
    assert response.status_code == 200
    row = response.json()["items"][0]
    assert row["id"] == f"output:{notice.pk}" and row["is_read"] is False
    notice.refresh_from_db()
    assert notice.read_at is None
    assert client.get("/notifications?status=wrong", auth=f.actor).status_code == 422
    assert client.get("/notifications?category=wrong", auth=f.actor).status_code == 422
    assert client.get("/notifications?limit=101", auth=f.actor).status_code == 422
    assert client.get("/notifications?offset=-1", auth=f.actor).status_code == 422
    assert client.post(f"/notifications/{row['id']}/read", auth=f.actor).json() == {"ok": True}
    assert client.get("/notifications/unread-count", auth=f.actor).json() == {"unread_count": 0}
    assert client.post("/notifications/read-all", auth=f.actor).json() == {"ok": True}


def test_read_all_never_acknowledges_hidden_sources(sync_fixture, settings):
    from modules.annotation.models import ReminderRead

    f = sync_fixture
    own = failure(f, settings)
    services.reconcile_reminders()
    outsider = get_user_model().objects.create_user(username="unified-outsider")
    services.notification_center_read_all(outsider)
    own.refresh_from_db()
    assert own.read_at is None
    assert not ReminderRead.objects.filter(user=outsider).exists()
    for source_id in (f"output:{own.pk}", f"reminder:{ReminderIncident.objects.get().pk}"):
        with pytest.raises(HttpError) as error:
            services.notification_center_read(outsider, source_id)
        assert error.value.status_code == 404


def test_badge_skips_output_and_incident_permissions_without_unread_candidates(output_fixture):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.annotation.models import PersonnelScheduleEvent, PersonnelScheduleNotice

    f = output_fixture
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    grant_operation(f.person, "annotation.view_project_output", "all")
    stamp = timezone.now()
    ReminderIncident.objects.create(
        key="closed-output",
        kind="output_sync",
        project=f.project,
        first_occurred_at=stamp,
        last_occurred_at=stamp,
        resolved_at=stamp,
    )
    event = PersonnelScheduleEvent.objects.create(
        event_key="active-schedule", action="transfer_activated"
    )
    PersonnelScheduleNotice.objects.create(
        event=event, person=f.person, title="长期使用已生效", target_url="/project-people"
    )
    assert services.notification_center_list(f.actor)["unread_count"] == 1
    with CaptureQueriesContext(connection) as queries:
        assert services.notification_center_unread_count(f.actor) == {"unread_count": 1}
    assert not any("annotation_reminder_read" in q["sql"] for q in queries)


@pytest.mark.parametrize("field", ["is_active", "is_integration_principal"])
def test_unified_endpoints_reload_actor_authorization(sync_fixture, settings, field):
    from django.core.exceptions import PermissionDenied

    f = sync_fixture
    notice = failure(f, settings)
    changes = {field: field != "is_active"}
    if field == "is_integration_principal":
        changes["password"] = "!noninteractive-test-principal"
    get_user_model().objects.filter(pk=f.actor.pk).update(**changes)
    for call in (
        lambda: services.notification_center_list(f.actor),
        lambda: services.notification_center_unread_count(f.actor),
        lambda: services.notification_center_read(f.actor, f"output:{notice.pk}"),
        lambda: services.notification_center_read_all(f.actor),
    ):
        with pytest.raises(PermissionDenied):
            call()


def test_badge_reuses_fresh_actor_identity_and_rejects_inactive_empty_inbox(output_fixture):
    from django.core.exceptions import PermissionDenied
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.annotation.use_cases.output_requests import fresh_actor
    from modules.iam.models import IntegrationAuthorityGrant
    from modules.iam.read_scope import read_scope
    from modules.organization.models import Organization

    actor = output_fixture.actor
    IntegrationAuthorityGrant.objects.create(
        principal=actor,
        app_id="notice-test",
        tenant_key="tenant",
        company=Organization.objects.create(
            organization_code="notice-company",
            organization_name="Test",
            organization_type="COMPANY",
        ),
        operation="RESIGNATION",
        valid_until=timezone.now() + timedelta(days=1),
    )
    with pytest.raises(PermissionDenied):
        fresh_actor(actor.pk)
    with read_scope():
        with CaptureQueriesContext(connection) as queries:
            first, second = fresh_actor(actor), fresh_actor(actor)
        assert first.pk == second.pk and first is not second
        assert len(queries) == 1
        # Existing output eligibility is broader than interactive inbox eligibility.
        with pytest.raises(PermissionDenied):
            services.notification_center_unread_count(actor)
        IntegrationAuthorityGrant.objects.filter(principal=actor).delete()
        get_user_model().objects.filter(pk=actor.pk).update(is_active=False)
        with pytest.raises(PermissionDenied):
            services.notification_center_unread_count(actor)


def test_output_notice_links_to_detailed_reason(sync_fixture, settings):
    f = sync_fixture
    notice = failure(f, settings)
    ProjectOutputSyncJob.objects.filter(pk=notice.job_id).update(
        error_code="project_name_not_found"
    )
    page = services.notification_center_list(f.actor)
    item = next(item for item in page["items"] if item["id"] == f"output:{notice.pk}")
    assert "项目名称" in item["reason"]
    assert item["target_url"] == f"/outputs/jobs/{notice.job_id}"


def test_notification_center_formats_legacy_schedule_titles_scopes_read_all_and_guards_null_project(
    sync_fixture, settings
):
    from modules.annotation.models import PersonnelScheduleEvent, PersonnelScheduleNotice
    from modules.annotation.notification_api import router as legacy_router
    from modules.annotation.notification_center_api import router as center_router

    f = sync_fixture
    get_user_model().objects.filter(pk=f.actor.pk).update(is_superuser=True)
    type(f.project).objects.filter(pk=f.project.pk).update(
        is_legacy=False, project_origin="HISTORICAL_IMPORT", status="OPERATING"
    )
    failure(f, settings)
    ProjectNotification.objects.create(project=f.project, actor=f.actor, event="PAUSE")
    # Legacy persisted schedule notice containing raw DB primary keys.
    event = PersonnelScheduleEvent.objects.create(
        event_key="legacy-raw-pk-title", action="coordination"
    )
    PersonnelScheduleNotice.objects.create(
        event=event,
        person=f.person,
        title=f"人员#{f.person.pk} · 项目#{f.project.pk} · 有 2 条人员归属待协调",
        target_url="/project-people",
    )
    # Resolved incident without ReminderRead must be rendered as is_read=True,
    # and null project_id must never generate /outputs/projects/None.
    from modules.annotation.use_cases import notification_center

    stamp = timezone.now()
    null_proj = ReminderIncident.objects.create(
        key="position-cost-null-proj",
        kind="position_cost",
        project=None,
        title="空项目成本告警",
        first_occurred_at=stamp,
        last_occurred_at=stamp,
        resolved_at=stamp,
    )
    null_output = ReminderIncident(
        pk=9991,
        kind="output_sync",
        project=None,
        title="空项目产出同步",
        first_occurred_at=stamp,
        last_occurred_at=stamp,
    )
    null_output.is_read = False
    assert (
        notification_center._item(
            "reminder", null_output, f.actor, {"allowed": False, "company_id": None}, None
        )["target_url"]
        == ""
    )
    null_weekly = ReminderIncident(
        pk=9992,
        kind="weekly_calculation",
        project=None,
        title="空项目周报",
        first_occurred_at=stamp,
        last_occurred_at=stamp,
    )
    null_weekly.is_read = False
    assert (
        notification_center._item(
            "reminder", null_weekly, f.actor, {"allowed": False, "company_id": None}, None
        )["target_url"]
        == "/workbench?tab=reports"
    )
    page = services.notification_center_list(f.actor, status="all", category="all")
    by_id = {row["id"]: row for row in page["items"]}
    sched_row = next(row for row in page["items"] if row["id"].startswith("schedule:"))
    assert f.person.name in sched_row["title"]
    assert f.project.project_name in sched_row["title"]
    assert f"人员#{f.person.pk}" not in sched_row["title"]
    assert f"项目#{f.project.pk}" not in sched_row["title"]
    assert by_id[f"reminder:{null_proj.pk}"]["is_read"] is True
    assert "None" not in by_id[f"reminder:{null_proj.pk}"]["target_url"]

    # Scoped read-all only marks the selected category read.
    center_client = TestClient(center_router)
    output_page = center_client.get(
        "/notifications?category=output&status=all", auth=f.actor
    ).json()
    assert output_page["category_unread_count"] == 1
    assert (
        center_client.post("/notifications/read-all?category=output", auth=f.actor).status_code
        == 200
    )
    assert (
        services.notification_center_list(f.actor, category="output")["category_unread_count"] == 0
    )
    assert (
        services.notification_center_list(f.actor, category="project")["category_unread_count"] >= 1
    )

    # Legacy notification API 422 message is clean UTF-8 Chinese (no mojibake).
    legacy_client = TestClient(legacy_router)
    bad = legacy_client.get("/project-notifications?limit=0", auth=f.actor)
    assert bad.status_code == 422
    assert bad.json()["detail"] == "分页参数无效"
