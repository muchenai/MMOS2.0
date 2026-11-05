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
