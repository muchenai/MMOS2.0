"""Attendance business time only. Never replace Django's application-wide clock."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.models import User

from .attendance_clock_schemas import AttendanceTestClockInput, AttendanceTestClockResetInput
from .models import AttendanceTestClock

SHANGHAI = ZoneInfo("Asia/Shanghai")


def is_late(month, submitted_at):
    next_month = (
        month.replace(year=month.year + 1, month=1)
        if month.month == 12
        else month.replace(month=month.month + 1)
    )
    return submitted_at >= datetime(next_month.year, next_month.month, 4, tzinfo=SHANGHAI)


def test_clock_enabled():
    if (
        not settings.ATTENDANCE_TEST_CLOCK_ENABLED
        or settings.ATTENDANCE_TEST_CLOCK_FORBIDDEN
        or settings.MMOS_ENVIRONMENT != "test"
        or not settings.ATTENDANCE_TEST_CLOCK_ISOLATED_RESOURCES
        or not str(connection.settings_dict["NAME"]).startswith("test_")
        or not getattr(settings, "CELERY_TASK_DEFAULT_QUEUE", "celery").startswith("test_")
    ):
        return False
    # Fail closed on callable/custom routers: their destination cannot be verified here.
    routes = getattr(settings, "CELERY_TASK_ROUTES", {})
    if not isinstance(routes, dict):
        return False
    return all(
        isinstance(route, dict)
        and str(route.get("queue", settings.CELERY_TASK_DEFAULT_QUEUE)).startswith("test_")
        for route in routes.values()
    )


def _active(state, real_now):
    return bool(state and state.frozen_at and state.expires_at > real_now)


def attendance_clock_mode():
    if getattr(settings, "ATTENDANCE_BUSINESS_CLOCK_ENABLED", False):
        database = getattr(settings, "ATTENDANCE_BUSINESS_CLOCK_DATABASE", "")
        return (
            "BUSINESS"
            if database and database == str(connection.settings_dict["NAME"])
            else "DISABLED"
        )
    return "ISOLATED_TEST" if test_clock_enabled() else "DISABLED"


def attendance_now(*, real_now=None):
    real_now = real_now if real_now is not None else timezone.now()
    if attendance_clock_mode() == "DISABLED":
        return real_now
    state = AttendanceTestClock.objects.filter(pk=1).first()
    return state.frozen_at.astimezone(SHANGHAI) if _active(state, real_now) else real_now


def _fresh_actor(actor, *, manage=False):
    if not getattr(actor, "is_authenticated", False):
        raise PermissionDenied
    query = User.objects.select_for_update() if manage else User.objects
    fresh = query.filter(pk=getattr(actor, "pk", None), is_active=True).first()
    if not fresh or (manage and not _can_manage(fresh)):
        raise PermissionDenied
    return fresh


def _can_manage(actor):
    return bool(
        actor.is_superuser
        and not actor.is_integration_principal
        and not actor.integration_authorities.exists()
    )


def _status(*, enabled, state=None, actor=None, real_now=None):
    real_now = real_now if real_now is not None else timezone.now()
    active = _active(state, real_now)
    return {
        "enabled": enabled,
        "mode": attendance_clock_mode() if enabled else "DISABLED",
        "active": active,
        "can_manage": bool(enabled and actor and _can_manage(actor)),
        "real_now": real_now,
        "business_now": state.frozen_at.astimezone(SHANGHAI) if active else real_now,
        "expires_at": state.expires_at if active else None,
        "revision": state.revision if state else 0,
        "timezone": "Asia/Shanghai",
    }


def attendance_test_clock_status(actor):
    if not getattr(actor, "is_authenticated", False) or not getattr(actor, "is_active", True):
        raise PermissionDenied
    if attendance_clock_mode() == "DISABLED":
        return _status(enabled=False)
    fresh = _fresh_actor(actor)
    return _status(
        enabled=True, state=AttendanceTestClock.objects.filter(pk=1).first(), actor=fresh
    )


def _audit_state(state):
    return {
        "mode": attendance_clock_mode(),
        "frozen_at": state.frozen_at,
        "expires_at": state.expires_at,
        "revision": state.revision,
    }


def _mutate(actor, data, *, reset):
    mode = attendance_clock_mode()
    if mode == "DISABLED":
        raise PermissionDenied
    schema = AttendanceTestClockResetInput if reset else AttendanceTestClockInput
    data = validated(schema, data)
    with transaction.atomic():
        fresh = _fresh_actor(actor, manage=True)
        if not reset and mode == "BUSINESS" and not data["acknowledge_business_data"]:
            raise HttpError(422, "请确认出勤记录将写入当前业务库，恢复时间不会撤销记录")
        state, _ = AttendanceTestClock.objects.select_for_update().get_or_create(pk=1)
        if state.revision != data["revision"]:
            raise HttpError(409, "出勤业务时间已被修改，请刷新后重试")
        before = _audit_state(state)
        real_now = timezone.now()
        state.frozen_at = None if reset else data["business_now"].astimezone(SHANGHAI)
        state.expires_at = None if reset else real_now + timedelta(minutes=data["duration_minutes"])
        state.revision += 1
        state.changed_at = real_now
        state.changed_by = fresh
        state.save()
        record_business_operation(
            actor=fresh,
            action="attendance.test_clock_reset" if reset else "attendance.test_clock_set",
            object_type="attendance_test_clock",
            object_id=str(state.pk),
            before=before,
            after=_audit_state(state),
        )
        return _status(enabled=True, state=state, actor=fresh, real_now=real_now)


def set_attendance_test_clock(actor, data):
    return _mutate(actor, data, reset=False)


def reset_attendance_test_clock(actor, data):
    return _mutate(actor, data, reset=True)
