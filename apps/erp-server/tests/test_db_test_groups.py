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
