from datetime import date, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.annotation import models, services
from modules.annotation.use_cases import output_sources
from modules.approval import services as approvals
from modules.iam.models import User
from modules.integration.dto.project_tables import OUTPUT_COLUMNS


@pytest.fixture
def request_fixture(sync_fixture, monkeypatch):
    from django.utils import timezone

    from modules.annotation import tasks

    f = sync_fixture
    monkeypatch.setattr(tasks.execute_output_sync_task, "delay", lambda *a: None)
    monkeypatch.setattr(
        timezone, "now", lambda: datetime(2026, 10, 14, 12, tzinfo=ZoneInfo("Asia/Shanghai"))
    )
    f.payload = lambda **extra: dict(
        version=1,
        date_from=date(2026, 9, 30),
        date_to=date(2026, 10, 14),
        idempotency_key=uuid4(),
        **extra,
    )
    return f


def test_request_public_services_exist():
    assert callable(getattr(services, "request_output_sync", None))
    assert callable(getattr(services, "review_output_sync", None))


@pytest.mark.parametrize("day,status", [(30, "QUEUED"), (29, "PENDING_APPROVAL")])
def test_beijing_inclusive_fifteen_day_boundary(request_fixture, day, status):
    f = request_fixture
    data = f.payload()
    data["date_from"] = date(2026, 9, day)
    result = services.request_output_sync(f.actor, f.project.pk, data)
    assert result["status"] == status
    job = models.ProjectOutputSyncJob.objects.get(pk=result["id"])
    assert job.authority_mode == ("APPROVAL" if day == 29 else "RECENT")
    assert job.approval_instance_id is not None if day == 29 else job.approval_instance_id is None


def test_idempotent_replay_and_changed_intent(request_fixture):
    f = request_fixture
    data = f.payload()
    first = services.request_output_sync(f.actor, f.project.pk, data)
    assert services.request_output_sync(f.actor, f.project.pk, data)["id"] == first["id"]
    data["date_from"] = date(2026, 10, 1)
    with pytest.raises(HttpError) as error:
        services.request_output_sync(f.actor, f.project.pk, data)
    assert error.value.status_code == 409


def test_active_job_blocks_new_request(request_fixture):
    f = request_fixture
    services.request_output_sync(f.actor, f.project.pk, f.payload())
    with pytest.raises(HttpError) as error:
        services.request_output_sync(f.actor, f.project.pk, f.payload())
    assert error.value.status_code == 409


@pytest.mark.parametrize(
    "start,end", [(date(2026, 10, 15), date(2026, 10, 15)), (date(2026, 10, 14), date(2026, 10, 1))]
)
def test_invalid_windows(request_fixture, start, end):
    f = request_fixture
    data = f.payload()
    data.update(date_from=start, date_to=end)
    with pytest.raises(HttpError) as error:
        services.request_output_sync(f.actor, f.project.pk, data)
    assert error.value.status_code == 422


@pytest.mark.parametrize(
    "project_status,work_types,expected_count",
    [
        ("TRIAL", ["试标", "标注"], 1),
        ("WAITING_QUOTE", ["试标", "标注"], 2),
        ("QUOTING", ["试标", "标注"], 2),
        ("WAITING_START", ["试标", "标注"], 2),
        ("RETROSPECTIVE", ["试标", "标注"], 2),
    ],
)
def test_pre_operating_rev7_project_with_configured_source_can_sync_output(
    request_fixture, monkeypatch, project_status, work_types, expected_count
):
    from modules.integration.dto.project_tables import ProjectTableSnapshot

    f = request_fixture
    f.project.flow_revision = 7
    f.project.status = project_status
    f.project.save(update_fields=["flow_revision", "status"])

    rows = tuple(
        f.row(工作类型=work_type, 日期=f"2026-10-{10 + index:02d}")
        for index, work_type in enumerate(work_types)
    )
    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *a, **kw: ProjectTableSnapshot(tuple(OUTPUT_COLUMNS), rows, True, "SOURCE", ()),
    )

    queued = services.request_output_sync(f.actor, f.project.pk, f.payload())
    assert queued["status"] == "QUEUED"

    result = services.execute_output_sync(queued["id"])
    assert result["status"] == "SUCCEEDED"
    assert result["processed_count"] == expected_count
    assert services.output_records(f.actor, f.project.pk, {})["count"] == expected_count

    f.project.refresh_from_db()
    assert f.project.status == project_status


def test_waiting_start_rev7_project_still_enforces_backfill_source_and_permission_guards(
    request_fixture, settings
):
    from tests.granular_helpers import create_ready_actor

    f = request_fixture
    f.project.flow_revision = 7
    f.project.status = "WAITING_START"
    f.project.save(update_fields=["flow_revision", "status"])

    outsider, _ = create_ready_actor(settings, suffix="waiting-start-outsider")
    with pytest.raises(PermissionDenied):
        services.request_output_sync(outsider, f.project.pk, f.payload())

    backfill_payload = {**f.payload(), "date_from": date(2026, 9, 29)}
    pending = services.request_output_sync(f.actor, f.project.pk, backfill_payload)
    assert pending["status"] == "PENDING_APPROVAL"

    services.save_output_source(f.actor, f.project.pk, {"version": 1, "table_url": ""})
    with pytest.raises(HttpError) as error:
        services.request_output_sync(f.actor, f.project.pk, {**f.payload(), "version": 2})
    assert error.value.status_code == 409


