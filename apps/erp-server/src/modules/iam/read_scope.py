"""Read-call memoization. Never retained across calls; any write in a scope drops it."""

import re
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from copy import deepcopy
from functools import wraps
from types import MappingProxyType

from django.db import connections

_read_cache = ContextVar("iam_read_cache", default=None)

_READ_STATEMENTS = ("SELECT", "SAVEPOINT", "RELEASE SAVEPOINT", "SHOW")
_ROW_LOCK = re.compile(r"\bFOR\s+(NO\s+KEY\s+UPDATE|UPDATE|KEY\s+SHARE|SHARE)\b")


class _Scope:
    """Cached reads plus a generation that advances whenever data may have changed."""

    def __init__(self):
        self.data = {}
        self.generation = 0

    def invalidate(self):
        self.data.clear()
        self.generation += 1

    def remember(self, key, calculate):
        if key not in self.data:
            generation = self.generation
            value = calculate()
            # A write during the calculation may have made this value stale already.
            if generation != self.generation:
                return value
            self.data[key] = value
        return self.data[key]


def changes_data(sql):
    """Conservative: anything except a plain read or savepoint marker counts as a write."""
    text = str(sql).lstrip().upper()
    return not text.startswith(_READ_STATEMENTS) or bool(_ROW_LOCK.search(text))


@contextmanager
def read_scope():
    """Share authorization reads; nested scopes reuse the outermost one.

    The outermost scope watches every connection, so a write (or row lock / rollback)
    anywhere inside the scope drops all cached reads and later reads hit the database.
    """
    if _read_cache.get() is not None:
        yield
        return
    scope = _Scope()

    def watch(execute, sql, params, many, context):
        if changes_data(sql):
            scope.invalidate()
        try:
            return execute(sql, params, many, context)
        finally:
            if changes_data(sql):
                scope.invalidate()

    token = _read_cache.set(scope)
    try:
        with ExitStack() as stack:
            for connection in connections.all():
                stack.enter_context(connection.execute_wrapper(watch))
            yield
    finally:
        _read_cache.reset(token)


def freeze(value):
    """Read-only view of built-in containers; model instances inside stay shared."""
    if isinstance(value, dict):
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(freeze(item) for item in value)
    if isinstance(value, set):
        return frozenset(value)
    return value


def _key(function, args, kwargs):
    return (
        function.__module__,
        function.__name__,
        tuple((type(a), getattr(a, "pk", a)) for a in args),
        tuple(sorted(kwargs.items())),
    )


def read_scope_active():
    return _read_cache.get() is not None


def invalidate_read_scope():
    """Drop memoized reads in the active request scope so follow-up checks query DB fresh."""
    scope = _read_cache.get()
    if scope is not None:
        scope.invalidate()


def authorization_read_scope(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with read_scope():
            return function(*args, **kwargs)

    return wrapped


def memoized_read(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        scope = _read_cache.get()
        if scope is None or kwargs.get("lock", False):
            return function(*args, **kwargs)
        key = _key(function, args, kwargs)
        return deepcopy(scope.remember(key, lambda: function(*args, **kwargs)))

    return wrapped


def memoized_shared_read(function):
    """Like memoized_read, but every hit returns the same frozen result without copying.

    Deep-copying a large authorization graph on each hit costs more than rebuilding it.
    Containers are frozen so a caller cannot corrupt the shared result; model instances
    inside are shared too, so callers must treat them as read-only. Outside a scope each
    call gets its own fresh result, which nothing else shares, so it is not frozen.
    """

    @wraps(function)
    def wrapped(*args, **kwargs):
        scope = _read_cache.get()
        if scope is None or kwargs.get("lock", False):
            return function(*args, **kwargs)
        key = _key(function, args, kwargs)
        return scope.remember(key, lambda: freeze(function(*args, **kwargs)))

    return wrapped


def memoized_immutable_read(function):
    @wraps(function)
    def wrapped(actor):
        scope = _read_cache.get()
        if scope is None:
            return function(actor)
        key = (function.__module__, function.__name__, type(actor), getattr(actor, "pk", None))
        return scope.remember(key, lambda: function(actor))

    return wrapped
