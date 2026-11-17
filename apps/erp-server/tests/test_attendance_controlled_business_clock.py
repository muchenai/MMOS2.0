from datetime import UTC, datetime

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation import services
from modules.annotation.attendance_clock import attendance_now
from modules.iam.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture
def business_clock(settings):
    settings.ATTENDANCE_TEST_CLOCK_ENABLED = False
    settings.ATTENDANCE_TEST_CLOCK_FORBIDDEN = True
    settings.ATTENDANCE_BUSINESS_CLOCK_ENABLED = True
    settings.ATTENDANCE_BUSINESS_CLOCK_DATABASE = connection.settings_dict["NAME"]
    settings.MMOS_ENVIRONMENT = "production"
    return User.objects.create_user(username="controlled-clock-admin", is_superuser=True)


def test_business_clock_requires_acknowledgement_and_keeps_real_audit_time(business_clock):
    from modules.audit.models import BusinessOperation

    status = services.attendance_test_clock_status(business_clock)
    assert status["mode"] == "BUSINESS"
    payload = {"business_now": datetime(2030, 12, 3, 15, 59, 59, tzinfo=UTC), "revision": 0}
    with pytest.raises(HttpError, match="确认"):
        services.set_attendance_test_clock(business_clock, payload)
    before = timezone.now()
    state = services.set_attendance_test_clock(
        business_clock, payload | {"acknowledge_business_data": True}
    )
    assert attendance_now() == payload["business_now"]
    assert before <= timezone.now() < payload["business_now"]
    assert attendance_now(real_now=state["expires_at"]) == state["expires_at"]
    event = BusinessOperation.objects.get(action="attendance.test_clock_set")
    assert event.after["mode"] == "BUSINESS"
    assert event.created_at >= before
    reset = services.reset_attendance_test_clock(business_clock, {"revision": state["revision"]})
    assert reset["enabled"] and not reset["active"]


def test_wrong_database_or_disabled_switch_never_enables_business_clock(business_clock, settings):
    settings.ATTENDANCE_BUSINESS_CLOCK_DATABASE = "another_database"
    assert not services.attendance_test_clock_status(business_clock)["enabled"]
    with pytest.raises(PermissionDenied):
        services.set_attendance_test_clock(business_clock, {})
    settings.ATTENDANCE_BUSINESS_CLOCK_DATABASE = connection.settings_dict["NAME"]
    settings.ATTENDANCE_BUSINESS_CLOCK_ENABLED = False
    assert not services.attendance_test_clock_status(business_clock)["enabled"]


def test_business_clock_still_requires_active_human_superadmin(business_clock):
    actor = User.objects.create_user(username="ordinary-clock-user")
    assert not services.attendance_test_clock_status(actor)["can_manage"]
    with pytest.raises(PermissionDenied):
        services.set_attendance_test_clock(
            actor,
            {
                "business_now": datetime(2030, 1, 1, tzinfo=UTC),
                "revision": 0,
                "acknowledge_business_data": True,
            },
        )


def test_business_clock_http_checks_confirmation_and_preserves_reset(business_clock):
    from ninja.testing import TestClient

    from modules.annotation.api import router

    client = TestClient(router)
    body = {"business_now": "2030-12-03T23:59:59+08:00", "duration_minutes": 1, "revision": 0}
    denied = client.put("/attendance/test-clock", json=body, auth=business_clock)
    assert denied.status_code == 422
    result = client.put(
        "/attendance/test-clock",
        json=body | {"acknowledge_business_data": True},
        auth=business_clock,
    )
    assert result.status_code == 200
    assert result.json()["mode"] == "BUSINESS"
    reset = client.post("/attendance/test-clock/reset", json={"revision": 1}, auth=business_clock)
    assert reset.status_code == 200
    assert reset.json()["active"] is False
