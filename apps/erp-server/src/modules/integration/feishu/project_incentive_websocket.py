"""Dedicated SDK channel proof. No HTTP callback and no HR/finance receiver reuse."""

import time
from contextvars import ContextVar

from django.db import close_old_connections, connections
from django.views.decorators.debug import sensitive_variables

from .approval_websocket import ApprovalWebsocketReceiver, _run_listener, build_dispatcher
from .apps import business_app
from .event_verifier import VerificationError, parse_approval_notification

_project_channel_body = ContextVar("project_incentive_channel_body", default=None)


def check_observation_config():
    from ..models import ProjectIncentiveSource
    from ..use_cases.project_incentive_configuration import valid_source

    app = business_app("project")
    sources = list(ProjectIncentiveSource.objects.filter(enabled=True, app_id=app.app_id)[:2])
    if len(sources) != 1 or not valid_source(sources[0]):
        raise VerificationError("project_incentive_observation_not_configured")
    return app, sources[0]


@sensitive_variables()
def _parse(body):
    app, source = check_observation_config()
    return parse_approval_notification(
        body,
        app_id=app.app_id,
        allowed_tenants=[source.tenant_key],
        approval_codes={source.approval_code},
        now=time.time(),
    )


@sensitive_variables()
def parse_trusted_event(body):
    if not isinstance(body, bytes) or _project_channel_body.get() is not body:
        raise VerificationError("project_incentive_channel_required")
    return _parse(body)


@sensitive_variables()
def _persist_channel(body, observe):
    _parse(body)
    token = _project_channel_body.set(body)
    try:
        return observe(body)
    finally:
        _project_channel_body.reset(token)


class ProjectIncentiveReceiver(ApprovalWebsocketReceiver):
    @staticmethod
    @sensitive_variables()
    def _persist(body):
        from modules.integration.services import observe_project_incentive_event

        close_old_connections()
        try:
            return _persist_channel(body, observe_project_incentive_event).pk
        finally:
            connections.close_all()


@sensitive_variables()
def create_client(receiver):
    import lark_oapi as lark

    from .approval_websocket_client import ApprovalWebsocketClient

    app, _ = check_observation_config()
    return ApprovalWebsocketClient(
        app.app_id,
        app.app_secret,
        log_level=lark.LogLevel.INFO,
        event_handler=build_dispatcher(receiver, parser=_parse),
        auto_reconnect=True,
    )


def run_listener():
    return _run_listener(
        preflight=check_observation_config,
        receiver_factory=ProjectIncentiveReceiver,
        client_factory=create_client,
    )
