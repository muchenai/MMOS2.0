from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone
from tests.test_attendance231_changes import month_case as _month_case

from modules.annotation import attendance_queries
from modules.annotation.tests.test_monthly_attendance import (
    attendance_fixture as _attendance_fixture,
)

month_case = _month_case
attendance_fixture = _attendance_fixture

SHANGHAI = ZoneInfo("Asia/Shanghai")


@pytest.mark.parametrize(
    "business_at,months",
    [
        (datetime(2026, 10, 31, 23, 59, 59, tzinfo=SHANGHAI), ["2026-10", "2026-09"]),
        (datetime(2026, 11, 1, tzinfo=SHANGHAI), ["2026-11", "2026-10"]),
        (datetime(2027, 1, 1, tzinfo=SHANGHAI), ["2027-01", "2026-12"]),
    ],
)
def test_selectable_months_use_business_clock_without_changing_real_clock(
    monkeypatch, business_at, months
):
    real_at = datetime(2026, 11, 10, 12, tzinfo=SHANGHAI)
    monkeypatch.setattr(timezone, "now", lambda: real_at)
    monkeypatch.setattr(attendance_queries, "attendance_now", lambda: business_at, raising=False)
    assert attendance_queries.selectable_months() == months
    assert timezone.now() == real_at


def test_month_validation_can_use_one_captured_business_instant(monkeypatch):
    # A request crossing a clock change must not use a second current-time read.
    business_at = datetime(2026, 11, 1, tzinfo=SHANGHAI)
    monkeypatch.setattr(
        attendance_queries, "attendance_now", lambda: pytest.fail("clock read twice"), raising=False
    )
    assert attendance_queries.selectable_months(at=business_at) == ["2026-11", "2026-10"]


@pytest.mark.parametrize("day,late", [(3, False), (4, True)])
def test_month_change_separates_business_deadline_from_real_submission(
    month_case, monkeypatch, day, late
):
    from modules.annotation.models import AttendanceMonthChange
    from modules.annotation.use_cases import attendance_month_changes as changes

    f = month_case
    f.clock[0] = datetime(2026, 11, 10, 12, tzinfo=SHANGHAI)
    business_at = datetime(2026, 11, day, 0, tzinfo=SHANGHAI)
    monkeypatch.setattr(changes, "attendance_now", lambda **_: business_at)
    result = f.submit()
    record = AttendanceMonthChange.objects.get(pk=result["id"])
    assert record.late is late
    assert record.submitted_at == f.clock[0]
    assert record.business_submitted_at == business_at
    assert record.finished_at == f.clock[0]
    # Resetting the clock must not recalculate the captured late status.
    monkeypatch.setattr(changes, "attendance_now", lambda **_: f.clock[0])
    assert f.confirm(result)["status"] == ("PENDING_REVIEW" if late else "APPLIED")


def test_queued_month_read_uses_captured_business_roster_after_clock_reset(month_case, monkeypatch):
    from uuid import uuid4

    from modules.annotation.use_cases import attendance_month_changes as changes

    f = month_case
    f.clock[0] = datetime(2026, 11, 10, 12, tzinfo=SHANGHAI)
    business_at = datetime(2026, 11, 3, 23, 59, 59, tzinfo=SHANGHAI)
    monkeypatch.setattr(changes, "attendance_now", lambda **_: business_at)
    result = changes.create_attendance_month_change(
        f.actor,
        {
            "owner_pm_id": f.owner.pk,
            "month": "2026-10",
            "source_url": "https://example.feishu.cn/sheets/doc?sheet=tab",
            "idempotency_key": str(uuid4()),
        },
    )
    from modules.annotation import attendance_month_queries

    original = attendance_month_queries.target_roster
    observed = []

    def capture(kind, target, month, at):
        observed.append(at)
        return original(kind, target, month, at)

    monkeypatch.setattr(
        "modules.annotation.use_cases.attendance_month_validation.target_roster", capture
    )
    monkeypatch.setattr(changes, "attendance_now", lambda **_: f.clock[0])
    changes.read_attendance_month_change(result["id"])
    preview = changes.attendance_month_change_detail(f.actor, result["id"])
    assert observed and all(at == business_at for at in observed)
    assert f.confirm(preview)["status"] == "APPLIED"


def test_legacy_submission_preserves_real_time_and_uses_business_cutoff(
    attendance_fixture, monkeypatch
):
    from modules.annotation.models import MonthlyAttendanceSubmission
    from modules.annotation.use_cases import monthly_attendance

    f = attendance_fixture
    business_at = datetime(2026, 10, 4, tzinfo=SHANGHAI)
    monkeypatch.setattr(monthly_attendance, "attendance_now", lambda **_: business_at)
    result = f.submit()
    record = MonthlyAttendanceSubmission.objects.get(pk=result["id"])
    assert record.late is True
    assert record.submitted_at == f.clock[0]
    assert record.business_submitted_at == business_at


def test_local_fill_and_edit_capture_business_time_but_publish_with_real_time(
    month_case, monkeypatch
):
    from uuid import uuid4

    from modules.annotation.models import AttendanceMonthChange, AttendanceMonthEffective
    from modules.annotation.use_cases import attendance_month_changes as changes

    f = month_case
    f.clock[0] = datetime(2026, 11, 10, 12, tzinfo=SHANGHAI)
    business_at = [datetime(2026, 10, 31, 23, 59, 59, tzinfo=SHANGHAI)]
    monkeypatch.setattr(changes, "attendance_now", lambda **_: business_at[0])
    month = changes.ensure_attendance_month(
        f.actor, {"owner_pm_id": f.owner.pk, "month": "2026-10"}
    )
    done = changes.fill_attendance_month(
        f.actor,
        month["id"],
        {
            "target_kind": "PROJECT",
            "target_id": f.project.pk,
            "idempotency_key": str(uuid4()),
            "rows": [
                {
                    "person_id": f.person.pk,
                    "employee_type": "线上",
                    "wage_days": "2",
                    "attendance_days": "2",
                }
            ],
        },
    )
    assert done["status"] == "APPLIED"
    effective = AttendanceMonthEffective.objects.get()
    assert effective.effective_at == f.clock[0]
    business_at[0] = datetime(2026, 11, 4, tzinfo=SHANGHAI)
    pending = changes.edit_attendance_month_effective(
        f.actor,
        effective.pk,
        {
            "version": effective.version,
            "values": {"attendance_days": "3"},
            "idempotency_key": str(uuid4()),
        },
    )
    assert pending["status"] == "PENDING_REVIEW"
    change = AttendanceMonthChange.objects.get(pk=pending["id"])
    assert change.business_submitted_at == business_at[0]
    assert change.submitted_at == f.clock[0]


def test_business_clock_rejects_old_month_even_when_real_clock_would_allow_it(
    month_case, monkeypatch
):
    from ninja.errors import HttpError

    from modules.annotation.use_cases import attendance_month_changes as changes

    f = month_case
    business_at = datetime(2027, 1, 1, tzinfo=SHANGHAI)
    monkeypatch.setattr(changes, "attendance_now", lambda **_: business_at)
    with pytest.raises(HttpError) as error:
        changes.ensure_attendance_month(f.actor, {"owner_pm_id": f.owner.pk, "month": "2026-10"})
    assert error.value.status_code == 422
