"""Finance-only native v1 SDK channel; never a CLI user subscription or HTTP route."""

from django.db import close_old_connections, connections
from django.views.decorators.debug import sensitive_variables

from .approval_websocket import ApprovalWebsocketReceiver, _run_listener, build_dispatcher
from .finance_approval_channel import (
    _parse_finance_notification,
    _persist_finance_channel_event,
    check_finance_approval_observation_config,
)


class FinanceApprovalWebsocketReceiver(ApprovalWebsocketReceiver):
    @staticmethod
    @sensitive_variables()
    def _persist(body):
        from modules.integration.services import observe_finance_approval_event

        close_old_connections()
        try:
            return _persist_finance_channel_event(body, observe_finance_approval_event).pk
        finally:
            connections.close_all()


def build_finance_dispatcher(receiver):
    return build_dispatcher(receiver, parser=_parse_finance_notification)


@sensitive_variables()
def create_finance_approval_client(receiver):
    import lark_oapi as lark

    from .approval_websocket_client import ApprovalWebsocketClient

    config = check_finance_approval_observation_config()
    return ApprovalWebsocketClient(
        config.app_id,
        config.app_secret,
        log_level=lark.LogLevel.INFO,
        event_handler=build_finance_dispatcher(receiver),
        auto_reconnect=True,
    )


@sensitive_variables()
def run_finance_approval_listener():
    return _run_listener(
        preflight=check_finance_approval_observation_config,
        receiver_factory=FinanceApprovalWebsocketReceiver,
        client_factory=create_finance_approval_client,
    )