def test_stale_superuser_cannot_request(request_fixture):
    f = request_fixture
    f.actor.is_superuser = True
    User.objects.filter(pk=f.actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        services.request_output_sync(f.actor, f.project.pk, f.payload())


def test_backfill_no_read_until_review_and_selfreview_denied(request_fixture, monkeypatch):
    f = request_fixture
    monkeypatch.setattr(services, "execute_output_sync", lambda *a: pytest.fail("premature read"))
    data = f.payload()
    data["date_from"] = date(2026, 9, 29)
    job = services.request_output_sync(f.actor, f.project.pk, data)
    with pytest.raises(PermissionDenied):
        services.review_output_sync(
            f.actor, job["id"], {"version": 1, "decision": "APPROVE", "reason": ""}
        )
    assert (
        approvals.current_business_task(
            approval_type="PROJECT_OUTPUT_BACKFILL", object_id=job["id"]
        ).status
        == "PENDING"
    )


@pytest.mark.parametrize("scope", ["SOURCE", "FILE"])
def test_short_sheet_file_rows_clear_last_present_numeric(sync_fixture, scope):
    from modules.integration.use_cases.project_tables import _snapshot

    f = sync_fixture
    f.sync([f.row(有效产出量="8")])
    row = f.row().values
    headers = [key for key in OUTPUT_COLUMNS if key != "有效产出量"] + ["有效产出量"]
    snapshot = _snapshot([headers, [row.get(key) for key in headers[:-1]]], scope)
    f.sync(snapshot.rows, headers=snapshot.headers)
    fact = models.ProjectOutputFact.objects.get()
    assert fact.effective_quantity == 10
    assert fact.normalized_fields["有效产出量"] == "0"
    assert fact.raw_fields["有效产出量"] is None


def reviewer(settings, suffix="reviewer"):
    from django.contrib.auth.models import Permission
    from tests.granular_helpers import create_ready_actor

    actor, _ = create_ready_actor(settings, suffix=suffix)
    actor.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="review_project_output_backfill"
        )
    )
    return actor


def backfill(f):
    data = f.payload()
    data["date_from"] = date(2026, 9, 29)
    return services.request_output_sync(f.actor, f.project.pk, data)


def test_review_only_actor_sees_immutable_todo_and_approves(request_fixture, settings):
    f = request_fixture
    job = backfill(f)
    actor = reviewer(settings)
    todo = approvals.todos(actor)["items"][0]
    assert todo["type"] == "PROJECT_OUTPUT_BACKFILL" and todo["output_request_id"] == job["id"]
    detail = approvals.todo_detail(actor, todo["id"])
    assert detail["submitted_snapshot"]["date_from"] == "2026-09-29"
    with pytest.raises(PermissionDenied):
        services.output_records(actor, f.project.pk, {})
    result = approvals.review_todo(
        actor, todo["id"], {"version": 1, "decision": "APPROVE", "reason": ""}
    )
    assert result["status"] == "QUEUED"
    assert approvals.todos(actor, tab="HANDLED")["count"] == 1


def test_rejection_requires_reason_and_never_reads(request_fixture, settings, monkeypatch):
    f = request_fixture
    job = backfill(f)
    actor = reviewer(settings)
    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *a, **kw: pytest.fail("read rejected"),
    )
    with pytest.raises(HttpError) as error:
        services.review_output_sync(
            actor, job["id"], {"version": 1, "decision": "RETURN", "reason": ""}
        )
    assert error.value.status_code == 422
    result = services.review_output_sync(
        actor, job["id"], {"version": 1, "decision": "RETURN", "reason": "日期不符"}
    )
    assert result["status"] == "REJECTED"
    assert services.execute_output_sync(job["id"])["status"] == "REJECTED"


def test_review_cannot_change_dates(request_fixture, settings):
    f = request_fixture
    job = backfill(f)
    with pytest.raises(HttpError) as error:
        services.review_output_sync(
            reviewer(settings),
            job["id"],
            {"version": 1, "decision": "APPROVE", "reason": "", "date_from": "2026-10-01"},
        )
    assert error.value.status_code == 422


def test_bypass_is_separate_and_rechecked_at_worker_start(request_fixture, monkeypatch):
    from django.contrib.auth.models import Permission

    f = request_fixture
    permission = Permission.objects.get(
        content_type__app_label="annotation", codename="bypass_project_output_backfill"
    )
    f.actor.user_permissions.add(permission)
    job = backfill(f)
    assert job["status"] == "QUEUED"
    f.actor.user_permissions.remove(permission)
    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *a, **kw: pytest.fail("revoked bypass read"),
    )
    assert services.execute_output_sync(job["id"])["error_code"] == "permission_denied"


def test_disable_cancels_pending_and_finishes_approval(request_fixture):
    f = request_fixture
    job = backfill(f)
    services.save_output_source(f.actor, f.project.pk, {"version": 1, "table_url": ""})
    saved = models.ProjectOutputSyncJob.objects.get(pk=job["id"])
    assert saved.status == "CANCELED"
    assert (
        approvals.current_business_task(
            approval_type="PROJECT_OUTPUT_BACKFILL", object_id=saved.pk
        ).status
        == "CANCELED"
    )


