"""Explicit read-call memoization. Never use around mutations or retain across calls."""

from contextvars import ContextVar
from copy import deepcopy
from functools import wraps

_read_cache = ContextVar("iam_read_cache", default=None)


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
        key = (
            function.__module__,
            function.__name__,
            tuple((type(a), getattr(a, "pk", a)) for a in args),
            tuple(sorted(kwargs.items())),
        )
        if key not in cache:
            cache[key] = function(*args, **kwargs)
        return deepcopy(cache[key])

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
