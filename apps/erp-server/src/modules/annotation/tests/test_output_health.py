from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Permission
from django.core.cache import cache
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation import services
from modules.annotation.models import ProjectOutputSyncJob


def test_health_public_service_exists():
    assert callable(getattr(services, "output_runtime_health", None))


@pytest.fixture
def health_admin(db, settings):
    settings.OUTPUT_RUNTIME_MONITORING_ENABLED = True
    settings.FEISHU_PROJECT_APP_ID = "configured"
    settings.FEISHU_PROJECT_APP_SECRET = "configured"
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()
    return get_user_model().objects.create_user(username="health-admin", is_superuser=True)


def test_disabled_health_does_not_read_infrastructure(settings):
    settings.OUTPUT_RUNTIME_MONITORING_ENABLED = False
    assert services.output_runtime_health(SimpleNamespace(is_superuser=True)) is None


@pytest.mark.parametrize("actor", [AnonymousUser(), SimpleNamespace(pk=1, is_superuser=True)])
def test_untrusted_actor_does_not_read_infrastructure(actor, settings):
    settings.OUTPUT_RUNTIME_MONITORING_ENABLED = True
    assert services.output_runtime_health(actor) is None


def test_authorization_is_reloaded_before_every_read(health_admin):
    actor = health_admin
    assert services.output_runtime_health(actor) is not None
    get_user_model().objects.filter(pk=actor.pk).update(is_active=False)
    assert services.output_runtime_health(actor) is None


def test_only_granular_audit_all_permission_can_read_health(health_admin, settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="health-reader")
    assert services.output_runtime_health(actor) is None
    # A Django permission is a LEGACY source; GRANULAR ignores it for runtime signals.
    actor.user_permissions.add(Permission.objects.get(codename="view_all_audit_events"))
    assert services.output_runtime_health(actor) is None
    grant = grant_operation(person, "audit.view_all_audit_events")
    assert services.output_runtime_health(actor) is not None
    deny = grant_operation(person, "audit.view_all_audit_events", effect="deny")
    assert services.output_runtime_health(actor) is None
    deny.delete()
    grant.delete()
    assert services.output_runtime_health(actor) is None


@pytest.mark.parametrize(
    "age,queues,expected",
    [
        (0, ["celery"], []),
        (121, ["celery"], ["worker_unavailable"]),
        (0, ["unrelated"], ["worker_unavailable"]),
    ],
)
def test_worker_heartbeat_age_and_output_queue(health_admin, age, queues, expected):
    cache.set(
        "project-jobs:heartbeat:worker",
        {
            "timestamp": (timezone.now() - timedelta(seconds=age)).isoformat(),
            "queues": queues,
            "credential_presence": True,
            "ready": True,
        },
    )
    result = services.output_runtime_health(health_admin)
    assert [issue["code"] for issue in result["issues"]] == expected


def test_duplicate_reasons_are_aggregated_without_project_details(
    health_admin, sync_fixture, settings
):
    settings.FEISHU_PROJECT_APP_SECRET = ""
    cache.set(
        "project-jobs:heartbeat:worker",
        {
            "timestamp": timezone.now().isoformat(),
            "queues": ["celery"],
            "credential_presence": False,
            "ready": True,
        },
    )
    f = sync_fixture
    for _ in range(2):
        job = f.job()
        ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
            status="FAILED",
            error_code="permission_denied",
            attempt=1,
            finished_at=timezone.now(),
        )
    job = f.job()
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
        requested_at=timezone.now() - timedelta(minutes=11),
    )
    result = services.output_runtime_health(health_admin)
    assert result["issues"] == [
        {"code": "project_app_not_configured", "count": 1},
        {"code": "queue_backlog", "count": 1},
        {"code": "stalled_jobs", "count": 1},
        {"code": "repeated_source_failure", "count": 1},
    ]
    assert set(result) == {"checked_at", "issues", "source_failures", "source_failure_count"}
    assert ProjectOutputSyncJob.objects.get(pk=job.pk).status == "QUEUED"


def test_expired_lease_is_stalled_but_approval_wait_is_not(health_admin, sync_fixture):
    job = sync_fixture.job()
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
        status="RUNNING",
        lease_expires_at=timezone.now() - timedelta(seconds=1),
    )
    result = services.output_runtime_health(health_admin)
    assert {"code": "stalled_jobs", "count": 1} in result["issues"]
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
        status="PENDING_APPROVAL",
        requested_at=timezone.now() - timedelta(days=3),
    )
    result = services.output_runtime_health(health_admin)
    assert not any(issue["code"] in {"stalled_jobs", "queue_backlog"} for issue in result["issues"])


def test_recent_and_unknown_failures_do_not_inflate_repeated_sources(health_admin, sync_fixture):
    f = sync_fixture
    for code, age in [("permission_denied", 25), ("unexpected_private_error", 0)]:
        job = f.job()
        ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
            status="FAILED",
            error_code=code,
            attempt=3,
            finished_at=timezone.now() - timedelta(hours=age),
        )
    job = f.job()
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
        status="FAILED",
        error_code="permission_denied",
        attempt=1,
        finished_at=timezone.now(),
    )
    result = services.output_runtime_health(health_admin)
    assert not any(issue["code"] == "repeated_source_failure" for issue in result["issues"])