def test_minimal_detail_does_not_require_generic_read(request_fixture):
    f = request_fixture
    result = services.output_project_detail(f.actor, f.project.pk)
    assert result["logical_source_id"] == f.config.logical_source_id
    assert result["recent_date_from"] == date(2026, 9, 30)
    assert result["today"] == date(2026, 10, 14)
    assert not result["can_bypass_backfill"]
    assert not ({"locator", "file_id", "table_url"} & set(result))


def test_broker_failure_recorded_and_recovery_budget_finite(
    request_fixture, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation import tasks

    f = request_fixture
    monkeypatch.setattr(
        tasks.execute_output_sync_task,
        "delay",
        lambda *a: (_ for _ in ()).throw(RuntimeError("secret token")),
    )
    with django_capture_on_commit_callbacks(execute=True):
        job = services.request_output_sync(f.actor, f.project.pk, f.payload())
    saved = models.ProjectOutputSyncJob.objects.get(pk=job["id"])
    assert saved.dispatch_status == "FAILED" and saved.dispatch_attempt == 1
    for _ in range(5):
        with django_capture_on_commit_callbacks(execute=True):
            services.recover_output_sync_jobs(stale_seconds=0)
    saved.refresh_from_db()
    assert saved.status == "FAILED" and saved.dispatch_attempt == 4
    assert saved.error_code == "retry_exhausted"


def test_recovery_resumes_started_old_source_and_fences_original(request_fixture, monkeypatch):
    from datetime import timedelta

    from django.utils import timezone

    f = request_fixture
    j = f.job()
    j.status = "RUNNING"
    j.started_at = timezone.now()
    j.attempt = 1
    j.lease_token = "original"
    j.lease_expires_at = timezone.now() - timedelta(seconds=1)
    j.save()
    models.ProjectOutputConfiguration.objects.filter(pk=f.config.pk).update(
        source_status="DISABLED", version=2
    )
    assert services.recover_output_sync_jobs(stale_seconds=0) == 1
    j.refresh_from_db()
    assert j.status == "QUEUED" and j.started_at and j.lease_token != "original" and j.attempt == 1
    from modules.integration.dto.project_tables import ProjectTableSnapshot

    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *a, **kw: ProjectTableSnapshot(
            tuple(OUTPUT_COLUMNS), (f.row(),), True, "SOURCE", ()
        ),
    )
    assert services.execute_output_sync(j.pk)["status"] == "SUCCEEDED"


def test_scheduling_deduplicates_slot_and_friday_is_new_read(request_fixture):
    from django.utils import timezone

    assert services.schedule_output_sync(slot="DAILY", at=timezone.now()) == 1
    j = models.ProjectOutputSyncJob.objects.get()
    assert j.actor_id is None and j.authority_mode == "SYSTEM"
    assert services.schedule_output_sync(slot="DAILY", at=timezone.now()) == 0
    j.status = "SUCCEEDED"
    j.save()
    assert services.schedule_output_sync(slot="DAILY", at=timezone.now()) == 0
    assert services.schedule_output_sync(slot="FRIDAY", at=timezone.now()) == 1


def test_notification_sanitized_idempotent_and_recipient_scoped(request_fixture, settings):
    f = request_fixture
    actor = reviewer(settings)
    j = f.sync([f.row(产出量="bad")])
    services.notify_output_sync(j.pk)
    services.notify_output_sync(j.pk)
    notice = services.output_notices(f.actor, {})["items"][0]
    assert notice["summary"]["job_id"] == j.pk
    assert not (
        {"raw_fields", "reason", "normalized_fields", "trial_cost"} & set(notice["summary"])
    )
    assert f.person.employee_no not in str(notice["summary"])
    assert services.output_notices(actor, {})["count"] == 1
    services.read_output_notice(f.actor, notice["id"])
    assert services.output_notices(f.actor, {})["unread_count"] == 0
    other = User.objects.create(username="unrelated")
    assert services.output_notices(other, {})["count"] == 0
    with pytest.raises(HttpError):
        services.read_output_notice(other, notice["id"])
    j.refresh_from_db()
    assert j.status == "FAILED" and j.notification_status == "SENT"


def test_frozen_recent_classification_survives_queue_delay(request_fixture, monkeypatch):
    from django.utils import timezone

    from modules.integration.dto.project_tables import ProjectTableSnapshot

    f = request_fixture
    job = services.request_output_sync(f.actor, f.project.pk, f.payload())
    monkeypatch.setattr(
        timezone, "now", lambda: datetime(2026, 10, 20, 12, tzinfo=ZoneInfo("Asia/Shanghai"))
    )
    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *a, **kw: ProjectTableSnapshot(
            tuple(OUTPUT_COLUMNS), (f.row(),), True, "SOURCE", ()
        ),
    )
    assert services.execute_output_sync(job["id"])["status"] == "SUCCEEDED"


def test_bypass_revocation_during_read_preserves_existing_fact(request_fixture, monkeypatch):
    from django.contrib.auth.models import Permission

    from modules.integration.dto.project_tables import ProjectTableSnapshot

    f = request_fixture
    f.sync([f.row()])
    perm = Permission.objects.get(
        content_type__app_label="annotation", codename="bypass_project_output_backfill"
    )
    f.actor.user_permissions.add(perm)
    job = backfill(f)

    def read(*a, **kw):
        f.actor.user_permissions.remove(perm)
        return ProjectTableSnapshot(
            tuple(OUTPUT_COLUMNS), (f.row(产出量="999"),), True, "SOURCE", ()
        )

    monkeypatch.setattr(output_sources.integration, "read_project_table_source", read)
    assert services.execute_output_sync(job["id"])["error_code"] == "permission_denied"
    assert str(models.ProjectOutputFact.objects.get().output_quantity) == "10.000000"


