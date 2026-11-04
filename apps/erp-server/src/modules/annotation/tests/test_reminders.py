from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from modules.annotation import services
from modules.annotation.models import ProjectOutputSyncJob


def test_reminder_public_services_exist():
    for name in (
        "reconcile_reminders",
        "reminder_list",
        "reminder_read",
        "reminder_read_all",
        "reminder_unread_count",
    ):
        assert callable(getattr(services, name, None))


def test_failure_deduplicates_read_is_not_resolution(sync_fixture, settings):
    settings.OUTPUT_RUNTIME_MONITORING_ENABLED = False
    f = sync_fixture
    job = f.job()
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
        status="FAILED", finished_at=timezone.now()
    )
    services.reconcile_reminders()
    page = services.reminder_list(f.actor)
    assert page["count"] == page["unread_count"] == 1
    row = page["items"][0]
    services.reminder_read(f.actor, row["id"])
    services.reconcile_reminders()
    page = services.reminder_list(f.actor)
    assert page["count"] == 1 and page["unread_count"] == 0
    assert page["items"][0]["resolved_at"] is None
    outsider = get_user_model().objects.create_user(username="reminder-outsider")
    assert services.reminder_unread_count(outsider) == {"unread_count": 0}
    assert services.reminder_list(outsider, status="all")["count"] == 0
    f.actor.user_permissions.clear()
    assert services.reminder_list(f.actor, status="all")["count"] == 0


def test_only_new_covering_matching_success_resolves(sync_fixture, settings):
    settings.OUTPUT_RUNTIME_MONITORING_ENABLED = False
    f = sync_fixture
    old = f.job()
    ProjectOutputSyncJob.objects.filter(pk=old.pk).update(
        status="SUCCEEDED", requested_at=timezone.now() - timedelta(days=1)
    )
    failed = f.job()
    ProjectOutputSyncJob.objects.filter(pk=failed.pk).update(
        status="PARTIAL", finished_at=timezone.now()
    )
    services.reconcile_reminders()
    assert services.reminder_list(f.actor)["count"] == 1
    other = f.job()
    ProjectOutputSyncJob.objects.filter(pk=other.pk).update(
        status="SUCCEEDED", logical_source_id="other"
    )
    services.reconcile_reminders()
    assert services.reminder_list(f.actor)["count"] == 1
    short = f.job()
    ProjectOutputSyncJob.objects.filter(pk=short.pk).update(
        status="SUCCEEDED", date_from=failed.date_to
    )
    services.reconcile_reminders()
    assert services.reminder_list(f.actor)["count"] == 1
    full = f.job()
    ProjectOutputSyncJob.objects.filter(pk=full.pk).update(status="SUCCEEDED")
    services.reconcile_reminders()
    assert services.reminder_list(f.actor)["count"] == 0
    assert services.reminder_list(f.actor, status="resolved")["count"] == 1


def test_bounded_sweep_progresses(sync_fixture, settings):
    settings.OUTPUT_RUNTIME_MONITORING_ENABLED = False
    f = sync_fixture
    for day in range(3):
        job = f.job()
        ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
            status="FAILED", logical_source_id=f"source-{day}"
        )
    for _ in range(3):
        services.reconcile_reminders(limit=1)
    assert services.reminder_list(f.actor)["count"] == 3


def test_same_source_windows_group_and_union_recovery(sync_fixture, settings):
    settings.OUTPUT_RUNTIME_MONITORING_ENABLED = False
    f = sync_fixture
    failed = f.job()
    ProjectOutputSyncJob.objects.filter(pk=failed.pk).update(
        status="FAILED", error_code="source_permission_denied"
    )
    second = f.job()
    ProjectOutputSyncJob.objects.filter(pk=second.pk).update(status="PARTIAL")
    services.reconcile_reminders()
    assert services.reminder_list(f.actor)["count"] == 1
    services.reminder_read_all(f.actor)
    left = f.job()
    midpoint = failed.date_from + timedelta(days=5)
    ProjectOutputSyncJob.objects.filter(pk=left.pk).update(status="SUCCEEDED", date_to=midpoint)
    services.reconcile_reminders()
    assert services.reminder_list(f.actor)["count"] == 1
    right = f.job()
    ProjectOutputSyncJob.objects.filter(pk=right.pk).update(
        status="SUCCEEDED", date_from=midpoint + timedelta(days=1)
    )
    services.reconcile_reminders()
    assert services.reminder_list(f.actor)["count"] == 0
    new_failure = f.job()
    ProjectOutputSyncJob.objects.filter(pk=new_failure.pk).update(status="FAILED")
    services.reconcile_reminders()
    page = services.reminder_list(f.actor)
    assert page["count"] == page["unread_count"] == 1
    assert page["items"][0]["target_url"] == f"/outputs/projects/{f.project.pk}"


