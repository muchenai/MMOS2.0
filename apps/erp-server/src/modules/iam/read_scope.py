"""Explicit read-call memoization. Never use around mutations or retain across calls."""

from contextvars import ContextVar
from copy import deepcopy
from functools import wraps
from types import MappingProxyType

_read_cache = ContextVar("iam_read_cache", default=None)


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


def authorization_read_scope(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        token = _read_cache.set({})
        try:
            return function(*args, **kwargs)
        finally:
            _read_cache.reset(token)

    return wrapped


def memoized_read(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        cache = _read_cache.get()
        if cache is None or kwargs.get("lock", False):
            return function(*args, **kwargs)
        key = _key(function, args, kwargs)
        if key not in cache:
            cache[key] = function(*args, **kwargs)
        return deepcopy(cache[key])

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
        cache = _read_cache.get()
        if cache is None or kwargs.get("lock", False):
            return function(*args, **kwargs)
        key = _key(function, args, kwargs)
        if key not in cache:
            cache[key] = freeze(function(*args, **kwargs))
        return cache[key]

    return wrapped


def memoized_immutable_read(function):
    @wraps(function)
    def wrapped(actor):
        cache = _read_cache.get()
        if cache is None:
            return function(actor)
        key = (function.__module__, function.__name__, type(actor), getattr(actor, "pk", None))
        if key not in cache:
            cache[key] = function(actor)
        return cache[key]

    return wrapped
