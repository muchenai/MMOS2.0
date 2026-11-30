import importlib.util
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied
from django.db import close_old_connections
from django.http import Http404
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.hr import services as hr
from modules.hr.models import Person
from modules.iam.models import FeishuIdentity
from modules.integration import services
from modules.integration.models import (
    FeishuPersonalAttendanceRead,
    PersonalAttendanceMonthlyRequest,
)
from modules.integration.use_cases import personal_attendance as reads
from modules.integration.use_cases import personal_attendance_schedule as jobs

NOW = datetime(2026, 12, 3, 3, tzinfo=reads.BEIJING)


def test_enabled_source_registers_the_third_day_beat_entry(monkeypatch):
    from erp_server.settings import base

    monkeypatch.setenv("FEISHU_PERSONAL_ATTENDANCE", '{"enabled":true}')
    spec = importlib.util.spec_from_file_location(
        "erp_server.settings._attendance_test", base.__file__
    )
    configuration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(configuration)
    entry = configuration.CELERY_BEAT_SCHEDULE["read-previous-month-personal-attendance"]
    assert entry["task"] == "modules.integration.tasks.schedule_monthly_personal_attendance_task"
    assert entry["schedule"]._orig_day_of_month == 3
    assert configuration.CELERY_TIMEZONE == "Asia/Shanghai"


def attendance_result(hours="80.000"):
    return {
        "source_user_id": "synthetic-user",
        "source_employee_type": "employee_id",
        "daily": [{"date": "2026-11-01", "status": "Normal", "values": {"hours": hours}}],
        "total_hours": hours,
        "total_days": str(float(hours) / 8),
        "source_snapshot": {"synthetic": True},
        "mapping": {"duration_mode": "STATS"},
    }


@pytest.fixture
def attendance_setup(settings, monkeypatch):
    settings.FEISHU_PERSONAL_ATTENDANCE = {"enabled": True}
    settings.FEISHU_HR_APP_ID = "attendance-app"
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="attendance-hr")
    viewer, viewer_person = create_ready_actor(settings, suffix="attendance-pm")
    grant_operation(person, "hr.view_people")
    grant_operation(person, "hr.sync_person_attendance")
    grant_operation(viewer_person, "hr.view_people")
    queued = []
    monkeypatch.setattr(jobs, "_enqueue", queued.append)
    monkeypatch.setattr(reads.timezone, "now", lambda: NOW)
    monkeypatch.setattr(
        reads, "read_personal_attendance", lambda *args, **kwargs: attendance_result()
    )
    return SimpleNamespace(actor=actor, person=person, viewer=viewer, queued=queued)


@pytest.mark.django_db
def test_read_scope_alone_never_grants_sync_and_http_exposes_the_capability(
    attendance_setup, client
):
    f = attendance_setup
    with pytest.raises(PermissionDenied):
        services.refresh_personal_attendance(f.viewer, f.person.pk, NOW.date())
    assert not FeishuPersonalAttendanceRead.objects.exists()

    def login(actor):
        client.force_login(actor)
        identity = FeishuIdentity.objects.get(user=actor)
        session = client.session
        session["iam_identity_id"] = identity.pk
        session["iam_auth_version"] = actor.auth_version
        session.save()

    url = f"/api/v1/hr/people/{f.person.pk}/attendance"
    login(f.viewer)
    assert client.get(url, {"month": "2026-12"}).json()["can_refresh"] is False
    assert client.post(url + "/sync?month=2026-12").status_code == 403
    login(f.actor)
    assert client.get(url, {"month": "2026-12"}).json()["can_refresh"] is True
    response = client.post(url + "/sync?month=2026-12")
    assert response.status_code == 200
    assert response.json()["history"][0]["read_mode"] == "MANUAL"


@pytest.mark.django_db
def test_manual_and_historical_reads_record_distinct_modes_and_reject_future(attendance_setup):
    f = attendance_setup
    hr.refresh_personal_attendance(f.actor, f.person.pk, NOW.date())
    result = hr.refresh_personal_attendance(f.actor, f.person.pk, datetime(2026, 11, 1).date())
    assert result["history"][0]["read_mode"] == "REREAD"
    assert set(FeishuPersonalAttendanceRead.objects.values_list("read_mode", flat=True)) == {
        "MANUAL",
        "REREAD",
    }
    with pytest.raises(HttpError) as error:
        hr.refresh_personal_attendance(f.actor, f.person.pk, datetime(2027, 1, 1).date())
    assert error.value.status_code == 422


@pytest.mark.django_db
def test_sync_permission_still_checks_person_scope(attendance_setup, settings):
    f = attendance_setup
    limited, limited_person = create_ready_actor(settings, suffix="attendance-limited")
    grant_operation(limited_person, "hr.view_people", "self")
    grant_operation(limited_person, "hr.sync_person_attendance")
    with pytest.raises(Http404):
        hr.refresh_personal_attendance(limited, f.person.pk, NOW.date())


