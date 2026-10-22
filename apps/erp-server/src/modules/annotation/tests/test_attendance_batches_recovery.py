from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from ninja.errors import HttpError

from modules.annotation import models, services
from modules.integration import services as integration

from .test_attendance_batches import batch_fixture as _batch_fixture
from .test_monthly_attendance import attendance_fixture as _attendance_fixture

batch_fixture = _batch_fixture
attendance_fixture = _attendance_fixture


def queued(f):
    return services.create_attendance_batch(
        f.actor,
        {
            "month": "2026-09",
            "source_url": "https://tenant.feishu.cn/sheets/doc?sheet=tab",
            "idempotency_key": str(uuid4()),
        },
    )


def test_duplicate_tasks_read_once_and_frozen_rows_cannot_be_replaced(batch_fixture, monkeypatch):
    f = batch_fixture
    batch = queued(f)
    services.read_attendance_batch(batch["id"])
    monkeypatch.setattr(
        integration, "read_attendance_sheet_source", lambda *_: pytest.fail("reread")
    )
    services.read_attendance_batch(batch["id"])
    assert models.AttendanceBatchRow.objects.filter(batch_id=batch["id"]).count() == 2
    assert models.AttendanceBatch.objects.get(pk=batch["id"]).attempt == 1


def test_source_failure_retries_three_times_without_persisting_error_body(
    batch_fixture, monkeypatch
):
    f = batch_fixture
    batch = queued(f)

    def fail(*_):
        raise integration.ProjectTableSourceError("payroll-secret-8899 token=secret")

    monkeypatch.setattr(integration, "read_attendance_sheet_source", fail)
    assert [services.read_attendance_batch(batch["id"])["read_status"] for _ in range(4)] == [
        "QUEUED",
        "QUEUED",
        "FAILED",
        "FAILED",
    ]
    model = models.AttendanceBatch.objects.get(pk=batch["id"])
    assert model.attempt == 3 and model.error_code == "source_read_failed"
    assert "secret" not in str(services.attendance_batch_detail(f.actor, batch["id"]))
    assert not model.rows.exists()


def test_dispatch_failure_is_recovered_bounded_and_old_callback_is_fenced(
    batch_fixture,
    monkeypatch,
    django_capture_on_commit_callbacks,
):
    from modules.annotation.tasks import read_attendance_batch_task
    from modules.annotation.use_cases import attendance_batch_read as domain

    f = batch_fixture
    callbacks = []
    enqueue = domain.enqueue_attendance_batch
    monkeypatch.setattr(domain, "enqueue_attendance_batch", lambda *args: callbacks.append(args))
    with django_capture_on_commit_callbacks(execute=True):
        batch = queued(f)
    f.clock[0] += timedelta(minutes=6)
    with django_capture_on_commit_callbacks(execute=True):
        assert services.recover_attendance_batches() == 1
    delivered = []
    monkeypatch.setattr(read_attendance_batch_task, "delay", lambda pk: delivered.append(pk))
    assert enqueue(*callbacks[0]) is False
    assert enqueue(*callbacks[1]) is True
    assert enqueue(*callbacks[1]) is False
    assert delivered == [batch["id"]]
    f.clock[0] += timedelta(minutes=6)
    models.AttendanceBatch.objects.filter(pk=batch["id"]).update(dispatch_attempt=3)
    assert services.recover_attendance_batches() == 0
    assert models.AttendanceBatch.objects.get(pk=batch["id"]).error_code == "dispatch_timeout"
    assert services.read_attendance_batch(batch["id"])["read_status"] == "FAILED"


def test_expired_read_lease_cannot_overwrite_newer_success(batch_fixture, monkeypatch):
    f = batch_fixture
    batch = queued(f)
    original = f.source[0]
    calls = []

    def read(*_):
        calls.append(1)
        if len(calls) == 1:
            f.clock[0] += timedelta(minutes=6)
            services.read_attendance_batch(batch["id"])
            return integration.ProjectTableSnapshot(
                original.headers,
                (f.raw(employee="UNKNOWN"),),
                True,
                "SOURCE",
                (),
                revision="stale",
                content_digest="f" * 64,
            )
        return original

    monkeypatch.setattr(integration, "read_attendance_sheet_source", read)
    services.read_attendance_batch(batch["id"])
    model = models.AttendanceBatch.objects.get(pk=batch["id"])
    assert model.source_snapshot["revision"] == "802"
    assert model.valid_count == 2 and model.attempt == 2
    assert model.rows.count() == 2


