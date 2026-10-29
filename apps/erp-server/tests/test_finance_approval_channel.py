"""Finance bot SDK boundary: no user subscription, HTTP flag or HR fallback."""

import asyncio
import io
import json
import signal
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from modules.integration.feishu.event_verifier import VerificationError, parse_approval_notification
from modules.integration.feishu.finance_approval_channel import (
    check_finance_approval_observation_config,
    parse_trusted_finance_approval_event,
)
from modules.integration.feishu.finance_approval_websocket import (
    FinanceApprovalWebsocketReceiver,
    build_finance_dispatcher,
    create_finance_approval_client,
    run_finance_approval_listener,
)

APP, TENANT, CODE = "cli_finance_test", "finance-tenant", "finance-expense-definition"
HR_CODE = "852C591F-D3AB-44A3-B5ED-411136B5E9C7"


@pytest.fixture(autouse=True)
def config(settings):
    settings.FEISHU_FINANCE_APP_ID = APP
    settings.FEISHU_FINANCE_APP_SECRET = "finance-test-secret"
    settings.FEISHU_CLIENT_ID = "cli_login_test"
    settings.FEISHU_CLIENT_SECRET = "login-test-secret"
    settings.FEISHU_HR_APP_ID = "cli_hr_test"
    settings.FEISHU_HR_APP_SECRET = "hr-test-secret"
    settings.FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED = True
    settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS = {"EXPENSE_CLAIM": CODE}
    settings.FEISHU_FINANCE_APPROVAL_TENANT_KEY = ""
    settings.FEISHU_ALLOWED_TENANT_KEYS = [TENANT]


def event_body(*, status="APPROVED", **changes):
    now = int(time.time())
    return json.dumps(
        {
            "type": "event_callback",
            "ts": str(now),
            "uuid": "finance-event-1",
            "event": {
                "type": "approval_instance",
                "app_id": APP,
                "tenant_key": TENANT,
                "approval_code": CODE,
                "instance_code": "finance-instance-1",
                "status": status,
                "operate_time": str(now * 1000),
                **changes,
            },
        }
    ).encode()


def test_finance_channel_config_is_explicit_and_secret_repr_is_safe():
    row = check_finance_approval_observation_config()
    assert (row.app_id, row.tenant_key, row.definitions["EXPENSE_CLAIM"]) == (APP, TENANT, CODE)
    assert row.app_secret == "finance-test-secret"
    assert "finance-test-secret" not in repr(row)
    with pytest.raises(TypeError):
        row.definitions["PROJECT_PAYMENT"] = "invented"


@pytest.mark.parametrize(
    "field,value",
    [
        ("FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED", False),
        ("FEISHU_FINANCE_APP_ID", ""),
        ("FEISHU_FINANCE_APP_SECRET", ""),
        ("FEISHU_ALLOWED_TENANT_KEYS", []),
        ("FEISHU_ALLOWED_TENANT_KEYS", [TENANT, "other"]),
        ("FEISHU_FINANCE_APPROVAL_DEFINITIONS", {}),
        ("FEISHU_FINANCE_APPROVAL_DEFINITIONS", {"UNKNOWN": CODE}),
        ("FEISHU_FINANCE_APPROVAL_DEFINITIONS", {"EXPENSE_CLAIM": "bad code"}),
        ("FEISHU_FINANCE_APPROVAL_DEFINITIONS", {"EXPENSE_CLAIM": CODE, "LOAN_REQUEST": CODE}),
    ],
)
def test_unready_finance_configuration_never_uses_hr_or_login(settings, field, value):
    setattr(settings, field, value)
    with pytest.raises(VerificationError, match="finance_approval_observation_not_configured"):
        check_finance_approval_observation_config()


def test_explicit_tenant_is_required_to_choose_from_multiple_allowed_tenants(settings):
    settings.FEISHU_ALLOWED_TENANT_KEYS = [TENANT, "other"]
    settings.FEISHU_FINANCE_APPROVAL_TENANT_KEY = TENANT
    assert check_finance_approval_observation_config().tenant_key == TENANT
    settings.FEISHU_FINANCE_APPROVAL_TENANT_KEY = "foreign"
    with pytest.raises(VerificationError):
        check_finance_approval_observation_config()


