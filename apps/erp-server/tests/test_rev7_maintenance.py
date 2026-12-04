from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError
from tests.test_rev7_startup import waiting_project

from modules.annotation import services
from modules.annotation.models import (
    AcceptanceBatch,
    Project,
    ProjectFlowEvent,
    ProjectNotification,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    ProjectStatusHistory,
    ProjectWorkItem,
)

pytestmark = pytest.mark.django_db
BJ = ZoneInfo("Asia/Shanghai")


@pytest.fixture(autouse=True)
def identity_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def operating():
    user, manager, project = waiting_project()
    Project.objects.filter(pk=project.pk).update(
        status="OPERATING", first_started_at=timezone.now()
    )
    project.refresh_from_db()
    return user, manager, project


def maintain(user, project, action, *, reason="", key=None):
    project.refresh_from_db()
    return services.project_delivery_action(
        user,
        project.pk,
        {
            "action": action,
            "version": project.version,
            "reason": reason,
            "idempotency_key": key or f"{action}-{project.version}",
        },
    )


def fact(
    user,
    project,
    day,
    *,
    quantity=1,
    effective=None,
    hours=None,
    kind="DETAIL",
    source="active",
    key=None,
    **extra,
):
    ProjectOutputConfiguration.objects.get_or_create(
        project=project,
        defaults={
            "updated_by": user,
            "source_status": "CONFIGURED",
            "logical_source_id": "active",
        },
    )
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=user,
        date_from=day,
        date_to=day,
        source_version=1,
        logical_source_id=source,
        status="SUCCEEDED",
    )
    return ProjectOutputFact.objects.create(
        project=project,
        logical_source_id=source,
        source_record_key=key or str(job.pk),
        business_key=str(job.pk),
        source_version=1,
        last_job=job,
        person_key="person",
        work_date=day,
        output_quantity=quantity,
        effective_quantity=effective,
        attendance_hours=hours,
        record_kind=kind,
        **extra,
    )


@pytest.mark.parametrize("reason", ["", "   "])
def test_revision7_pause_rejects_blank_reason(reason):
    user, _, project = operating()
    with pytest.raises(HttpError) as caught:
        services.project_delivery_action(
            user,
            project.pk,
            {
                "action": "PAUSE",
                "version": project.version,
                "reason": reason,
            },
        )
    assert caught.value.status_code == 422
    project.refresh_from_db()
    assert project.status == "OPERATING"


@pytest.mark.parametrize(
    "action,target",
    [
        ("PAUSE", "PAUSED"),
    ],
)
def test_maintenance_records_fact_and_finishes_month_item(action, target):
    user, _, project = operating()
    month = timezone.now().astimezone(BJ).strftime("%Y-%m")
    item = ProjectWorkItem.objects.create(
        project=project,
        kind="MONTHLY_MAINTENANCE",
        source_key=f"maintenance:{project.pk}:{month}",
        title="维护",
        assignee_id=project.pm_id,
    )
    result = maintain(user, project, action, reason="客户调整排期", key="one")
    assert result["project_status"] == target
    item.refresh_from_db()
    assert item.status == "DONE"
    event = ProjectFlowEvent.objects.get(project=project, kind="MAINTENANCE")
    assert event.payload["business_date"] == timezone.now().astimezone(BJ).date().isoformat()
    assert event.payload["to_status"] == target
    maintain(user, project, action, reason="客户调整排期", key="one")
    assert ProjectFlowEvent.objects.filter(project=project, kind="MAINTENANCE").count() == 1


def test_pm_confirm_keeps_status_and_pmo_cannot_deliver():
    user, manager, project = operating()
    assert maintain(user, project, "CONFIRM_OPERATING")["project_status"] == "OPERATING"
    with pytest.raises(PermissionDenied):
        maintain(manager, project, "CONFIRM_OPERATING")
    for action in ("STAGE_DELIVER", "FINAL_DELIVER"):
        with pytest.raises(HttpError) as error:
            maintain(manager, project, action)
        assert error.value.status_code == 422


