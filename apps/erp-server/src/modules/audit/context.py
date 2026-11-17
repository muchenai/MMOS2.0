"""Trusted request-local correlation for domain business audits."""

from contextlib import contextmanager
from contextvars import ContextVar

_cli_context = ContextVar("cli_audit_context", default=None)


def cli_audit_fields():
    return dict(_cli_context.get() or {})


@contextmanager
def cli_audit_context(*, request_id, command_id, execution_id, grant_id):
    token = _cli_context.set(
        {
            "request_id": request_id,
            "command_id": command_id,
            "execution_id": execution_id,
            "grant_id": grant_id,
            "client_source": "cli",
        }
    )
    try:
        yield
    finally:
        _cli_context.reset(token)
