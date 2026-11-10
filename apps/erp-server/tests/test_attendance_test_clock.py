from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation import services


@pytest.fixture
def clock_settings(settings):
    settings.ATTENDANCE_TEST_CLOCK_ENABLED = True
    settings.ATTENDANCE_TEST_CLOCK_FORBIDDEN = False
    settings.MMOS_ENVIRONMENT = "test"
    settings.ATTENDANCE_TEST_CLOCK_ISOLATED_RESOURCES = True
    settings.CELERY_TASK_DEFAULT_QUEUE = "test_attendance"
    settings.CELERY_TASK_ROUTES = {}
    return settings


def test_disabled_clock_has_no_database_dependency(settings):
    from modules.annotation import attendance_clock

    settings.ATTENDANCE_TEST_CLOCK_ENABLED = False
    real = datetime(2026, 11, 10, tzinfo=UTC)
    assert attendance_clock.attendance_now(real_now=real) == real
    status = services.attendance_test_clock_status(SimpleNamespace(is_authenticated=True))
    assert status["enabled"] is False
    assert status["active"] is False
    assert status["business_now"] == status["real_now"]


def test_disabled_clock_rejects_inactive_actor_without_database(settings):
    settings.ATTENDANCE_TEST_CLOCK_ENABLED = False
    with pytest.raises(PermissionDenied):
        services.attendance_test_clock_status(
            SimpleNamespace(is_authenticated=True, is_active=False)
        )


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("MMOS_ENVIRONMENT", "production"),
        ("ATTENDANCE_TEST_CLOCK_FORBIDDEN", True),
        ("ATTENDANCE_TEST_CLOCK_ISOLATED_RESOURCES", False),
        ("CELERY_TASK_DEFAULT_QUEUE", "celery"),
        ("CELERY_TASK_ROUTES", {"modules.annotation.tasks.*": {"queue": "celery"}}),
    ],
)
def test_unsafe_configuration_returns_real_clock_without_db(
    clock_settings, monkeypatch, setting, value
):
    from django.db import connection

    from modules.annotation import attendance_clock

    monkeypatch.setitem(connection.settings_dict, "NAME", "test_clock_guard")
    assert attendance_clock.test_clock_enabled()
    setattr(clock_settings, setting, value)
    real = datetime(2026, 11, 10, tzinfo=UTC)
    assert attendance_clock.attendance_now(real_now=real) == real
    with pytest.raises(PermissionDenied):
        services.set_attendance_test_clock(None, {})


def test_normal_database_name_disables_clock(clock_settings, monkeypatch):
    from django.db import connection

    from modules.annotation.attendance_clock import test_clock_enabled

    monkeypatch.setitem(connection.settings_dict, "NAME", "enterprise_erp")
    assert not test_clock_enabled()


@pytest.fixture
def clock_admin(db, clock_settings):
    from modules.iam.models import User

    return User.objects.create_user(username="clock-admin", is_superuser=True)


def test_clock_is_shared_expires_by_real_time_and_audit_stays_real(clock_admin):
    from modules.annotation.attendance_clock import attendance_now
    from modules.audit.models import BusinessOperation

    before = timezone.now()
    business = datetime(2032, 12, 3, 15, 59, 59, tzinfo=UTC)
    status = services.set_attendance_test_clock(
        clock_admin, {"business_now": business, "revision": 0}
    )
    assert status["active"] is True
    assert status["revision"] == 1
    assert status["business_now"] == business
    assert before + timedelta(minutes=120) <= status["expires_at"]
    assert attendance_now() == business
    assert attendance_now(real_now=status["expires_at"]) == status["expires_at"]
    event = BusinessOperation.objects.get(action="attendance.test_clock_set")
    assert before <= event.created_at <= timezone.now()
    assert event.after["revision"] == 1
    assert timezone.now().year != 2032


