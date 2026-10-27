"""Opt-in pytest phase timings: distinguish fixture cost from actual test calls."""

import json
import os
import time
from pathlib import Path

_tests = {}
_started = 0.0
_last_progress = 0.0


def pytest_sessionstart(session):
    global _started, _last_progress
    _tests.clear()
    _started = _last_progress = time.monotonic()


def pytest_runtest_logreport(report):
    global _last_progress
    _tests.setdefault(report.nodeid, {})[report.when] = {
        "seconds": report.duration,
        "outcome": report.outcome,
    }
    now = time.monotonic()
    if now - _last_progress >= 30:
        print(
            f"\n[timing] {len(_tests)} tests observed; current phase={report.when}; "
            f"node={report.nodeid}",
            flush=True,
        )
        _last_progress = now


def pytest_runtest_logstart(nodeid, location):
    global _last_progress
    now = time.monotonic()
    if not _tests or now - _last_progress >= 30:
        print(f"\n[timing] starting {nodeid}", flush=True)
        _last_progress = now


def pytest_sessionfinish(session, exitstatus):
    target = os.environ.get("MMOS_TEST_TIMINGS")
    if target:
        Path(target).write_text(
            json.dumps(
                {
                    "exit_code": int(exitstatus),
                    "seconds": time.monotonic() - _started,
                    "tests": _tests,
                },
                indent=2,
            ),
            encoding="utf-8",
        )


def pytest_terminal_summary(terminalreporter):
    terminalreporter.write_sep("=", "Slowest backend phases (setup / call / teardown)")
    phases = [
        (value["seconds"], phase, node)
        for node, values in _tests.items()
        for phase, value in values.items()
    ]
    for seconds, phase, node in sorted(phases, reverse=True)[:30]:
        terminalreporter.write_line(f"{seconds:8.2f}s {phase:8} {node}")
