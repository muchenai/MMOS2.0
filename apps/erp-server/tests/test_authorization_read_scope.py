import pytest
from django.db import connection
from django.http import HttpResponse
from django.test import RequestFactory

from erp_server.middleware import ReadRequestScopeMiddleware
from modules.iam.models import User
from modules.iam.read_scope import (
    authorization_read_scope,
    changes_data,
    freeze,
    memoized_read,
    memoized_shared_read,
    read_scope,
    read_scope_active,
)


def test_nested_scopes_reuse_the_outer_cache():
    calls = []

    @memoized_read
    def read():
        calls.append(1)
        return len(calls)

    @authorization_read_scope
    def inner():
        return read()

    with read_scope():
        assert read() == 1
        assert inner() == 1
        assert read_scope_active()
    assert not read_scope_active()
    assert inner() == 2


@pytest.mark.parametrize(
    ("sql", "writes"),
    [
        ('SELECT "iam_user"."id" FROM "iam_user"', False),
        ("  select 1", False),
        ('SAVEPOINT "s1"', False),
        ('RELEASE SAVEPOINT "s1"', False),
        ('SELECT 1 FROM "t" FOR UPDATE', True),
        ('SELECT 1 FROM "t" FOR NO KEY UPDATE OF "t"', True),
        ('SELECT 1 FROM "t" FOR SHARE', True),
        ('INSERT INTO "t" VALUES (1)', True),
        ('UPDATE "t" SET "a" = 1', True),
        ('DELETE FROM "t"', True),
        ('ROLLBACK TO SAVEPOINT "s1"', True),
        ("WITH x AS (DELETE FROM t RETURNING 1) SELECT 1", True),
    ],
)
def test_changes_data_treats_everything_but_plain_reads_as_writes(sql, writes):
    assert changes_data(sql) is writes


@pytest.mark.django_db
def test_a_write_inside_the_scope_drops_cached_reads():
    calls = []

    @memoized_shared_read
    def read():
        calls.append(1)
        return {"n": len(calls)}

    with read_scope():
        first = read()
        assert read() is first
        User.objects.filter(pk=-1).update(first_name="x")
        assert read()["n"] == 2
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        assert read()["n"] == 2
        list(User.objects.select_for_update().filter(pk=-1))
        assert read()["n"] == 3


@pytest.mark.django_db
def test_a_value_computed_across_a_write_is_not_cached():
    calls = []

    @memoized_read
    def read():
        calls.append(1)
        if len(calls) == 1:
            User.objects.filter(pk=-1).update(first_name="x")
        return len(calls)

    with read_scope():
        assert read() == 1
        assert read() == 2
        assert read() == 2


@pytest.mark.parametrize(
    ("method", "path", "scoped"),
    [
        ("get", "/api/v1/approvals/todos/count", True),
        ("head", "/api/v1/iam/session", True),
        ("post", "/api/v1/approvals/todos/count", False),
        ("patch", "/api/v1/annotation-projects/projects/1", False),
        ("delete", "/api/v1/annotation-projects/projects/1", False),
        ("get", "/admin/", False),
    ],
)
def test_middleware_scopes_only_read_api_requests(method, path, scoped):
    seen = []

    def view(request):
        seen.append(read_scope_active())
        return HttpResponse()

    ReadRequestScopeMiddleware(view)(getattr(RequestFactory(), method)(path))
    assert seen == [scoped]
    assert not read_scope_active()


def test_freeze_makes_nested_containers_read_only_but_keeps_objects_shared():
    shared = object()
    frozen = freeze({"people": {1: shared}, "bindings": [shared], "ended": {1}})

    assert frozen["people"][1] is shared
    assert frozen["bindings"] == (shared,)
    assert frozen["ended"] == frozenset({1})
    with pytest.raises(TypeError):
        frozen["people"][2] = shared
    with pytest.raises(TypeError):
        frozen["granular"] = True
    with pytest.raises(AttributeError):
        frozen["ended"].add(2)


def test_shared_read_returns_one_frozen_result_per_scope_without_copying():
    calls = []

    @memoized_shared_read
    def read(actor, *, now=None, lock=False):
        calls.append(lock)
        return ({"items": [actor]}, now)

    @authorization_read_scope
    def evaluate():
        first = read(1)
        assert read(1) is first
        with pytest.raises(TypeError):
            first[0]["items"] = []
        assert read(1, now="later") is not first
        locked = read(1, lock=True)
        locked[0]["items"].append("own copy")
        assert read(1, lock=True) == ({"items": [1]}, None)

    evaluate()
    assert calls == [False, False, True, True]
    evaluate()
    assert len(calls) == 8
    outside = read(1)
    outside[0]["items"].append("own copy")
    assert read(1) == ({"items": [1]}, None)
    assert len(calls) == 10


def test_scope_is_local_copies_results_and_bypasses_locked_reads():
    calls = []

    @memoized_read
    def read(actor, *, lock=False):
        calls.append(lock)
        return {"items": []}

    @authorization_read_scope
    def evaluate():
        read(1)["items"].append("changed")
        assert read(1) == {"items": []}
        read(2)
        read(1, lock=True)
        read(1, lock=True)

    evaluate()
    assert calls == [False, False, True, True]
    evaluate()
    assert len(calls) == 8
    read(1)
    read(1)
    assert len(calls) == 10


def test_scope_is_discarded_on_failure():
    calls = []

    @memoized_read
    def read():
        calls.append(1)
        return len(calls)

    @authorization_read_scope
    def fail():
        assert read() == 1
        raise ValueError("failed")

    with pytest.raises(ValueError):
        fail()
    assert read() == 2