def test_pause_survives_notice_failure_and_recovers_once(django_capture_on_commit_callbacks):
    _, manager, project = operating()
    with (
        patch(
            "modules.annotation.tasks.process_project_maintenance_event_task.delay",
            side_effect=RuntimeError("broker"),
        ),
        django_capture_on_commit_callbacks(execute=True),
    ):
        maintain(manager, project, "PAUSE", reason="等待客户")
    project.refresh_from_db()
    assert project.status == "PAUSED"
    event = ProjectFlowEvent.objects.get(project=project, kind="MAINTENANCE_NOTICE")
    assert event.status == "FAILED"
    assert services.recover_project_maintenance_events() == 1
    assert (
        ProjectNotification.objects.filter(project=project, actor=manager, event="PAUSE").count()
        == 1
    )
    assert services.recover_project_maintenance_events() == 0


@pytest.mark.parametrize(
    "quantity,effective,hours,accepted,valid",
    [
        (0, None, 8, False, False),
        (None, None, 8, False, False),
        (-1, None, None, False, False),
        (1, None, None, False, True),
        # A source effective quantity counts only once an accepted period covers the
        # work date; before acceptance the read value falls back to business output.
        (None, 1, None, True, True),
        (None, 1, None, False, False),
    ],
)
def test_activity_requires_positive_quantity(quantity, effective, hours, accepted, valid):
    user, _, project = operating()
    now = timezone.now()
    day = now.astimezone(BJ).date()
    row = fact(user, project, day, quantity=quantity, effective=effective, hours=hours)
    if accepted:
        AcceptanceBatch.objects.create(
            project=project,
            sequence=1,
            title="Period",
            delivery_scope="Work",
            amount="100",
            period_start=day,
            period_end=day,
            status="ACCEPTED",
            recorded_by=user,
        )
    activity = services.get_project_output_activity(project.pk, now=now)
    assert activity["business_date"] == (day if valid else None)
    assert activity["fact_ids"] == ([row.pk] if valid else [])


def test_activity_uses_active_source_and_summary_precedence():
    user, _, project = operating()
    day = timezone.now().astimezone(BJ).date()
    fact(user, project, day, source="old")
    fact(user, project, day + timedelta(days=1))
    fact(user, project, day, quantity=10)
    fact(user, project, day, quantity=0, kind="SUMMARY")
    assert services.get_project_output_activity(project.pk)["business_date"] is None
    config = ProjectOutputConfiguration.objects.get(project=project)
    config.logical_source_id = "old"
    config.save()
    assert services.get_project_output_activity(project.pk)["business_date"] == day


@pytest.mark.parametrize("action", ["PAUSE"])
def test_only_strictly_later_business_day_restores_once(action):
    user, _, project = operating()
    day = timezone.now().astimezone(BJ).date()
    with patch(
        "modules.annotation.use_cases.project_maintenance.timezone.now",
        return_value=datetime.combine(day - timedelta(days=1), datetime.min.time(), BJ),
    ):
        maintain(user, project, action, reason="维护")
    fact(user, project, day - timedelta(days=2))
    fact(user, project, day - timedelta(days=1))
    assert services.restore_project_from_output(project.pk) is False
    row = fact(user, project, day)
    assert services.restore_project_from_output(project.pk) is True
    assert services.restore_project_from_output(project.pk) is False
    project.refresh_from_db()
    assert project.status == "OPERATING"
    event = ProjectFlowEvent.objects.get(project=project, kind="OUTPUT_RECOVERY")
    assert event.payload["fact_ids"] == [row.pk]


def test_closed_is_terminal_even_with_pending_output_recovery():
    user, _, project = operating()
    maintain(user, project, "PAUSE", reason="暂停")
    Project.objects.filter(pk=project.pk).update(status="CLOSED")
    fact(user, project, timezone.now().astimezone(BJ).date())
    assert services.restore_project_from_output(project.pk) is False
    project.refresh_from_db()
    assert project.status == "CLOSED"
    assert not ProjectStatusHistory.objects.filter(project=project, from_status="CLOSED").exists()


def test_monthly_schedule_beijing_second_friday_unique_and_new_year():
    _, _, project = operating()
    for instant, count in [
        (datetime(2026, 12, 11, 9, 59, tzinfo=BJ), 0),
        (datetime(2026, 12, 11, 10, tzinfo=BJ), 1),
        (datetime(2026, 12, 11, 10, tzinfo=BJ), 0),
        (datetime(2027, 1, 8, 10, tzinfo=BJ), 1),
    ]:
        assert services.schedule_project_monthly_maintenance(now=instant) == count
    assert ProjectWorkItem.objects.filter(project=project, kind="MONTHLY_MAINTENANCE").count() == 2


