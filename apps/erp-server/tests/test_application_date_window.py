from datetime import date

import pytest
from pydantic import ValidationError

from modules.annotation.schemas import ApplicationUpdate
from modules.annotation.subproject_schemas import SubprojectProjectFields


@pytest.mark.parametrize("value", ["2024-10-25", "2028-10-27"])
def test_application_date_outside_window_is_rejected(monkeypatch, value):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda: date(2026, 10, 26))
    with pytest.raises(ValidationError, match="前后两年"):
        ApplicationUpdate(version=1, start_date=value)


@pytest.mark.parametrize("value", ["2024-10-26", "2028-10-26", None])
def test_application_date_inclusive_boundaries_and_empty_draft(monkeypatch, value):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda: date(2026, 10, 26))
    assert ApplicationUpdate(version=1, start_date=value).start_date == (
        date.fromisoformat(value) if value else None
    )


@pytest.mark.parametrize("schema", [ApplicationUpdate, SubprojectProjectFields])
def test_leap_day_clamps_to_last_day_in_boundary_year(monkeypatch, schema):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda: date(2028, 2, 29))
    extra = {"version": 1} if schema is ApplicationUpdate else {}
    for value in ("2026-02-28", "2030-02-28"):
        assert schema(**extra, start_date=value).start_date == date.fromisoformat(value)
    for value in ("2026-02-27", "2030-03-01"):
        with pytest.raises(ValidationError, match="前后两年"):
            schema(**extra, start_date=value)
