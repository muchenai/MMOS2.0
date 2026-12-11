import importlib.util
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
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
from modules.hr.models import Person, PersonnelChange, Resignation
from modules.iam.models import FeishuIdentity
from modules.integration import services
from modules.integration.models import (
    FeishuPersonalAttendanceRead,
    FeishuPersonnelSourceSnapshot,
    PersonalAttendanceDailyRequest,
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
    daily_entry = configuration.CELERY_BEAT_SCHEDULE["refresh-current-month-personal-attendance"]
    assert (
        daily_entry["task"] == "modules.integration.tasks.schedule_daily_personal_attendance_task"
    )
    assert daily_entry["schedule"]._orig_hour == 0
    assert daily_entry["schedule"]._orig_minute == 5
    daily_recovery = configuration.CELERY_BEAT_SCHEDULE["recover-daily-personal-attendance"]
    assert (
        daily_recovery["task"] == "modules.integration.tasks.recover_daily_personal_attendance_task"
    )
    assert daily_recovery["schedule"] == 60.0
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
    monkeypatch.setattr(jobs, "_enqueue", lambda pk, *, countdown=0: queued.append(pk))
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


@pytest.mark.django_db
def test_daily_refresh_scopes_current_staff_staggers_and_stays_idempotent(
    attendance_setup, monkeypatch
):
    f = attendance_setup
    daily_queued = []
    monkeypatch.setattr(
        jobs, "_enqueue_daily", lambda pk, *, countdown=0: daily_queued.append((pk, countdown))
    )

    leaving = Person.objects.create(
        employee_no="DAILY-LEAVING",
        name="待离职员工",
        employment_status=Person.EmploymentStatus.LEAVING,
        status="ACTIVE",
    )
    left_this_month = Person.objects.create(
        employee_no="DAILY-LEFT-DEC",
        name="当月离职员工",
        employment_status=Person.EmploymentStatus.LEFT,
        status="INACTIVE",
    )
    dec_change = PersonnelChange.objects.create(
        person=left_this_month,
        change_type="RESIGNATION",
        status="APPLIED",
    )
    Resignation.objects.create(
        change=dec_change,
        person=left_this_month,
        last_working_date=date(2026, 12, 2),
    )
    left_this_month_snap = Person.objects.create(
        employee_no="DAILY-LEFT-DEC-SNAP",
        name="当月快照离职",
        employment_status=Person.EmploymentStatus.LEFT,
        status="INACTIVE",
    )
    FeishuPersonnelSourceSnapshot.objects.create(
        person=left_this_month_snap,
        source="FEISHU_PERSONNEL_MASTER",
        employee_no_snapshot="DAILY-LEFT-DEC-SNAP",
        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        last_success_at=NOW,
        snapshot={"最后工作日": "2026-12-01"},
    )
    left_long_ago = Person.objects.create(
        employee_no="DAILY-LEFT-OLD",
        name="历史离职员工",
        employment_status=Person.EmploymentStatus.LEFT,
        status="INACTIVE",
    )
    old_change = PersonnelChange.objects.create(
        person=left_long_ago,
        change_type="RESIGNATION",
        status="APPLIED",
    )
    Resignation.objects.create(
        change=old_change,
        person=left_long_ago,
        last_working_date=date(2026, 10, 15),
    )
    external = Person.objects.create(
        employee_no="DAILY-EXT",
        name="外部人员",
        person_type="EXTERNAL",
        employment_status=Person.EmploymentStatus.EMPLOYED,
        status="ACTIVE",
    )
    extra_employed = [
        Person.objects.create(
            employee_no=f"DAILY-EMP-{idx}",
            name=f"在职员工{idx}",
            employment_status=Person.EmploymentStatus.EMPLOYED,
            status="ACTIVE",
        )
        for idx in range(4)
    ]

    run_at = datetime(2026, 12, 10, 0, 5, tzinfo=reads.BEIJING)
    first = services.schedule_daily_personal_attendance(now=run_at)
    scheduled_person_ids = set(
        PersonalAttendanceDailyRequest.objects.filter(run_date=date(2026, 12, 10)).values_list(
            "person_id", flat=True
        )
    )
    assert f.person.pk in scheduled_person_ids
    assert leaving.pk in scheduled_person_ids
    assert left_this_month.pk in scheduled_person_ids
    assert left_this_month_snap.pk in scheduled_person_ids
    assert all(person.pk in scheduled_person_ids for person in extra_employed)
    assert left_long_ago.pk not in scheduled_person_ids
    assert external.pk not in scheduled_person_ids
    assert first == {"created": len(scheduled_person_ids), "existing": 0}
    assert any(countdown > 0 for _, countdown in daily_queued)

    # Same-day re-run does not create duplicate request rows.
    second = services.schedule_daily_personal_attendance(now=run_at + timedelta(minutes=30))
    assert second == {"created": 0, "existing": len(scheduled_person_ids)}
    assert PersonalAttendanceDailyRequest.objects.count() == len(scheduled_person_ids)

    # Execute and confirm DAILY_REFRESH read succeeds and does not re-execute once succeeded.
    req = PersonalAttendanceDailyRequest.objects.get(person=f.person, run_date=date(2026, 12, 10))
    services.read_daily_personal_attendance(req.pk)
    services.read_daily_personal_attendance(req.pk)
    req.refresh_from_db()
    assert req.state == "succeeded" and req.attempt_count == 1
    assert req.month == date(2026, 12, 1)
    assert req.result.read_mode == FeishuPersonalAttendanceRead.ReadMode.DAILY_REFRESH
    view = services.personal_attendance(f.actor, f.person.pk, date(2026, 12, 1))
    assert view["state"] == "AVAILABLE"
    assert view["history"][0]["read_mode"] == "DAILY_REFRESH"
    assert view["history"][0]["is_original_snapshot"] is False


@pytest.mark.django_db
def test_daily_current_month_and_third_day_previous_month_do_not_interfere(
    attendance_setup, monkeypatch
):
    f = attendance_setup
    daily_queued = []
    monkeypatch.setattr(
        jobs, "_enqueue_daily", lambda pk, *, countdown=0: daily_queued.append((pk, countdown))
    )

    # On 2026-12-03 00:05 Beijing, daily refresh reads current month 2026-12.
    dec3_daily = datetime(2026, 12, 3, 0, 5, tzinfo=reads.BEIJING)
    monkeypatch.setattr(reads.timezone, "now", lambda: dec3_daily)
    monkeypatch.setattr(
        reads, "read_personal_attendance", lambda *args, **kwargs: attendance_result("16.000")
    )
    services.schedule_daily_personal_attendance(now=dec3_daily)
    daily_req = PersonalAttendanceDailyRequest.objects.get(
        person=f.person, run_date=date(2026, 12, 3)
    )
    services.read_daily_personal_attendance(daily_req.pk)

    # On 2026-12-03 03:00 Beijing, monthly job reads previous month 2026-11.
    dec3_monthly = datetime(2026, 12, 3, 3, 0, tzinfo=reads.BEIJING)
    monkeypatch.setattr(reads.timezone, "now", lambda: dec3_monthly)
    monkeypatch.setattr(
        reads, "read_personal_attendance", lambda *args, **kwargs: attendance_result("168.000")
    )
    services.schedule_monthly_personal_attendance(now=dec3_monthly)
    monthly_req = PersonalAttendanceMonthlyRequest.objects.get(
        person=f.person, month=date(2026, 11, 1)
    )
    services.read_monthly_personal_attendance(monthly_req.pk)

    # On 2027-01-03 03:00 Beijing, monthly job reads 2026-12 as the original snapshot.
    jan3_monthly = datetime(2027, 1, 3, 3, 0, tzinfo=reads.BEIJING)
    monkeypatch.setattr(reads.timezone, "now", lambda: jan3_monthly)
    monkeypatch.setattr(
        reads, "read_personal_attendance", lambda *args, **kwargs: attendance_result("176.000")
    )
    services.schedule_monthly_personal_attendance(now=jan3_monthly)
    dec_monthly_req = PersonalAttendanceMonthlyRequest.objects.get(
        person=f.person, month=date(2026, 12, 1)
    )
    services.read_monthly_personal_attendance(dec_monthly_req.pk)

    nov_view = services.personal_attendance(f.actor, f.person.pk, date(2026, 11, 1))
    assert nov_view["total_hours"] == "168.000"
    assert nov_view["history"][0]["read_mode"] == "PREVIOUS_MONTH"
    assert nov_view["history"][0]["is_original_snapshot"] is True

    dec_view = services.personal_attendance(f.actor, f.person.pk, date(2026, 12, 1))
    assert dec_view["total_hours"] == "176.000"
    assert [item["read_mode"] for item in dec_view["history"]] == [
        "PREVIOUS_MONTH",
        "DAILY_REFRESH",
    ]
    originals = [item for item in dec_view["history"] if item["is_original_snapshot"]]
    assert len(originals) == 1 and originals[0]["read_mode"] == "PREVIOUS_MONTH"


@pytest.mark.django_db
def test_daily_refresh_recovery_retries_and_exhausts_at_four_attempts(
    attendance_setup, monkeypatch
):
    f = attendance_setup
    daily_queued = []
    monkeypatch.setattr(
        jobs, "_enqueue_daily", lambda pk, *, countdown=0: daily_queued.append((pk, countdown))
    )
    run_at = datetime(2026, 12, 10, 0, 5, tzinfo=reads.BEIJING)
    monkeypatch.setattr(reads.timezone, "now", lambda: run_at)
    services.schedule_daily_personal_attendance(now=run_at)
    req = PersonalAttendanceDailyRequest.objects.get(person=f.person, run_date=date(2026, 12, 10))

    def unavailable(*args, **kwargs):
        raise ValueError("attendance_source_unavailable")

    monkeypatch.setattr(reads, "read_personal_attendance", unavailable)
    services.read_daily_personal_attendance(req.pk)
    req.refresh_from_db()
    assert req.state == "pending" and req.attempt_count == 1
    assert req.next_attempt_at is not None

    # Before backoff elapses, recovery should not re-enqueue this row.
    daily_queued.clear()
    monkeypatch.setattr(reads.timezone, "now", lambda: run_at + timedelta(seconds=30))
    services.recover_daily_personal_attendance()
    assert req.pk not in [pk for pk, _ in daily_queued]

    # After backoff elapses, recovery picks it up and retries exhaust at 4 attempts.
    for attempt in range(2, 5):
        later = run_at + timedelta(hours=attempt)
        monkeypatch.setattr(reads.timezone, "now", lambda later=later: later)
        if attempt == 2:
            daily_queued.clear()
            assert services.recover_daily_personal_attendance() >= 1
            assert req.pk in [pk for pk, _ in daily_queued]
        services.read_daily_personal_attendance(req.pk)
    req.refresh_from_db()
    assert req.state == "failed" and req.attempt_count == 4
    assert req.error_code == "attendance_source_unavailable"
