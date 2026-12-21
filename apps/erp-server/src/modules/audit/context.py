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


_web_request = ContextVar("business_audit_request", default=None)


@contextmanager
def audit_request(request):
    token = _web_request.set(request)
    try:
        yield
    finally:
        _web_request.reset(token)


def request_fields():
    from celery import current_task

    cli = cli_audit_fields()
    if cli:
        return {**cli, "channel": "CLI"}
    request = _web_request.get()
    if request:
        return {"request_id": request.request_id, "channel": "WEB", "client_source": "web"}
    if current_task and current_task.request.id:
        return {
            "channel": "SYSTEM_JOB",
            "job_name": current_task.name,
            "job_id": current_task.request.id,
        }
    return {}
