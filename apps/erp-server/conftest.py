"""Select database-test groups so parallel runs keep pytest-django's ordering guarantee.

pytest-django runs every transactional test after all other database tests, because
TransactionTestCase ends with a flush that removes rows written by data migrations
(cutover flags, custom permissions, registry revisions). Django recreates permissions
and content types afterwards, but under new IDs and without the data-migration rows.

pytest-xdist with --dist loadfile hands each worker whole files, so a worker can run
one file's transactional tests and then another file's ordinary database tests against
the flushed database. Running the two groups as separate invocations keeps every
ordinary test on intact migration data, as in a serial run.
"""

import json
from collections import defaultdict
from pathlib import Path

import pytest

DB_TEST_GROUPS = ("all", "non-transactional", "transactional")


def pytest_addoption(parser):
    parser.addoption(
        "--db-tests",
        choices=DB_TEST_GROUPS,
        default="all",
        help=(
            "Run only transactional tests (they flush the database) or only the rest. "
            "Parallel runs use non-transactional first, then transactional."
        ),
    )
    parser.addoption(
        "--timings-file",
        default=None,
        help=(
            "Optional backend-timings JSON file used to order slowest test modules first "
            "when running a single --db-tests group under pytest-xdist."
        ),
    )


def _load_round_timings(path_value, round_name):
    if not path_value:
        return {}
    try:
        payload = json.loads(Path(path_value).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    rounds = payload.get("rounds") if isinstance(payload, dict) else None
    round_map = rounds.get(round_name) if isinstance(rounds, dict) else None
    if not isinstance(round_map, dict):
        return {}
    return {
        key: float(value)
        for key, value in round_map.items()
        if isinstance(key, str) and isinstance(value, (int, float)) and value >= 0
    }


def _file_weight(rootdir, rel_path, timings):
    if rel_path in timings:
        return timings[rel_path]
    try:
        return (rootdir / rel_path).stat().st_size / 2000.0
    except OSError:
        return 0.0


def is_transactional(item):
    """Same rule pytest-django uses to order transactional tests last."""
    from django.test import TestCase, TransactionTestCase
    from pytest_django.plugin import validate_django_db

    test_class = getattr(item, "cls", None)
    if test_class and issubclass(test_class, TransactionTestCase):
        return not issubclass(test_class, TestCase)
    marker = item.get_closest_marker("django_db")
    transactional = False
    if marker:
        transaction, reset_sequences, *_ = validate_django_db(marker)
        transactional = bool(transaction or reset_sequences)
    fixtures = getattr(item, "fixturenames", ())
    return transactional or "transactional_db" in fixtures or "live_server" in fixtures


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    group = config.getoption("--db-tests")
    if group == "all":
        return
    wanted = group == "transactional"
    selected, deselected = [], []
    for item in items:
        (selected if is_transactional(item) == wanted else deselected).append(item)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = selected
    if not items:
        return
    timings_option = config.getoption("--timings-file")
    if not timings_option:
        return
    timings = _load_round_timings(timings_option, group)
    rootdir = Path(str(config.rootpath))
    grouped = defaultdict(list)
    for item in items:
        try:
            rel_path = Path(str(item.path)).resolve().relative_to(rootdir.resolve()).as_posix()
        except ValueError:
            rel_path = Path(str(item.path)).as_posix()
        grouped[rel_path].append(item)
    ordered_files = sorted(
        grouped,
        key=lambda rel: (-_file_weight(rootdir, rel, timings), rel),
    )
    items[:] = [item for rel in ordered_files for item in grouped[rel]]