def test_finance_allowlist_does_not_change_the_default_hr_verifier():
    body = event_body()
    kwargs = dict(app_id=APP, allowed_tenants=[TENANT], now=time.time())
    with pytest.raises(VerificationError):
        parse_approval_notification(body, **kwargs)
    event = parse_approval_notification(body, approval_codes={CODE}, **kwargs)
    assert event.approval_code == CODE
    assert (
        parse_approval_notification(event_body(approval_code=HR_CODE), **kwargs).approval_code
        == HR_CODE
    )
    with pytest.raises(VerificationError):
        parse_approval_notification(
            event_body(approval_code=HR_CODE), approval_codes={CODE}, **kwargs
        )
    with pytest.raises(VerificationError):
        parse_approval_notification(body, approval_codes=set(), **kwargs)


def test_direct_bytes_or_http_verified_flags_cannot_enter_finance_channel():
    with pytest.raises(VerificationError, match="finance_approval_channel_required"):
        parse_trusted_finance_approval_event(event_body())
    with (
        FinanceApprovalWebsocketReceiver() as receiver,
        pytest.raises(VerificationError, match="approval_channel_required"),
    ):
        receiver.handle_sdk_event({"verified": True, "body": event_body()})


@pytest.mark.parametrize(
    "status",
    [
        "PENDING",
        "APPROVED",
        "REJECTED",
        "CANCELED",
        "DELETED",
        "REVERTED",
        "OVERTIME_CLOSE",
        "OVERTIME_RECOVER",
    ],
)
def test_sdk_raw_channel_delivers_all_conclusions_to_finance_service(monkeypatch, status):
    calls = []

    def observe(body):
        event = parse_trusted_finance_approval_event(body)
        calls.append(event)
        return SimpleNamespace(pk=17)

    monkeypatch.setattr(
        "modules.integration.services.observe_finance_approval_event", observe, raising=False
    )
    with FinanceApprovalWebsocketReceiver() as receiver:
        build_finance_dispatcher(receiver)._do_without_validation(event_body(status=status))
    assert len(calls) == 1 and calls[0].status == status
    assert calls[0].app_id == APP and calls[0].approval_code == CODE
    with pytest.raises(VerificationError):
        parse_trusted_finance_approval_event(event_body(status=status))


@pytest.mark.parametrize(
    "changes",
    [
        {"app_id": "cli_hr_test"},
        {"app_id": "cli_login_test"},
        {"tenant_key": "foreign"},
        {"approval_code": HR_CODE},
        {"approval_code": "unconfigured"},
        {"type": "approval.instance.status_changed_v4"},
        {"status": "invented"},
    ],
)
def test_finance_dispatcher_rejects_other_app_tenant_and_definition_before_service(
    monkeypatch, changes
):
    observe = Mock()
    monkeypatch.setattr(
        "modules.integration.services.observe_finance_approval_event", observe, raising=False
    )
    with FinanceApprovalWebsocketReceiver() as receiver, pytest.raises(VerificationError):
        build_finance_dispatcher(receiver)._do_without_validation(event_body(**changes))
    observe.assert_not_called()


def test_finance_dispatcher_rejects_duplicate_json_keys_and_v2_envelopes(monkeypatch):
    observe = Mock()
    monkeypatch.setattr(
        "modules.integration.services.observe_finance_approval_event", observe, raising=False
    )
    with FinanceApprovalWebsocketReceiver() as receiver:
        dispatcher = build_finance_dispatcher(receiver)
        for body in [b'{"uuid":"one","uuid":"two"}', b'{"schema":"2.0","event":{}}']:
            with pytest.raises(VerificationError):
                dispatcher._do_without_validation(body)
    observe.assert_not_called()