def test_runtime_recovery_keeps_read_separate(db, settings, tmp_path):
    from django.core.cache import cache

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()
    settings.OUTPUT_RUNTIME_MONITORING_ENABLED = True
    settings.REMINDER_PROJECT_APP_CONFIG_FILE = str(tmp_path / "invalid.json")
    actor = get_user_model().objects.create_user(username="reminder-admin", is_superuser=True)
    services.reconcile_reminders()
    assert services.reminder_list(actor)["unread_count"] == 2
    services.reminder_read_all(actor)
    services.reconcile_reminders()
    assert services.reminder_list(actor)["unread_count"] == 0
    (tmp_path / "invalid.json").write_text(
        '{"FEISHU_PROJECT_APP_ID":"id","FEISHU_PROJECT_APP_SECRET":"secret","version":"1"}'
    )
    cache.set(
        "project-jobs:heartbeat:worker",
        {
            "ready": True,
            "timestamp": timezone.now().isoformat(),
            "queues": ["celery"],
            "credential_presence": True,
        },
    )
    services.reconcile_reminders()
    assert services.reminder_list(actor)["count"] == 0
    assert services.reminder_list(actor, status="resolved")["count"] == 2
    cache.clear()
    services.reconcile_reminders()
    assert services.reminder_list(actor)["unread_count"] == 1


def test_safe_reason_never_echoes_unknown_error(sync_fixture, settings):
    settings.OUTPUT_RUNTIME_MONITORING_ENABLED = False
    f = sync_fixture
    job = f.job()
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(
        status="FAILED", error_code="secret-session-token"
    )
    services.reconcile_reminders()
    row = services.reminder_list(f.actor)["items"][0]
    assert "secret-session-token" not in row["reason"]
    assert f"任务#{job.pk}" in row["reason"]
    ProjectOutputSyncJob.objects.filter(pk=job.pk).update(error_code="source_permission_denied")
    services.reconcile_reminders()
    assert (
        "飞书项目应用没有来源文档访问权限" in services.reminder_list(f.actor)["items"][0]["reason"]
    )


def test_partial_recovery_updates_cause_without_resetting_read(sync_fixture, settings):
    from modules.annotation.models import ReminderIncident

    settings.OUTPUT_RUNTIME_MONITORING_ENABLED = False
    f = sync_fixture
    first = f.job()
    ProjectOutputSyncJob.objects.filter(pk=first.pk).update(
        status="FAILED", date_to=first.date_from, error_code="source_permission_denied"
    )
    second = f.job()
    ProjectOutputSyncJob.objects.filter(pk=second.pk).update(
        status="FAILED", date_from=second.date_to, error_code="feishu_credentials_invalid"
    )
    services.reconcile_reminders()
    row = ReminderIncident.objects.get(kind="output_sync")
    watermark = row.last_occurred_at
    services.reminder_read_all(f.actor)
    success = f.job()
    ProjectOutputSyncJob.objects.filter(pk=success.pk).update(
        status="SUCCEEDED", date_from=second.date_to
    )
    services.reconcile_reminders()
    row.refresh_from_db()
    assert row.source_job_id == first.pk
    assert row.last_occurred_at == watermark
    assert "没有来源文档访问权限" in row.reason
    assert row.evidence["unresolved_actor_ids"] == [f.actor.pk]
    assert services.reminder_unread_count(f.actor) == {"unread_count": 0}


def test_report_failure_clock_ignores_comment_and_recurs_after_success(output_fixture, settings):
    from datetime import date

    from modules.annotation.models import OperatingWeeklyReport

    settings.OUTPUT_RUNTIME_MONITORING_ENABLED = False
    f = output_fixture
    admin = f.actor
    get_user_model().objects.filter(pk=admin.pk).update(is_superuser=True)
    type(f.project).objects.filter(pk=f.project.pk).update(
        is_legacy=False, project_origin="HISTORICAL_IMPORT", status="OPERATING"
    )
    started = timezone.now()
    report = OperatingWeeklyReport.objects.create(
        project=f.project,
        week_start=date(2026, 10, 9),
        created_by=f.actor,
        first_submitted_at=started,
        idempotency_key="reminder-week",
        request_digest="x",
        calculation_status="FAILED",
        calculation_started_at=started,
    )
    services.reconcile_reminders()
    assert services.reminder_list(admin)["unread_count"] == 1
    services.reminder_read_all(admin)
    OperatingWeeklyReport.objects.filter(pk=report.pk).update(
        updated_at=started + timedelta(minutes=2), pmo_comment="reviewed"
    )
    services.reconcile_reminders()
    assert services.reminder_list(admin)["unread_count"] == 0
    OperatingWeeklyReport.objects.filter(pk=report.pk).update(
        calculation_status="SUCCEEDED",
        calculation_version=1,
        computed_at=started + timedelta(minutes=3),
    )
    services.reconcile_reminders()
    assert services.reminder_list(admin)["count"] == 0
    OperatingWeeklyReport.objects.filter(pk=report.pk).update(
        calculation_status="FAILED", calculation_started_at=started + timedelta(minutes=4)
    )
    services.reconcile_reminders()
    assert services.reminder_list(admin)["unread_count"] == 1
