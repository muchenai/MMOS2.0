import signal
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from modules.annotation import services


@pytest.fixture(autouse=True)
def isolate_connection_cleanup(monkeypatch):
    # Earlier DB tests may leave a connection registered; these loop tests are isolated.
    from modules.annotation.management.commands import monitor_reminders

    monkeypatch.setattr(monitor_reminders, "close_old_connections", lambda: None)


def test_once_reconciles_without_waiting():
    completed = []
    with patch.object(services, "reconcile_reminders", lambda: completed.append(True), create=True):
        call_command("monitor_reminders", once=True)
    assert completed == [True]


@pytest.mark.parametrize("interval", [0, 9, 3601])
def test_rejects_unbounded_poll_intervals(interval):
    with pytest.raises(CommandError, match="between 10 and 3600"):
        call_command("monitor_reminders", once=True, interval=interval)


def test_once_failure_is_nonzero_and_does_not_disclose_exception(caplog):
    def unavailable():
        raise RuntimeError("postgres://private-password@database")

    output = StringIO()
    with (
        patch.object(services, "reconcile_reminders", unavailable, create=True),
        pytest.raises(CommandError, match="reminder_monitor_reconcile_failed") as caught,
    ):
        call_command("monitor_reminders", once=True, stderr=output)
    assert "private-password" not in str(caught.value) + output.getvalue() + caplog.text


def test_monitor_retries_after_failure_and_sigterm_wakes_wait(monkeypatch, caplog):
    from modules.annotation.management.commands import monitor_reminders

    attempts = []
    handlers = {}
    waits = []

    def reconcile():
        attempts.append(True)
        if len(attempts) == 1:
            raise RuntimeError("redis://private-secret@cache")
        handlers[signal.SIGTERM](signal.SIGTERM, None)

    def wait(event, timeout):
        waits.append(timeout)
        return event.is_set()

    monkeypatch.setattr(
        monitor_reminders.signal, "signal", lambda sig, fn: handlers.update({sig: fn})
    )
    monkeypatch.setattr(monitor_reminders.Event, "wait", wait)
    monkeypatch.setattr(services, "reconcile_reminders", reconcile, raising=False)
    call_command("monitor_reminders")
    assert attempts == [True, True]
    assert waits == [60, 60]
    assert "reminder_monitor_reconcile_failed" in caplog.text
    assert "private-secret" not in caplog.text