@pytest.mark.django_db
@pytest.mark.parametrize(
    "run_date, expected", [(datetime(2027, 1, 3), "2026-12"), (datetime(2026, 10, 3), "2026-09")]
)
def test_third_day_builds_one_complete_batch_even_on_weekends(attendance_setup, run_date, expected):
    run_at = run_date.replace(tzinfo=reads.BEIJING)
    result = services.schedule_monthly_personal_attendance(now=run_at)
    count = Person.objects.filter(person_type="INTERNAL").count()
    assert result == {"created": count, "existing": 0}
    assert {
        row.month.strftime("%Y-%m") for row in PersonalAttendanceMonthlyRequest.objects.all()
    } == {expected}
    assert services.schedule_monthly_personal_attendance(now=run_at) == {
        "created": 0,
        "existing": count,
    }
    assert PersonalAttendanceMonthlyRequest.objects.count() == count
    assert (
        services.schedule_monthly_personal_attendance(now=run_at + timedelta(days=1))["created"]
        == 0
    )


@pytest.mark.django_db
def test_auto_snapshot_survives_manual_reread_and_late_retry_never_replaces_it(
    attendance_setup, monkeypatch
):
    f = attendance_setup
    services.schedule_monthly_personal_attendance(now=NOW)
    request = PersonalAttendanceMonthlyRequest.objects.get(person=f.person)

    def unavailable(*args, **kwargs):
        raise ValueError("attendance_source_unavailable")

    monkeypatch.setattr(reads, "read_personal_attendance", unavailable)
    services.read_monthly_personal_attendance(request.pk)
    request.refresh_from_db()
    assert request.state == "pending" and request.attempt_count == 1
    assert request.result.state == "FAILED"

    monkeypatch.setattr(reads.timezone, "now", lambda: NOW + timedelta(minutes=5))
    monkeypatch.setattr(
        reads, "read_personal_attendance", lambda *args, **kwargs: attendance_result("160.000")
    )
    hr.refresh_personal_attendance(f.actor, f.person.pk, request.month)
    monkeypatch.setattr(
        reads, "read_personal_attendance", lambda *args, **kwargs: attendance_result("80.000")
    )
    services.read_monthly_personal_attendance(request.pk)
    services.read_monthly_personal_attendance(request.pk)
    request.refresh_from_db()
    assert request.state == "succeeded" and request.attempt_count == 2
    view = services.personal_attendance(f.actor, f.person.pk, request.month)
    assert view["total_hours"] == "160.000"
    original = [item for item in view["history"] if item["is_original_snapshot"]]
    assert len(original) == 1 and original[0]["total_hours"] == "80.000"
    assert original[0]["read_mode"] == "PREVIOUS_MONTH"
    assert FeishuPersonalAttendanceRead.objects.filter(person=f.person).count() == 3


@pytest.mark.django_db
def test_failed_person_does_not_abort_batch_and_retries_are_bounded(attendance_setup, monkeypatch):
    f = attendance_setup
    services.schedule_monthly_personal_attendance(now=NOW)

    def source(person, *args, **kwargs):
        if person.pk == f.person.pk:
            raise ValueError("attendance_person_mapping_incomplete")
        return attendance_result()

    monkeypatch.setattr(reads, "read_personal_attendance", source)
    for request in PersonalAttendanceMonthlyRequest.objects.all():
        services.read_monthly_personal_attendance(request.pk)
    failed = PersonalAttendanceMonthlyRequest.objects.get(person=f.person)
    assert PersonalAttendanceMonthlyRequest.objects.filter(state="succeeded").exists()
    for attempt in range(2, 5):
        monkeypatch.setattr(
            reads.timezone, "now", lambda attempt=attempt: NOW + timedelta(hours=attempt)
        )
        services.read_monthly_personal_attendance(failed.pk)
    services.read_monthly_personal_attendance(failed.pk)
    failed.refresh_from_db()
    assert failed.state == "failed" and failed.attempt_count == 4
    assert failed.error_code == "attendance_person_mapping_incomplete"
    assert FeishuPersonalAttendanceRead.objects.filter(person=f.person).count() == 4


@pytest.mark.django_db(transaction=True)
def test_concurrent_first_reads_allocate_distinct_versions(attendance_setup, monkeypatch):
    f = attendance_setup
    barrier = Barrier(2)

    def source(*args, **kwargs):
        barrier.wait(timeout=15)
        return attendance_result()

    monkeypatch.setattr(reads, "read_personal_attendance", source)

    def refresh():
        close_old_connections()
        try:
            hr.refresh_personal_attendance(f.actor, f.person.pk, NOW.date())
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: refresh(), range(2)))
    assert set(FeishuPersonalAttendanceRead.objects.values_list("version", flat=True)) == {1, 2}