@pytest.mark.parametrize(
    "code,retry",
    [
        ("permission_denied", False),
        ("source_permission_denied", False),
        ("feishu_unavailable", True),
        ("feishu_rejected", False),
        ("feishu_app_not_configured", False),
        ("feishu_credentials_invalid", False),
        ("feishu_rate_limited", True),
        ("unknown secret", False),
    ],
)
def test_safe_source_error_retains_actionable_code_and_retry_class(
    request_fixture, monkeypatch, code, retry
):
    from modules.integration import services as integration

    f = request_fixture
    job = services.request_output_sync(f.actor, f.project.pk, f.payload())
    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *a, **kw: (_ for _ in ()).throw(integration.ProjectTableSourceError(code)),
    )
    result = services.run_output_sync_job(job["id"])
    saved = models.ProjectOutputSyncJob.objects.get(pk=job["id"])
    assert result["error_code"] == ("source_unavailable" if code == "unknown secret" else code)
    assert saved.status == ("QUEUED" if retry else "FAILED")


def test_notification_failure_does_not_change_sync_and_exhausts(request_fixture, monkeypatch):
    from modules.annotation.use_cases import output_notifications

    f = request_fixture
    j = f.sync([f.row(产出量="bad")])
    monkeypatch.setattr(
        output_notifications.ProjectOutputNotice.objects,
        "get_or_create",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("secret")),
    )
    for _ in range(6):
        services.notify_output_sync(j.pk)
    j.refresh_from_db()
    assert j.status == "FAILED" and j.notification_status == "EXHAUSTED"
    assert j.notification_attempt == 4
    assert not models.ProjectOutputNotice.objects.exists()