def test_inactivity_strictly_more_than_seven_days_and_deduplicates_same_gap():
    _, _, project = operating()
    start = datetime(2026, 12, 31, 23, 59, tzinfo=BJ)
    Project.objects.filter(pk=project.pk).update(first_started_at=start)
    assert services.schedule_project_inactivity_reminders(now=start + timedelta(days=7)) == 0
    assert services.schedule_project_inactivity_reminders(now=start + timedelta(days=8)) == 1
    assert services.schedule_project_inactivity_reminders(now=start + timedelta(days=9)) == 0
    assert ProjectWorkItem.objects.filter(project=project, kind="OUTPUT_INACTIVITY").count() == 1


def test_monthly_confirmation_does_not_resolve_independent_output_issue():
    user, _, project = operating()
    item = ProjectWorkItem.objects.create(
        project=project, kind="OUTPUT_INACTIVITY", source_key="independent-gap", title="无产出"
    )
    maintain(user, project, "CONFIRM_OPERATING")
    item.refresh_from_db()
    assert item.status == "OPEN"


def test_work_item_failure_keeps_saved_pause_and_can_repair_original_month():
    user, _, project = operating()
    now = timezone.now().astimezone(BJ)
    item = ProjectWorkItem.objects.create(
        project=project,
        kind="MONTHLY_MAINTENANCE",
        source_key=f"maintenance:{project.pk}:{now:%Y-%m}",
        title="月度维护",
    )
    with patch(
        "modules.annotation.use_cases.project_maintenance.finish_monthly_maintenance",
        side_effect=RuntimeError("work unavailable"),
    ):
        result = maintain(user, project, "PAUSE", reason="交付排期调整")
    assert result["project_status"] == "PAUSED"
    item.refresh_from_db()
    assert item.status == "OPEN"
    with patch(
        "modules.annotation.use_cases.project_maintenance.timezone.now",
        return_value=now + timedelta(days=35),
    ):
        services.recover_project_maintenance_events()
    item.refresh_from_db()
    assert item.status == "DONE"
    assert ProjectFlowEvent.objects.filter(project=project, kind="MAINTENANCE").count() == 1


def test_only_paused_owner_may_manually_resume():
    user, manager, project = operating()
    maintain(user, project, "PAUSE", reason="暂停")
    with pytest.raises(PermissionDenied):
        maintain(manager, project, "RESUME")
    maintain(user, project, "RESUME")
    Project.objects.filter(pk=project.pk).update(status="FINAL_DELIVERED")
    with pytest.raises(HttpError):
        maintain(user, project, "RESUME")


@pytest.mark.parametrize(
    "status", ["PAUSED", "STAGE_DELIVERED", "FINAL_DELIVERED", "WAITING_START", "CLOSED"]
)
def test_nonoperating_projects_are_excluded_from_both_reminders(status):
    _, _, project = operating()
    now = datetime(2026, 12, 11, 10, tzinfo=BJ)
    Project.objects.filter(pk=project.pk).update(
        status=status, first_started_at=now - timedelta(days=20)
    )
    assert services.schedule_project_monthly_maintenance(now=now) == 0
    assert services.schedule_project_inactivity_reminders(now=now) == 0
    assert not ProjectWorkItem.objects.filter(project=project).exists()


def test_inactivity_ignores_edit_time_and_reopens_only_for_a_new_business_gap():
    user, _, project = operating()
    day = timezone.now().astimezone(BJ).date()
    old = fact(user, project, day - timedelta(days=8))
    assert services.schedule_project_inactivity_reminders() == 1
    old.save()
    assert services.schedule_project_inactivity_reminders() == 0
    fresh = fact(user, project, day)
    assert services.schedule_project_inactivity_reminders() == 0
    assert not ProjectWorkItem.objects.filter(
        project=project, kind="OUTPUT_INACTIVITY", status="OPEN"
    ).exists()
    later = datetime.combine(day + timedelta(days=8), datetime.min.time(), BJ)
    assert services.schedule_project_inactivity_reminders(now=later) == 1
    assert ProjectWorkItem.objects.get(project=project, status="OPEN").evidence["fact_ids"] == [
        fresh.pk
    ]


