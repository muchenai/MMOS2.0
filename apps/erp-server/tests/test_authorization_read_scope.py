import pytest

from modules.iam.read_scope import authorization_read_scope, memoized_read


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