def test_recovery_dispatch_waits_for_commit(
    request_fixture, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation import tasks

    f = request_fixture
    j = f.job()
    called = []
    monkeypatch.setattr(tasks.execute_output_sync_task, "delay", lambda pk: called.append(pk))
    with django_capture_on_commit_callbacks(execute=True):
        assert services.recover_output_sync_jobs(stale_seconds=0) == 1
        assert called == []
    assert called == [j.pk]


@pytest.mark.parametrize("stale_seconds", [0, 300])
def test_overlapping_recovery_publishes_last_dispatch_only_once(
    request_fixture, monkeypatch, django_capture_on_commit_callbacks, stale_seconds
):
    from modules.annotation import tasks

    job = request_fixture.job()
    job.dispatch_attempt, job.dispatch_status = 3, "FAILED"
    job.save()
    sent = []
    monkeypatch.setattr(tasks.execute_output_sync_task, "delay", sent.append)
    with django_capture_on_commit_callbacks(execute=False) as pending:
        assert services.recover_output_sync_jobs(stale_seconds=stale_seconds) == 1
        # Zero delay deliberately forces a newer reservation before the old callback.
        assert services.recover_output_sync_jobs(stale_seconds=stale_seconds) == int(
            not stale_seconds
        )
    for publish in pending:
        publish()
        publish()  # Duplicate delivery of the same callback cannot consume another slot.
    job.refresh_from_db()
    assert sent == [job.pk]
    assert (job.status, job.dispatch_status, job.dispatch_attempt) == ("QUEUED", "SENT", 4)


@pytest.mark.django_db(transaction=True)
def test_recovery_reservation_is_visible_to_another_connection_before_publish(
    request_fixture, monkeypatch
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from django.db import connections

    from modules.annotation import tasks
    from modules.annotation.use_cases import output_dispatch

    job = request_fixture.job()
    sent = []
    monkeypatch.setattr(tasks.execute_output_sync_task, "delay", sent.append)
    publish = output_dispatch.enqueue_output_sync
    committed, release = Event(), Event()

    def paused(job_id, **kwargs):
        committed.set()
        assert release.wait(10)
        return publish(job_id, **kwargs)

    def recover():
        try:
            return services.recover_output_sync_jobs()
        finally:
            connections.close_all()

    monkeypatch.setattr(output_dispatch, "enqueue_output_sync", paused)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(recover)
        try:
            assert committed.wait(10)
            assert services.recover_output_sync_jobs() == 0
        finally:
            release.set()
        assert first.result(timeout=10) == 1
    assert sent == [job.pk]


def test_notification_last_queued_dispatch_cannot_remain_forever(request_fixture):
    from datetime import timedelta

    from django.utils import timezone

    f = request_fixture
    j = f.sync([f.row(产出量="bad")])
    j.notification_status = "QUEUED"
    j.notification_attempt = 4
    j.notification_dispatched_at = timezone.now() - timedelta(seconds=400)
    j.save()
    services.recover_output_notifications()
    j.refresh_from_db()
    assert j.notification_status == "EXHAUSTED"


def test_original_worker_late_commit_fenced_by_recovery(
    request_fixture, monkeypatch, django_capture_on_commit_callbacks
):
    from datetime import timedelta

    from django.utils import timezone

    from modules.integration.dto.project_tables import ProjectTableSnapshot

    f = request_fixture
    j = f.job()

    def read(*args, **kwargs):
        models.ProjectOutputSyncJob.objects.filter(pk=j.pk).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        services.recover_output_sync_jobs(stale_seconds=0)
        return ProjectTableSnapshot(
            tuple(OUTPUT_COLUMNS), (f.row(产出量="999"),), True, "SOURCE", ()
        )

    monkeypatch.setattr(output_sources.integration, "read_project_table_source", read)
    with django_capture_on_commit_callbacks(execute=True):
        result = services.execute_output_sync(j.pk)
    assert result["status"] == "QUEUED"
    assert not models.ProjectOutputFact.objects.exists()


def test_run_retry_budget_never_resets_and_last_failure_notifies(
    request_fixture, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration import services as integration

    f = request_fixture
    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *a, **kw: (_ for _ in ()).throw(
            integration.ProjectTableSourceError("feishu_unavailable")
        ),
    )
    with django_capture_on_commit_callbacks(execute=True):
        job = services.request_output_sync(f.actor, f.project.pk, f.payload())
    for attempt in range(1, 5):
        with django_capture_on_commit_callbacks(execute=True):
            services.run_output_sync_job(job["id"])
        saved = models.ProjectOutputSyncJob.objects.get(pk=job["id"])
        assert saved.attempt == attempt
        if attempt < 4:
            assert saved.status == "QUEUED"
            with django_capture_on_commit_callbacks(execute=True):
                services.recover_output_sync_jobs(stale_seconds=0)
        else:
            assert saved.status == "FAILED" and saved.notification_status == "SENT"
    assert services.output_notices(f.actor, {})["count"] == 1


def test_new_output_operations_register_only_and_no_conversion_grants(db):
    from django.contrib.auth.models import Group, Permission

    from modules.iam.models import AuthorizationBinding, PermissionScope, RoleProfile
    from modules.iam.use_cases.permission_conversion import converter_coverage, mapped_operations

    codes = {
        "annotation.view_project_output",
        "annotation.sync_project_output",
        "annotation.review_project_output_backfill",
        "annotation.bypass_project_output_backfill",
    }
    assert codes <= set(converter_coverage()["manual_only_operations"])
    assert not codes.intersection(converter_coverage()["implemented_operations"])
    assert all(
        not codes.intersection(code for code, _ in mapped_operations(legacy, scope, "allow"))
        for legacy in ("annotation.change_project", "annotation.manage_all_projects")
        for scope in ("self", "all")
    )
    perms = Permission.objects.filter(
        content_type__app_label="annotation", codename__in=[c.split(".")[1] for c in codes]
    )
    assert perms.count() == 4
    assert not Group.objects.filter(permissions__in=perms).exists()
    assert not RoleProfile.objects.filter(permissions__in=perms).exists()
    assert not PermissionScope.objects.filter(permission__in=perms).exists()
    assert not AuthorizationBinding.objects.exists()


def test_granular_sync_all_does_not_imply_bypass_and_review_only_works(request_fixture, settings):
    from tests.granular_helpers import attach_company_fixture, create_ready_actor, grant_operation

    from modules.iam.models import BusinessPermissionCutover

    f = request_fixture
    attach_company_fixture(f.person)
    actor, person = create_ready_actor(settings, suffix="granular-review")
    attach_company_fixture(person)
    grant_operation(f.person, "annotation.sync_project_output", "all")
    grant_operation(person, "annotation.review_project_output_backfill", "all")
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    job = backfill(f)
    assert job["status"] == "PENDING_APPROVAL"
    assert approvals.todos(actor)["count"] == 1
    assert (
        services.review_output_sync(
            actor, job["id"], {"version": 1, "decision": "APPROVE", "reason": ""}
        )["status"]
        == "QUEUED"
    )


def test_pa_self_scope_request_and_cross_project_key_reuse_rejected(request_fixture):
    f = request_fixture
    models.Project.objects.filter(pk=f.project.pk).update(pm=None)
    f.project.role_assignments.create(role="PA", person=f.person)
    data = f.payload()
    job = services.request_output_sync(f.actor, f.project.pk, data)
    other = models.Project.objects.create(
        project_code="other-own", project_name="Other", customer=f.project.customer
    )
    other.role_assignments.create(role="PA", person=f.person)
    with pytest.raises(HttpError) as error:
        services.request_output_sync(f.actor, other.pk, data)
    assert error.value.status_code == 409
    assert models.ProjectOutputSyncJob.objects.get(pk=job["id"]).project_id == f.project.pk


def test_scheduled_active_project_does_not_block_others(request_fixture):
    from django.utils import timezone

    f = request_fixture
    f.job()
    other = models.Project.objects.create(
        project_code="scheduled-other", project_name="Other", customer=f.project.customer
    )
    config = f.config
    config.pk = None
    config.project = other
    config.save()
    assert services.schedule_output_sync(slot="DAILY", at=timezone.now()) == 1
    assert models.ProjectOutputSyncJob.objects.filter(project=other, trigger="SCHEDULED").exists()


def test_beat_schedule_shanghai_daily_and_friday(settings):
    assert settings.CELERY_TIMEZONE == "Asia/Shanghai"
    assert settings.CELERY_BEAT_SCHEDULE["output-sync-daily"]["schedule"]._orig_hour == 0
    friday = settings.CELERY_BEAT_SCHEDULE["output-sync-friday"]["schedule"]
    assert friday._orig_hour == 13 and friday._orig_day_of_week == 5


def test_minimal_project_detail_authorization_has_bounded_queries(request_fixture):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    f = request_fixture
    with CaptureQueriesContext(connection) as captured:
        services.output_project_detail(f.actor, f.project.pk)
    assert len(captured) <= 35


def test_ninja_request_detail_review_and_notice_contracts(request_fixture, settings):
    from ninja.testing import TestClient

    from modules.annotation.output_api import router
    from modules.approval.api import router as approval_router

    f = request_fixture
    client = TestClient(router)
    detail = client.get(f"/output-projects/{f.project.pk}", auth=f.actor)
    assert detail.status_code == 200
    assert detail.json()["today"] == "2026-10-14"
    payload = f.payload()
    payload["date_from"] = date(2026, 9, 29)
    payload = {
        k: v.isoformat() if isinstance(v, date) else str(v) if k == "idempotency_key" else v
        for k, v in payload.items()
    }
    response = client.post(
        f"/projects/{f.project.pk}/output-sync-requests", json=payload, auth=f.actor
    )
    assert response.status_code == 200 and response.json()["authority_mode"] == "APPROVAL"
    actor = reviewer(settings)
    approval_client = TestClient(approval_router)
    todos = approval_client.get("todos", auth=actor)
    assert todos.status_code == 200
    task_id = todos.json()["items"][0]["id"]
    snapshot = approval_client.get(f"todos/{task_id}", auth=actor)
    assert (
        snapshot.status_code == 200
        and snapshot.json()["output_request"]["id"] == response.json()["id"]
    )
    result = approval_client.post(
        f"todos/{task_id}/review",
        json={"version": 1, "decision": "APPROVE", "reason": ""},
        auth=actor,
    )
    assert result.status_code == 200 and result.json()["status"] == "QUEUED"
    assert client.get("/output-notices", auth=f.actor).status_code == 200


def test_source_replacement_cancels_queued_but_running_frozen_config_survives(
    request_fixture, monkeypatch
):
    from datetime import timedelta

    from django.utils import timezone

    from modules.integration.dto.project_tables import ProjectTableSnapshot

    f = request_fixture
    j = f.job()
    j.status = "RUNNING"
    j.started_at = timezone.now()
    j.lease_token = "old-worker"
    j.lease_expires_at = timezone.now() - timedelta(seconds=1)
    j.save()
    frozen = j.frozen_source
    services.save_output_source(f.actor, f.project.pk, {"version": 1, "table_url": ""})
    j.refresh_from_db()
    assert j.status == "RUNNING" and j.frozen_source == frozen
    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *a, **kw: ProjectTableSnapshot(
            tuple(OUTPUT_COLUMNS), (f.row(),), True, "SOURCE", ()
        ),
    )
    assert services.execute_output_sync(j.pk)["status"] == "SUCCEEDED"
    assert models.ProjectOutputFact.objects.get().logical_source_id == j.logical_source_id


def test_source_only_todo_union_is_empty_without_generic_read(request_fixture):
    from django.contrib.auth.models import Permission

    actor = User.objects.create(username="source-configuration-only")
    actor.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="view_project_output_configuration"
        )
    )
    assert approvals.todos(actor, tab="INITIATED")["count"] == 0
    assert approvals.todos(actor)["count"] == 0


