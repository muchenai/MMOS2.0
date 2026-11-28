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
