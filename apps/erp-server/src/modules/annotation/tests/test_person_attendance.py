from datetime import date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from django.conf import settings

from modules.annotation.use_cases import person_attendance


@pytest.fixture(autouse=True)
def legacy_attendance_projection(monkeypatch):
    monkeypatch.setattr(settings, "FEISHU_PERSONAL_ATTENDANCE", {})


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, **kwargs):
        return self

    def select_related(self, *args):
        return self

    def order_by(self, *args):
        field = args[0].lstrip("-")
        return sorted(
            self.rows,
            key=lambda row: getattr(row, field),
            reverse=args[0].startswith("-"),
        )


def test_person_attendance_projects_hours_and_three_decimal_days(monkeypatch):
    read_at = datetime(2026, 11, 22, 10, 30, tzinfo=ZoneInfo("Asia/Shanghai"))
    monkeypatch.setattr(
        person_attendance,
        "visible_effectives",
        lambda actor, month: _Rows(
            [
                SimpleNamespace(
                    effective_at=read_at,
                    values={
                        "attendance_hours": "9",
                        "daily": [{"date": "2026-11-01", "values": {"hours": "9"}}],
                    },
                )
            ]
        ),
    )

    result = person_attendance.person_attendance(None, 7, date(2026, 11, 1))

    assert result["total_hours"] == "9.000"
    assert result["total_days"] == "1.125"
    assert result["read_at"] == read_at
    assert result["daily"][0]["date"] == "2026-11-01"
    assert result["history"] == [
        {
            "read_at": read_at,
            "total_hours": "9.000",
            "total_days": "1.125",
            "source": "attendance_month",
        }
    ]


def test_person_attendance_uses_latest_effective_snapshot(monkeypatch):
    older = datetime(2026, 11, 20, 10, 30, tzinfo=ZoneInfo("Asia/Shanghai"))
    latest = datetime(2026, 11, 22, 10, 30, tzinfo=ZoneInfo("Asia/Shanghai"))
    monkeypatch.setattr(
        person_attendance,
        "visible_effectives",
        lambda actor, month: _Rows(
            [
                SimpleNamespace(effective_at=older, values={"attendance_hours": "8"}),
                SimpleNamespace(effective_at=latest, values={"attendance_hours": "16"}),
            ]
        ),
    )

    result = person_attendance.person_attendance(None, 7, date(2026, 11, 1))

    assert result["total_hours"] == "16.000"
    assert result["read_at"] == latest
    assert [entry["total_hours"] for entry in result["history"]] == ["16.000", "8.000"]


def test_person_attendance_keeps_missing_snapshot_as_not_connected(monkeypatch):
    monkeypatch.setattr(person_attendance, "visible_effectives", lambda actor, month: _Rows([]))

    result = person_attendance.person_attendance(None, 7, date(2026, 11, 1))

    assert result == {
        "state": "NOT_CONNECTED",
        "month": "2026-11",
        "total_hours": None,
        "total_days": None,
        "read_at": None,
        "daily": [],
        "history": [],
        "source": "attendance_month",
    }