def test_replacement_collection_status_only_current_logical_source(request_fixture, monkeypatch):
    from types import SimpleNamespace

    f = request_fixture
    f.sync([f.row()])
    monkeypatch.setattr(
        output_sources.integration,
        "resolve_project_output_source",
        lambda *a: SimpleNamespace(
            kind="SHEETS", document_id="replacement", table_id="tab2", view_id=""
        ),
    )
    result = services.save_output_source(
        f.actor,
        f.project.pk,
        {"version": 1, "table_url": "https://tenant.feishu.cn/sheets/replacement?sheet=tab2"},
    )
    assert result["logical_source_id"] != f.config.logical_source_id
    assert result["collection_status"] == "NOT_CONNECTED"
    assert services.output_sources(f.actor)["items"][0]["collection_status"] == "NOT_CONNECTED"


def test_notice_list_reuses_authorization_across_projects(request_fixture):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    f = request_fixture
    for n in range(20):
        project = models.Project.objects.create(
            project_code=f"NOTICE-{n}",
            project_name=f"Notice{n}",
            customer=f.project.customer,
        )
        project.role_assignments.create(role="PA", person=f.person)
        job = models.ProjectOutputSyncJob.objects.create(
            project=project,
            actor=f.actor,
            date_from=date(2026, 10, 1),
            date_to=date(2026, 10, 14),
            status="FAILED",
            source_version=1,
            logical_source_id=f"notice-{n}",
        )
        models.ProjectOutputNotice.objects.create(
            job=job, recipient=f.actor, summary={"job_id": job.pk, "status": "FAILED"}
        )
    with CaptureQueriesContext(connection) as captured:
        result = services.output_notices(f.actor, {})
    assert result["count"] == 20 and len(result["items"]) == 20
    assert all(row["can_view_task"] for row in result["items"])
    assert len(captured) <= 35


