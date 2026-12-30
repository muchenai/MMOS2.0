"""Project visibility for shared settlement operations."""

from contextlib import contextmanager
from contextvars import ContextVar

require_project_read = ContextVar("settlement_require_project_read", default=False)


@contextmanager
def project_scoped_settlements():
    """Retain project visibility for the whole project/CLI operation, including nested reads.

    Only the restriction travels with the call. The actor and permissions are re-evaluated
    at each existing authorization boundary, including after acquiring write locks.
    """
    token = require_project_read.set(True)
    try:
        yield
    finally:
        require_project_read.reset(token)
