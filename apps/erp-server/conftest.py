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

import functools
import json
from collections import defaultdict
from pathlib import Path

import pytest

DB_TEST_GROUPS = ("all", "non-transactional", "transactional")
# Each file has a single transactional test that migrates an independent empty database.
EMPTY_DATABASE_TESTS = (
    "tests/test_permission_conversion.py",
    "tests/test_person_link_acceptance.py",
)
BACKEND_ROOT = Path(__file__).resolve().parent
LEGACY_MODE_ALLOWLIST = BACKEND_ROOT / "tests" / "legacy_mode_allowlist.txt"
# Single tests that exercise LEGACY-only behaviour. They are deleted together with the LEGACY
# code (retirement 2B/3B); tests/test_legacy_mode_allowlist.py caps their number.
LEGACY_MARKER = "legacy_permissions"


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        f"{LEGACY_MARKER}: run this test in LEGACY permission mode; it covers LEGACY-only "
        "behaviour and is removed with the LEGACY code. The marked count may only shrink.",
    )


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


@functools.cache
def legacy_mode_files():
    """Test files that still rely on LEGACY permissions. Entries may only be removed."""
    lines = LEGACY_MODE_ALLOWLIST.read_text(encoding="utf-8").splitlines()
    return frozenset(
        line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")
    )


def backend_relative_path(item):
    try:
        return Path(str(item.path)).resolve().relative_to(BACKEND_ROOT).as_posix()
    except ValueError:
        return Path(str(item.path)).as_posix()


@pytest.fixture(autouse=True)
def _business_permission_mode(request):
    """Every database test starts in GRANULAR, like a fresh install; listed files opt back.

    Migration iam.0048 makes a fresh database GRANULAR, but a transactional flush deletes
    the singleton row, so it is restored here before each database test. Files listed in
    tests/legacy_mode_allowlist.txt still depend on LEGACY and get it until migrated; so do
    single tests marked ``legacy_permissions``, which cover LEGACY-only behaviour.
    Django unittest classes keep the migrated row, because their own setup owns DB access.
    """
    item = request.node
    test_class = getattr(item, "cls", None)
    if test_class is not None:
        from django.test import TransactionTestCase

        if issubclass(test_class, TransactionTestCase):
            yield
            return
    if is_transactional(item):
        request.getfixturevalue("transactional_db")
    elif item.get_closest_marker("django_db") or "db" in getattr(item, "fixturenames", ()):
        request.getfixturevalue("db")
    else:
        yield
        return
    from modules.iam.models import BusinessPermissionCutover

    legacy = item.get_closest_marker(LEGACY_MARKER) is not None
    mode = "LEGACY" if legacy or backend_relative_path(item) in legacy_mode_files() else "GRANULAR"
    # Write only when needed, so ordinary tests do not hold a row lock on the singleton.
    if not BusinessPermissionCutover.objects.filter(pk=1, mode=mode).exists():
        BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": mode})
    yield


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
    if not timings_option and not wanted:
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
    if group == "transactional" and not any(timings.get(rel) for rel in grouped):
        ordered_files = [rel for rel in EMPTY_DATABASE_TESTS if rel in grouped] + [
            rel for rel in ordered_files if rel not in EMPTY_DATABASE_TESTS
        ]
    items[:] = [item for rel in ordered_files for item in grouped[rel]]
