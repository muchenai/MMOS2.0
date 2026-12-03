"""--db-tests must split tests exactly where pytest-django orders transactional tests."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
# Ordinary database tests, transactional concurrency/upgrade tests and database-free tests.
FILES = ("tests/test_finance_approval_records.py", "tests/test_xdist_isolation.py")


def _collect(*options):
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PYTEST_XDIST_WORKER", "PYTEST_ADDOPTS", "DJANGO_SETTINGS_MODULE"}
    }
    result = subprocess.run(
        # pyproject addopts already passes -q; -qq would print per-file counts, not node IDs.
        [sys.executable, "-m", "pytest", "--collect-only", "-p", "no:cacheprovider"]
        + [*options, *FILES],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return [line for line in result.stdout.splitlines() if "::" in line]


def test_groups_partition_the_collection_at_the_transactional_block():
    everything = _collect()
    transactional = _collect("--db-tests", "transactional")
    rest = _collect("--db-tests", "non-transactional")

    assert transactional and rest
    assert set(transactional).isdisjoint(rest)
    assert sorted(transactional + rest) == sorted(everything)
    # pytest-django sorts ordinary database tests, then transactional, then database-free.
    start = everything.index(transactional[0])
    assert everything[start : start + len(transactional)] == transactional
    assert all(node.startswith(FILES[0]) for node in transactional)
    assert any(node.startswith(FILES[1]) for node in rest)


def test_unknown_group_is_rejected():
    with pytest.raises(AssertionError, match="invalid choice"):
        _collect("--db-tests", "migrations")


def test_timings_file_orders_slowest_files_first_without_changing_coverage(tmp_path):
    import json

    timings = tmp_path / "timings.json"
    timings.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "rounds": {
                    "non-transactional": {
                        FILES[0]: 1.0,
                        FILES[1]: 99.0,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    baseline = _collect("--db-tests", "non-transactional")
    ordered = _collect("--db-tests", "non-transactional", "--timings-file", str(timings))

    assert sorted(ordered) == sorted(baseline)
    assert ordered[0].startswith(FILES[1])
    assert any(node.startswith(FILES[0]) for node in ordered)