def test_service_failure_is_sanitized_and_channel_context_is_cleared(monkeypatch):
    def fail(body):
        assert parse_trusted_finance_approval_event(body).app_id == APP
        raise RuntimeError("private-bank-account password=secret")

    monkeypatch.setattr(
        "modules.integration.services.observe_finance_approval_event", fail, raising=False
    )
    with (
        FinanceApprovalWebsocketReceiver() as receiver,
        pytest.raises(VerificationError, match="^approval_receive_failed$") as error,
    ):
        build_finance_dispatcher(receiver)._do_without_validation(event_body())
    assert "private" not in str(error.value)
    with pytest.raises(VerificationError):
        parse_trusted_finance_approval_event(event_body())


def test_finance_factory_uses_finance_credentials_without_network(monkeypatch):
    from modules.integration.feishu import approval_websocket_client

    constructor = Mock(return_value=SimpleNamespace())
    monkeypatch.setattr(approval_websocket_client, "ApprovalWebsocketClient", constructor)
    with FinanceApprovalWebsocketReceiver() as receiver:
        create_finance_approval_client(receiver)
    assert constructor.call_args.args == (APP, "finance-test-secret")


@pytest.mark.parametrize("failure", [False, True])
def test_finance_sdk_acknowledges_only_the_service_result(monkeypatch, failure):
    from lark_oapi.ws.pb.pbbp2_pb2 import Frame

    responses = []

    def observe(body):
        assert parse_trusted_finance_approval_event(body).app_id == APP
        if failure:
            raise RuntimeError("private-url")
        return SimpleNamespace(pk=19)

    monkeypatch.setattr(
        "modules.integration.services.observe_finance_approval_event", observe, raising=False
    )

    async def deliver(receiver):
        client = create_finance_approval_client(receiver)
        frame = Frame()
        frame.SeqID = frame.LogID = frame.service = 0
        frame.method = 1
        frame.payload = event_body()
        for key, value in {
            "message_id": "one",
            "trace_id": "trace",
            "sum": "1",
            "seq": "0",
            "type": "event",
        }.items():
            item = frame.headers.add()
            item.key, item.value = key, value

        async def write(message):
            response = Frame()
            response.ParseFromString(message)
            responses.append(json.loads(response.payload)["code"])

        monkeypatch.setattr(client, "_write_message", write)
        try:
            await client._handle_data_frame(frame)
        finally:
            client.close_dispatcher()
            client._cache._cron.cancel()
            await asyncio.gather(client._cache._cron, return_exceptions=True)

    with FinanceApprovalWebsocketReceiver() as receiver:
        asyncio.run(deliver(receiver))
    assert responses == [500 if failure else 200]


def test_finance_listener_restores_sdk_loop_and_signal_without_connection(monkeypatch):
    import lark_oapi as lark
    from lark_oapi.ws import client as sdk_module

    previous = sdk_module.loop, signal.getsignal(signal.SIGTERM)
    monkeypatch.setattr(lark.ws.Client, "start", lambda _: (_ for _ in ()).throw(KeyboardInterrupt))
    run_finance_approval_listener()
    assert (sdk_module.loop, signal.getsignal(signal.SIGTERM)) == previous


def test_finance_command_disabled_fails_before_database_or_network(settings):
    settings.FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED = False
    with pytest.raises(CommandError, match="finance_approval_observation_not_configured"):
        call_command("listen_feishu_finance_approvals")


def test_finance_command_check_never_starts_listener(monkeypatch):
    from modules.integration.management.commands import listen_feishu_finance_approvals as command

    executor = Mock()
    executor.migration_plan.return_value = []
    monkeypatch.setattr(command, "MigrationExecutor", lambda _: executor)
    monkeypatch.setattr(
        command,
        "check_finance_approval_observation_config",
        check_finance_approval_observation_config,
    )
    monkeypatch.setattr(
        command,
        "check_finance_approval_readiness",
        lambda: {"definitions": 1, "config_id": 7, "listener_enabled": True},
    )
    listener = Mock()
    monkeypatch.setattr(
        "modules.integration.feishu.finance_approval_websocket.run_finance_approval_listener",
        listener,
    )
    output = io.StringIO()
    call_command("listen_feishu_finance_approvals", check=True, stdout=output)
    assert "receive_only" in output.getvalue()
    listener.assert_not_called()