def test_notification_fanout_prefetches_roles_once_and_deduplicates_dual_roles(
    request_fixture, settings
):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from tests.granular_helpers import create_ready_actor

    f = request_fixture
    f.project.pm = None
    f.project.save(update_fields=["pm"])
    recipients = [f.actor.pk]
    people = [f.person]
    for number in range(3):
        actor, person = create_ready_actor(settings, suffix=f"notice-pa-{number}")
        recipients.append(actor.pk)
        people.append(person)
    create_ready_actor(settings, suffix="notice-outsider")
    for person in people:
        f.project.role_assignments.create(role="PA", person=person)
        f.project.role_assignments.create(role="QA", person=person)
    job = f.job()
    job.status = "FAILED"
    job.save(update_fields=["status"])
    with CaptureQueriesContext(connection) as captured:
        result = services.notify_output_sync(job.pk)
    assert result == {"delivered": 4}
    assert sorted(
        models.ProjectOutputNotice.objects.filter(job=job).values_list("recipient_id", flat=True)
    ) == sorted(recipients)
    role_queries = [q for q in captured if '"annotation_projectroleassignment"' in q["sql"]]
    assert len(role_queries) == 1


@pytest.mark.parametrize("view_scope", ["self", "all_except_self"])
def test_notice_task_action_uses_current_fact_scope(request_fixture, settings, view_scope):
    from tests.granular_helpers import attach_company_fixture, grant_operation

    from modules.annotation.use_cases.output_access import REVIEW, VIEW
    from modules.iam.models import BusinessPermissionCutover

    f = request_fixture
    attach_company_fixture(f.person)
    view = grant_operation(f.person, VIEW, "all" if view_scope == "all_except_self" else "self")
    deny_self = (
        grant_operation(f.person, VIEW, "self", effect="deny")
        if view_scope == "all_except_self"
        else None
    )
    grant_operation(f.person, REVIEW, "all")
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    other = models.Project.objects.create(
        project_code="NOTICE-OTHER", project_name="Other", customer=f.project.customer
    )
    jobs = []
    for project in (f.project, other):
        job = models.ProjectOutputSyncJob.objects.create(
            project=project,
            actor=f.actor,
            date_from=date(2026, 10, 1),
            date_to=date(2026, 10, 14),
            status="FAILED",
            source_version=1,
            logical_source_id=f"notice-scope-{project.pk}",
        )
        models.ProjectOutputNotice.objects.create(
            job=job, recipient=f.actor, summary={"job_id": job.pk, "status": "FAILED"}
        )
        jobs.append(job)

    def flags():
        page = services.output_notices(f.actor, {})
        assert page["count"] == 2
        return {row["summary"]["job_id"]: row["can_view_task"] for row in page["items"]}

    expected = [view_scope == "self", view_scope == "all_except_self"]
    assert flags() == dict(zip((job.pk for job in jobs), expected, strict=True))
    for job, allowed in zip(jobs, expected, strict=True):
        if allowed:
            assert services.output_job_detail(f.actor, job.pk, {})["job"]["id"] == job.pk
        else:
            with pytest.raises(PermissionDenied):
                services.output_job_detail(f.actor, job.pk, {})
    if deny_self:
        deny_self.delete()
    view.scope = "all"
    view.save(update_fields=["scope"])
    assert all(flags().values())
    view.scope = "self"
    view.save(update_fields=["scope"])
    assert flags() == {jobs[0].pk: True, jobs[1].pk: False}
    view.effect = "deny"
    view.scope = "all"
    view.save(update_fields=["effect", "scope"])
    assert not any(flags().values())
    view.delete()
    assert not any(flags().values())  # REVIEW-only still receives both notices.
    notice = services.output_notices(f.actor, {})["items"][0]
    services.read_output_notice(f.actor, notice["id"])
    assert services.output_notices(f.actor, {})["unread_count"] == 1


def test_request_classification_and_requested_at_share_one_instant(request_fixture, monkeypatch):
    from django.utils import timezone

    f = request_fixture
    original = models.ProjectOutputSyncJob.objects.create

    def create(**kwargs):
        monkeypatch.setattr(
            timezone, "now", lambda: datetime(2026, 10, 15, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        )
        return original(**kwargs)

    monkeypatch.setattr(models.ProjectOutputSyncJob.objects, "create", create)
    job = services.request_output_sync(f.actor, f.project.pk, f.payload())
    assert job["authority_mode"] == "RECENT"
    assert job["requested_at"].astimezone(ZoneInfo("Asia/Shanghai")).date() == date(2026, 10, 14)


def test_failed_final_queued_notification_does_not_exceed_budget(request_fixture, monkeypatch):
    from modules.annotation.use_cases import output_notifications

    f = request_fixture
    j = f.sync([f.row(产出量="bad")])
    j.notification_status = "QUEUED"
    j.notification_attempt = 4
    j.save()
    monkeypatch.setattr(
        output_notifications.ProjectOutputNotice.objects,
        "get_or_create",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("secret")),
    )
    services.notify_output_sync(j.pk)
    services.recover_output_notifications()
    j.refresh_from_db()
    assert j.notification_attempt == 4 and j.notification_status == "EXHAUSTED"


def test_background_notification_recipients_use_batched_iam_context(request_fixture):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    f = request_fixture
    User.objects.bulk_create([User(username=f"notice-unrelated-{i}") for i in range(50)])
    j = f.sync([f.row(产出量="bad")])
    with CaptureQueriesContext(connection) as captured:
        result = services.notify_output_sync(j.pk)
    assert result["delivered"] == 1
    assert len(captured) <= 45


