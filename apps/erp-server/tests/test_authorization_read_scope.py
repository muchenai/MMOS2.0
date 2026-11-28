import pytest

from modules.iam.read_scope import (
    authorization_read_scope,
    freeze,
    memoized_read,
    memoized_shared_read,
)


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