def test_notice_retries_are_finite_and_visible_and_explicit_repair_reuses_event():
    user, manager, project = operating()
    maintain(user, project, "PAUSE", reason="等待排期")
    event = ProjectFlowEvent.objects.get(project=project, kind="MAINTENANCE_NOTICE")
    with patch(
        "modules.annotation.use_cases.project_maintenance.ProjectNotification.objects.create",
        side_effect=RuntimeError("notice down"),
    ):
        for _ in range(3):
            services.recover_project_maintenance_events()
    assert services.recover_project_maintenance_events() == 0
    history = services.project_maintenance_history(user, project.pk)
    failed = next(row for row in history["items"] if row["id"] == event.pk)
    assert failed["attempts"] == 3 and failed["status"] == "FAILED" and failed["can_retry"]
    services.retry_project_maintenance_event(manager, project.pk, event.pk)
    event.refresh_from_db()
    assert event.status == "COMPLETE"
    assert ProjectNotification.objects.filter(project=project).count() == 1
    services.retry_project_maintenance_event(manager, project.pk, event.pk)
    assert ProjectNotification.objects.filter(project=project).count() == 1


def test_actor_revocation_and_idempotency_conflict_preserve_state():
    user, _, project = operating()
    maintain(user, project, "PAUSE", reason="原原因", key="same")
    with pytest.raises(HttpError) as caught:
        maintain(user, project, "PAUSE", reason="不同原因", key="same")
    assert caught.value.status_code == 409
    type(user).objects.filter(pk=user.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        maintain(user, project, "RESUME")
    project.refresh_from_db()
    assert project.status == "PAUSED"


def test_granular_owner_actions_and_pending_acceptance_do_not_lock_maintenance(settings):
    from granular_helpers import grant_operation
    from granular_settlement_helpers import create_settlement_context
    from modules.iam.models import PermissionScope

    ctx = create_settlement_context(settings, suffix="maintenance")
    Project.objects.filter(pk=ctx.project.pk).update(flow_revision=7)
    ctx.batch.status = "SUBMITTED"
    ctx.batch.save()
    grant = grant_operation(ctx.person, "annotation.edit_project_basics", "self")
    detail = services.project_detail(ctx.actor, ctx.project.pk)
    assert set(detail["lifecycle_actions"]) == {
        "CONFIRM_OPERATING",
    }
    PermissionScope.objects.filter(pk=grant.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        maintain(ctx.actor, ctx.project, "CONFIRM_OPERATING")
    # Transaction-test flushes remove data-migration-only permissions in a reused test DB.
    from django.contrib.auth.models import Permission
    from django.contrib.contenttypes.models import ContentType

    Permission.objects.get_or_create(
        content_type=ContentType.objects.get_for_model(Project),
        codename="pause_project_execution",
        defaults={"name": "暂停执行"},
    )
    grant_operation(ctx.person, "annotation.pause_project_execution", "self")
    assert (
        maintain(ctx.actor, ctx.project, "PAUSE", reason="待审期间暂停")["project_status"]
        == "PAUSED"
    )
    ctx.batch.refresh_from_db()
    assert ctx.batch.status == "SUBMITTED"


@pytest.mark.django_db(transaction=True)
def test_concurrent_final_close_wins_over_waiting_output_recovery():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from django.db import close_old_connections, transaction

    user, _, project = operating()
    day = timezone.now().astimezone(BJ).date()
    with patch(
        "modules.annotation.use_cases.project_maintenance.timezone.now",
        return_value=datetime.combine(day - timedelta(days=1), datetime.min.time(), BJ),
    ):
        maintain(user, project, "PAUSE", reason="等待最终验收")
    fact(user, project, day)
    ready = Event()

    def restore():
        close_old_connections()
        ready.set()
        try:
            return services.restore_project_from_output(project.pk)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            locked = Project.objects.select_for_update().get(pk=project.pk)
            future = pool.submit(restore)
            assert ready.wait(5)
            locked.status = "CLOSED"
            locked.save(update_fields=["status"])
        assert future.result(timeout=10) is False
    project.refresh_from_db()
    assert project.status == "CLOSED"
    assert not ProjectFlowEvent.objects.filter(project=project, kind="OUTPUT_RECOVERY").exists()


def test_old_failed_followup_remains_visible_after_many_successful_syncs():
    user, _, project = operating()
    failure = ProjectFlowEvent.objects.create(
        project=project,
        actor=user,
        kind="MAINTENANCE_NOTICE",
        source_key="old-failure",
        status="FAILED",
        payload={"action": "PAUSE", "reason": "暂停"},
    )
    ProjectFlowEvent.objects.bulk_create(
        [
            ProjectFlowEvent(
                project=project,
                kind="OUTPUT_CHECK",
                source_key=f"new-check:{number}",
                status="COMPLETE",
            )
            for number in range(101)
        ]
    )
    assert failure.pk in {
        row["id"] for row in services.project_maintenance_history(user, project.pk)["items"]
    }


@pytest.mark.parametrize("action", ["PAUSE"])
def test_inactivity_work_stops_after_status_maintenance_and_keeps_basis(action):
    user, _, project = operating()
    now = timezone.now().astimezone(BJ)
    Project.objects.filter(pk=project.pk).update(first_started_at=now - timedelta(days=8))
    assert services.schedule_project_inactivity_reminders(now=now) == 1
    item = ProjectWorkItem.objects.get(project=project, kind="OUTPUT_INACTIVITY")
    basis = item.evidence["basis_date"]
    maintain(user, project, action, reason="维护")
    item.refresh_from_db()
    assert item.status == "DONE"
    assert item.evidence["basis_date"] == basis
    assert item.evidence["resolutions"][-1]["reason"] == "PROJECT_NOT_OPERATING"
    if action == "PAUSE":
        maintain(user, project, "RESUME")
        assert services.schedule_project_inactivity_reminders(now=now) == 1
        item.refresh_from_db()
        assert item.status == "OPEN"
        assert (
            ProjectWorkItem.objects.filter(project=project, kind="OUTPUT_INACTIVITY").count() == 1
        )
        assert services.schedule_project_inactivity_reminders(now=now) == 0


def test_successful_sync_checks_do_not_hide_maintenance_facts():
    user, _, project = operating()
    maintain(user, project, "PAUSE", reason="应保留的业务原因")
    fact_id = ProjectFlowEvent.objects.get(project=project, kind="MAINTENANCE").pk
    ProjectFlowEvent.objects.bulk_create(
        [
            ProjectFlowEvent(
                project=project,
                kind="OUTPUT_CHECK",
                source_key=f"completed-check:{number}",
                status="COMPLETE",
            )
            for number in range(101)
        ]
    )
    assert fact_id in {
        row["id"] for row in services.project_maintenance_history(user, project.pk)["items"]
    }


def test_inactivity_keeps_source_error_and_refreshes_same_gap_without_losing_history():
    user, _, project = operating()
    now = timezone.now().astimezone(BJ)
    Project.objects.filter(pk=project.pk).update(first_started_at=now - timedelta(days=9))
    services.schedule_project_inactivity_reminders(now=now)
    item = ProjectWorkItem.objects.get(project=project, kind="OUTPUT_INACTIVITY")
    assert item.evidence["error_code"] == "SOURCE_UNAVAILABLE"
    assert item.evidence["basis_kind"] == "FIRST_START_FALLBACK"
    assert "未能确认" in item.title
    original_basis = item.evidence["basis_date"]
    ProjectOutputConfiguration.objects.create(
        project=project, updated_by=user, source_status="CONFIGURED", logical_source_id="active"
    )
    assert services.schedule_project_inactivity_reminders(now=now) == 0
    item.refresh_from_db()
    assert item.evidence["error_code"] == ""
    assert item.evidence["logical_source_id"] == "active"
    maintain(user, project, "PAUSE", reason="等待客户")
    maintain(user, project, "RESUME")
    services.schedule_project_inactivity_reminders(now=now)
    fact(user, project, now.date())
    services.schedule_project_inactivity_reminders(now=now)
    item.refresh_from_db()
    assert item.status == "DONE"
    assert item.evidence["basis_date"] == original_basis
    assert item.evidence["resolutions"][0]["reason"] == "PROJECT_NOT_OPERATING"
    assert item.evidence["resolutions"][-1]["reason"] == "NEW_VALID_OUTPUT"