def test_stale_revision_cannot_overwrite_or_reset(clock_admin):
    status = services.set_attendance_test_clock(
        clock_admin, {"business_now": timezone.now(), "revision": 0}
    )
    for operation, payload in (
        (services.set_attendance_test_clock, {"business_now": timezone.now(), "revision": 0}),
        (services.reset_attendance_test_clock, {"revision": 0}),
    ):
        with pytest.raises(HttpError) as error:
            operation(clock_admin, payload)
        assert error.value.status_code == 409
    reset = services.reset_attendance_test_clock(clock_admin, {"revision": status["revision"]})
    assert reset["active"] is False
    assert reset["revision"] == 2
    assert reset["business_now"] == reset["real_now"]


@pytest.mark.parametrize("field", ["is_active", "is_superuser", "is_integration_principal"])
def test_mutations_recheck_fresh_human_admin(clock_admin, field):
    from modules.iam.models import User

    updates = {field: field == "is_integration_principal"}
    if field == "is_integration_principal":
        updates["is_superuser"] = False
    User.objects.filter(pk=clock_admin.pk).update(**updates)
    with pytest.raises(PermissionDenied):
        services.set_attendance_test_clock(
            clock_admin, {"business_now": timezone.now(), "revision": 0}
        )


@pytest.mark.parametrize(
    "payload",
    [
        {"business_now": "2032-01-01T12:00:00", "revision": 0},
        {"business_now": "2032-01-01T12:00:00Z", "revision": 0, "duration_minutes": 121},
        {"business_now": "2032-01-01T12:00:00Z", "revision": 0, "duration_minutes": 0},
    ],
)
def test_clock_rejects_ambiguous_time_and_unbounded_duration(clock_admin, payload):
    with pytest.raises(HttpError) as error:
        services.set_attendance_test_clock(clock_admin, payload)
    assert error.value.status_code == 422


def test_non_admin_sees_banner_but_cannot_change_clock(clock_admin):
    from modules.iam.models import User

    services.set_attendance_test_clock(
        clock_admin, {"business_now": "2032-12-03T23:59:59+08:00", "revision": 0}
    )
    viewer = User.objects.create_user(username="clock-viewer")
    status = services.attendance_test_clock_status(viewer)
    assert status["active"] is True
    assert status["can_manage"] is False
    assert status["business_now"].isoformat() == "2032-12-03T23:59:59+08:00"
    with pytest.raises(PermissionDenied):
        services.reset_attendance_test_clock(viewer, {"revision": 1})


def test_clock_http_contract_round_trip(clock_admin):
    from ninja.testing import TestClient

    from modules.annotation.attendance_api import router

    client = TestClient(router)
    initial = client.get("/attendance/test-clock", auth=clock_admin)
    assert initial.status_code == 200
    assert initial.json()["can_manage"] is True
    result = client.put(
        "/attendance/test-clock",
        json={"business_now": "2032-12-03T23:59:59+08:00", "revision": 0},
        auth=clock_admin,
    )
    assert result.status_code == 200
    assert result.json()["business_now"] == "2032-12-03T23:59:59+08:00"
    reset = client.post("/attendance/test-clock/reset", json={"revision": 1}, auth=clock_admin)
    assert reset.status_code == 200
    assert reset.json()["active"] is False


@pytest.mark.django_db(transaction=True)
def test_concurrent_administrators_cannot_overwrite_same_revision(clock_settings):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections

    from modules.annotation.models import AttendanceTestClock
    from modules.audit.models import BusinessOperation
    from modules.iam.models import User

    actors = [
        User.objects.create_user(username=f"clock-race-{i}", is_superuser=True) for i in (1, 2)
    ]
    barrier = Barrier(2)

    def set_clock(actor):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            try:
                services.set_attendance_test_clock(
                    actor, {"business_now": "2032-12-03T23:59:59+08:00", "revision": 0}
                )
                return 200
            except HttpError as error:
                return error.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(set_clock, actors)) == [200, 409]
    assert AttendanceTestClock.objects.get().revision == 1
    assert BusinessOperation.objects.filter(action="attendance.test_clock_set").count() == 1
