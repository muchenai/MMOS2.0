import importlib
from datetime import UTC, datetime, time
from types import SimpleNamespace

import pytest


def _schedule():
    try:
        return importlib.import_module("modules.integration.use_cases.contract_schedule")
    except ModuleNotFoundError as exc:
        if exc.name == "modules.integration.use_cases.contract_schedule":
            pytest.fail("contract schedule calculation missing")
        raise


def test_weekly_due_is_explicit_and_bounded():
    schedule = _schedule()
    now = datetime(2026, 11, 3, 1, 0, tzinfo=UTC)  # Tuesday 09:00 Shanghai
    source = SimpleNamespace(sync_enabled=False, weekday=None, scheduled_time=None)
    assert schedule.due_key(source, now) is None
    source.sync_enabled = True
    source.weekday = 1
    source.scheduled_time = time(8, 30)
    assert schedule.due_key(source, now) == "weekly_20261103_083000"
    assert schedule.due_key(source, now) == schedule.due_key(source, now)
    assert schedule.due_key(source, datetime(2026, 11, 4, 2, 0, tzinfo=UTC)) is None
    source.scheduled_time = time(9, 30)
    assert schedule.due_key(source, now) is None
