"""Dedicated SDK channel proof. No HTTP callback and no HR/finance receiver reuse."""

import time
from contextvars import ContextVar

from django.db import close_old_connections, connections
from django.views.decorators.debug import sensitive_variables

from .approval_websocket import (
    ACK_ONLY,
    ApprovalWebsocketReceiver,
    _run_listener,
    build_dispatcher,
    logger,
)
from .apps import business_app
from .event_verifier import MAX_BODY, VerificationError, _id, _json, parse_approval_notification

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
def _parse_dispatch(body):
    # The project bot also receives chat-open notices. They carry no approval facts.
    if not isinstance(body, bytes) or not body or len(body) > MAX_BODY:
        raise VerificationError()
    envelope = _json(body)
    header = envelope.get("header")
    if not isinstance(header, dict) or header.get("event_type") != (
        "im.chat.access_event.bot_p2p_chat_entered_v1"
    ):
        return _parse(body)
    app, source = check_observation_config()
    event = envelope.get("event")
    if (
        envelope.get("schema") != "2.0"
        or "type" in envelope
        or header.get("app_id") != app.app_id
        or header.get("tenant_key") != source.tenant_key
        or not isinstance(event, dict)
        or set(event) - {"chat_id", "operator_id", "last_message_id", "last_message_create_time"}
        or not isinstance(event.get("operator_id"), dict)
    ):
        raise VerificationError()
    _id(header.get("event_id"))
    _id(event.get("chat_id"))
    operator = event["operator_id"]
    _id(operator.get("open_id") or operator.get("user_id") or operator.get("union_id"))
    logger.info("feishu_ws_project_chat_open")
    return ACK_ONLY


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
        event_handler=build_dispatcher(receiver, parser=_parse_dispatch),
        auto_reconnect=True,
    )


def run_listener():
    return _run_listener(
        preflight=check_observation_config,
        receiver_factory=ProjectIncentiveReceiver,
        client_factory=create_client,
    )