def test_revoked_identity_during_external_read_fails_before_candidate_persistence(
    batch_fixture, monkeypatch
):
    f = batch_fixture
    batch = queued(f)

    def read(*_):
        f.actor.is_active = False
        f.actor.save()
        return f.source[0]

    monkeypatch.setattr(integration, "read_attendance_sheet_source", read)
    assert services.read_attendance_batch(batch["id"])["error_code"] == "authorization_revoked"
    assert not models.AttendanceBatchRow.objects.exists()
    assert not models.MonthlyAttendanceSubmission.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_source_network_read_runs_without_transaction_or_project_lock(batch_fixture, monkeypatch):
    from django.db import connection

    from modules.annotation.tasks import read_attendance_batch_task

    f = batch_fixture
    monkeypatch.setattr(read_attendance_batch_task, "delay", lambda *_: None)
    batch = queued(f)

    def read(*_):
        assert not connection.in_atomic_block
        return f.source[0]

    monkeypatch.setattr(integration, "read_attendance_sheet_source", read)
    assert services.read_attendance_batch(batch["id"])["read_status"] == "SUCCEEDED"


@pytest.mark.django_db(transaction=True)
def test_concurrent_confirm_same_key_has_one_atomic_result(batch_fixture, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    from modules.annotation.tasks import read_attendance_batch_task

    f = batch_fixture
    monkeypatch.setattr(read_attendance_batch_task, "delay", lambda *_: None)
    batch = f.create()
    barrier, key = Barrier(2), str(uuid4())

    def confirm(_):
        connections.close_all()
        barrier.wait(timeout=10)
        try:
            return f.confirm(batch, idempotency_key=key)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(confirm, range(2)))
    assert results[0] == results[1]
    assert models.MonthlyAttendanceSubmission.objects.count() == 2
    assert models.EffectiveMonthlyAttendance.objects.count() == 2


@pytest.mark.django_db(transaction=True)
def test_concurrent_late_batches_have_one_project_month_winner(batch_fixture, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    from modules.annotation.tasks import read_attendance_batch_task

    f = batch_fixture
    monkeypatch.setattr(read_attendance_batch_task, "delay", lambda *_: None)
    batches = [f.create(), f.create()]
    f.clock[0] = datetime(2026, 10, 4, tzinfo=f.clock[0].tzinfo)
    barrier = Barrier(2)

    def confirm(batch):
        connections.close_all()
        barrier.wait(timeout=10)
        try:
            f.confirm(batch)
            return 200
        except HttpError as error:
            return error.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(confirm, batches))
    assert sorted(results) == [200, 409]
    assert models.MonthlyAttendanceSubmission.objects.count() == 2
    assert models.AttendanceBatch.objects.filter(confirmed_at__isnull=False).count() == 1


@pytest.mark.django_db(transaction=True)
def test_initial_batch_preview_and_old_submission_do_not_invert_project_effective_locks(
    batch_fixture, monkeypatch
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from django.db import DatabaseError, connections

    from modules.annotation.tasks import read_attendance_batch_task
    from modules.annotation.use_cases import monthly_attendance as domain

    f = batch_fixture
    monkeypatch.setattr(read_attendance_batch_task, "delay", lambda *_: None)
    f.submit()
    batch = queued(f)
    batch_read_effective, old_locked_project = Event(), Event()
    effective_rows, attendance_project = domain._effective_rows, domain.attendance_project

    def read_effective(submission, rows, **kwargs):
        result = effective_rows(submission, rows, **kwargs)
        if submission.pk is None and submission.project_id == f.project.pk:
            batch_read_effective.set()
            assert old_locked_project.wait(timeout=10)
        return result

    def project_access(*args, **kwargs):
        result = attendance_project(*args, **kwargs)
        if kwargs.get("lock"):
            old_locked_project.set()
        return result

    monkeypatch.setattr(domain, "_effective_rows", read_effective)
    monkeypatch.setattr(domain, "attendance_project", project_access)

    def run(operation):
        connections.close_all()
        try:
            if operation == "old":
                assert batch_read_effective.wait(timeout=10)
                return f.submit(rows=[f.row("PM1", role="PM"), f.row("E1", days="9"), f.row("E2")])[
                    "read_status"
                ]
            return services.read_attendance_batch(batch["id"])["read_status"]
        except DatabaseError as error:
            return f"{type(error).__name__}:{getattr(error.__cause__, 'sqlstate', '')}"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, ("batch", "old")))
    assert results == ["SUCCEEDED", "SUCCEEDED"]
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "9"
    assert models.AttendanceBatchRow.objects.filter(batch_id=batch["id"]).count() == 2