def test_unauthorized_user_does_not_read_cache(health_admin, monkeypatch):
    actor = get_user_model().objects.create_user(username="health-forbidden")

    def forbidden(*args, **kwargs):
        pytest.fail("Unauthorized request accessed infrastructure")

    monkeypatch.setattr(cache, "get", forbidden)
    assert services.output_runtime_health(actor) is None


def test_recent_retry_is_not_queue_backlog_but_repeated_failure(health_admin, sync_fixture):
    job = sync_fixture.job()
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
        attempt=3,
        requested_at=timezone.now() - timedelta(hours=1),
        dispatched_at=timezone.now(),
        error_code="feishu_unavailable",
    )
    result = services.output_runtime_health(health_admin)
    assert {"code": "repeated_source_failure", "count": 1} in result["issues"]
    assert not any(issue["code"] in {"queue_backlog", "stalled_jobs"} for issue in result["issues"])


def test_integration_principal_cannot_read_health(health_admin):
    health_admin.user_permissions.add(Permission.objects.get(codename="view_all_audit_events"))
    get_user_model().objects.filter(pk=health_admin.pk).update(
        is_integration_principal=True, is_superuser=False, is_staff=False, password="!unusable"
    )
    assert services.output_runtime_health(health_admin) is None


def test_new_success_clears_old_repeated_source_failure(health_admin, sync_fixture):
    job = sync_fixture.job()
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
        status="FAILED",
        attempt=3,
        error_code="feishu_unavailable",
        finished_at=timezone.now(),
    )
    newer = sync_fixture.job()
    ProjectOutputSyncJob.objects.filter(pk=newer.pk).update(
        status="SUCCEEDED",
        finished_at=timezone.now(),
    )
    result = services.output_runtime_health(health_admin)
    assert not any(issue["code"] == "repeated_source_failure" for issue in result["issues"])


def test_recent_postapproval_dispatch_is_not_backlogged(health_admin, sync_fixture):
    job = sync_fixture.job()
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
        requested_at=timezone.now() - timedelta(days=3),
        dispatched_at=timezone.now(),
    )
    result = services.output_runtime_health(health_admin)
    assert not any(issue["code"] in {"queue_backlog", "stalled_jobs"} for issue in result["issues"])


def test_starting_worker_is_unavailable_until_celery_ready(health_admin):
    cache.set(
        "project-jobs:heartbeat:worker",
        {
            "timestamp": timezone.now().isoformat(),
            "queues": ["celery"],
            "credential_presence": True,
            "ready": False,
        },
    )
    result = services.output_runtime_health(health_admin)
    assert result["issues"] == [{"code": "worker_unavailable", "count": 1}]


@pytest.mark.parametrize("state", ["replaced", "DISABLED", "UNCONFIGURED", "NEEDS_VALIDATION"])
def test_inactive_source_failures_are_not_current_health_issues(health_admin, sync_fixture, state):
    f = sync_fixture
    job = f.job()
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
        status="FAILED", attempt=3, error_code="project_name_not_found", finished_at=timezone.now()
    )
    if state == "replaced":
        f.config.logical_source_id = "replacement-source"
    else:
        f.config.source_status = state
    f.config.save()
    result = services.output_runtime_health(health_admin)
    assert not any(issue["code"] == "repeated_source_failure" for issue in result["issues"])
    job.refresh_from_db()
    assert job.status == "FAILED"
    assert job.error_code == "project_name_not_found"


def test_same_source_configuration_change_does_not_hide_unresolved_failure(
    health_admin, sync_fixture
):
    f = sync_fixture
    job = f.job()
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
        status="FAILED", attempt=2, error_code="project_name_not_found", finished_at=timezone.now()
    )
    f.config.version += 1
    f.config.save()
    assert {"code": "repeated_source_failure", "count": 1} in services.output_runtime_health(
        health_admin
    )["issues"]


def test_health_details_require_output_access(health_admin, sync_fixture, monkeypatch):
    from modules.annotation.use_cases import output_health

    job = sync_fixture.job()
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
        status="FAILED", attempt=2, error_code="project_name_not_found", finished_at=timezone.now()
    )
    monkeypatch.setattr(output_health, "output_scope", lambda actor: ("none", None))
    hidden = services.output_runtime_health(health_admin)
    assert hidden["source_failures"] == []
    assert hidden["source_failure_count"] == 0
    assert {"code": "repeated_source_failure", "count": 1} in hidden["issues"]
    monkeypatch.setattr(output_health, "output_scope", lambda actor: ("all", None))
    visible = services.output_runtime_health(health_admin)
    assert visible["source_failure_count"] == 1
    detail = visible["source_failures"][0]
    assert detail["job_id"] == job.pk
    assert detail["project_id"] == job.project_id
    assert "项目名称" in detail["error_message"]