@pytest.mark.parametrize("granular", [False, True])
def test_batch_notice_authorization_matches_fresh_single_actor_policy(
    request_fixture, settings, granular
):
    from tests.granular_helpers import attach_company_fixture, create_ready_actor, grant_operation

    from modules.annotation.use_cases.output_access import BYPASS, REVIEW, output_authorization
    from modules.iam import services as iam
    from modules.iam.models import BusinessPermissionCutover

    f = request_fixture
    actor, person = create_ready_actor(settings, suffix="notice-batch-policy")
    attach_company_fixture(f.person)
    attach_company_fixture(person)
    if granular:
        grant_operation(person, REVIEW, "all")
        grant_operation(person, REVIEW, "self", effect="deny")
        grant_operation(person, BYPASS, "self")
        BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    else:
        from django.contrib.auth.models import Permission

        actor.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="annotation", codename="review_project_output_backfill"
            )
        )
    inactive = User.objects.create(username="notice-inactive", is_active=False, is_superuser=True)
    principal = User.objects.create(
        username="notice-principal", is_integration_principal=True, password="!unusable"
    )
    candidates = {row["user_id"]: row for row in iam.output_notification_candidates()}
    assert inactive.pk not in candidates and principal.pk not in candidates
    single = output_authorization(actor)
    batch = candidates[actor.pk]
    assert batch["person_id"] == single["person_id"]
    assert batch["reviewer_eligible"] == single["reviewer_eligible"]
    assert {code: batch["scopes"][code] for code in (REVIEW, BYPASS)} == {
        code: single["scopes"][code] for code in (REVIEW, BYPASS)
    }
    actor.is_superuser = True
    User.objects.filter(pk=actor.pk).update(is_active=False)
    assert actor.pk not in {row["user_id"] for row in iam.output_notification_candidates()}


def test_transient_failure_keeps_active_reservation_before_wrapper_followup(
    request_fixture, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration import services as integration

    f = request_fixture
    with django_capture_on_commit_callbacks(execute=True):
        first = services.request_output_sync(f.actor, f.project.pk, f.payload())
    original = services.execute_output_sync
    observed = {}

    def fail_then_attempt_new_request(job_id):
        result = original(job_id)
        observed["core_status"] = models.ProjectOutputSyncJob.objects.get(pk=job_id).status
        try:
            observed["new_request"] = services.request_output_sync(
                f.actor, f.project.pk, f.payload()
            )["id"]
        except HttpError as error:
            observed["request_status"] = error.status_code
        return result

    monkeypatch.setattr(services, "execute_output_sync", fail_then_attempt_new_request)
    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *a, **kw: (_ for _ in ()).throw(
            integration.ProjectTableSourceError("feishu_unavailable")
        ),
    )
    with django_capture_on_commit_callbacks(execute=True):
        result = services.run_output_sync_job(first["id"])
    assert observed == {"core_status": "QUEUED", "request_status": 409}
    saved = models.ProjectOutputSyncJob.objects.get(pk=first["id"])
    assert result["status"] == saved.status == "QUEUED"
    assert saved.attempt == 1 and saved.dispatch_attempt == 1
    assert saved.started_at and saved.finished_at is None and not saved.lease_token
    assert not models.ProjectOutputNotice.objects.exists()
    with django_capture_on_commit_callbacks(execute=True):
        assert services.recover_output_sync_jobs(stale_seconds=0) == 1
    saved.refresh_from_db()
    assert saved.status == "QUEUED" and saved.attempt == 1 and saved.dispatch_attempt == 2
    assert models.ProjectOutputSyncJob.objects.count() == 1


def test_retry_exhaustion_keeps_original_source_error(request_fixture):
    from modules.annotation.use_cases.output_dispatch import terminal_failure

    f = request_fixture
    result = services.request_output_sync(f.actor, f.project.pk, f.payload())
    job = models.ProjectOutputSyncJob.objects.get(pk=result["id"])
    job.error_code = "feishu_unavailable"
    job.attempt = 4
    terminal_failure(job)
    job.refresh_from_db()
    assert job.status == "FAILED"
    assert job.error_code == "feishu_unavailable"
    assert job.finished_at is not None


@pytest.mark.parametrize("replay", [False, True])
def test_notification_active_last_attempt(
    request_fixture, monkeypatch, django_capture_on_commit_callbacks, replay
):
    from modules.annotation import tasks
    from modules.annotation.use_cases import output_dispatch

    f = request_fixture
    j = f.sync([f.row(产出量="bad")])
    assert j.status in ("FAILED", "PARTIAL")
    attempts = []

    def delayed(pk):
        attempts.append(pk)
        if len(attempts) <= 3:
            raise ConnectionError("simulated broker outage")

    monkeypatch.setattr(tasks.notify_output_sync_task, "delay", delayed)
    for _ in range(3):
        assert not output_dispatch.enqueue_output_notification(j.pk)
    assert output_dispatch.enqueue_output_notification(j.pk)
    j.refresh_from_db()
    assert j.notification_status == "QUEUED" and j.notification_attempt == 4
    if replay:
        with django_capture_on_commit_callbacks(execute=True):
            services.run_output_sync_job(j.pk)
    result = services.notify_output_sync(attempts[3])
    j.refresh_from_db()
    assert result["delivered"] == 1
    assert j.notification_status == "SENT"
    assert models.ProjectOutputNotice.objects.filter(job=j).count() == 1
