"""SDK 原始分发边界与真实 ORM；仅替换外部网络/故障依赖。"""

import asyncio
import importlib
import importlib.util
import io
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from modules.integration.models import IntegrationInboxEvent
from test_approval_event_verifier import APP, TENANT
from test_approval_inbox import approval_config  # noqa: F401 -- pytest fixture
from test_approval_observation import event_body, observation_config  # noqa: F401 -- pytest fixture


@pytest.fixture
def ws_config(request):
    return request.getfixturevalue("observation_config")


def adapter():
    name = "modules.integration.feishu.approval_websocket"
    assert importlib.util.find_spec(name) is not None, "缺少安全的 SDK 长连接适配器"
    return importlib.import_module(name)


@pytest.mark.django_db(transaction=True)
def test_sdk_dispatch_in_async_loop_persists_before_acknowledgement(ws_config):
    ws = adapter()
    with ws.ApprovalWebsocketReceiver() as receiver:
        dispatcher = ws.build_dispatcher(receiver)

        async def deliver():
            dispatcher._do_without_validation(event_body())

        asyncio.run(deliver())
        row = IntegrationInboxEvent.objects.get()
        assert row.status == "OBSERVED"
        assert row.transport == "SDK_WEBSOCKET"
        assert row.attempt_count == 0
        dispatcher._do_without_validation(event_body())
        assert IntegrationInboxEvent.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_sdk_dispatch_refuses_duplicate_json_keys_and_other_event_types(ws_config):
    ws = adapter()
    with ws.ApprovalWebsocketReceiver() as receiver:
        dispatcher = ws.build_dispatcher(receiver)
        for body in [b'{"uuid":"x","uuid":"y"}', event_body(type="im.message.receive_v1")]:
            with pytest.raises(ValueError):
                dispatcher._do_without_validation(body)
    assert not IntegrationInboxEvent.objects.exists()


def test_sdk_callback_called_outside_channel_dispatch_is_rejected():
    ws = adapter()
    with (
        ws.ApprovalWebsocketReceiver() as receiver,
        pytest.raises(ValueError, match="approval_channel_required"),
    ):
        receiver.handle_sdk_event({"verified": True})


@pytest.mark.django_db(transaction=True)
def test_receiver_turns_sensitive_database_exception_into_fixed_failure(ws_config, monkeypatch):
    ws = adapter()

    def unavailable(body):
        raise RuntimeError("postgres://secret-user:secret-password/example")

    monkeypatch.setattr("modules.integration.services.observe_approval_event", unavailable)
    with (
        ws.ApprovalWebsocketReceiver() as receiver,
        pytest.raises(ValueError, match="^approval_receive_failed$") as error,
    ):
        ws.build_dispatcher(receiver)._do_without_validation(event_body())
    assert "secret-password" not in str(error.value)
    assert not IntegrationInboxEvent.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_timed_out_task_cannot_spawn_unbounded_followups(ws_config, monkeypatch):
    ws = adapter()
    started, release = threading.Event(), threading.Event()

    def blocked(body):
        started.set()
        release.wait(5)

    monkeypatch.setattr("modules.integration.services.observe_approval_event", blocked)
    with ws.ApprovalWebsocketReceiver(timeout=0.03) as receiver:
        dispatcher = ws.build_dispatcher(receiver)
        try:
            with pytest.raises(ValueError, match="approval_receive_timeout"):
                dispatcher._do_without_validation(event_body())
            assert started.is_set()
            with pytest.raises(ValueError, match="approval_receiver_busy"):
                dispatcher._do_without_validation(event_body())
        finally:
            release.set()


def test_closed_receiver_refuses_new_tasks(settings):
    settings.FEISHU_CLIENT_ID = APP
    settings.FEISHU_ALLOWED_TENANT_KEYS = [TENANT]
    ws = adapter()
    receiver = ws.ApprovalWebsocketReceiver()
    dispatcher = ws.build_dispatcher(receiver)
    receiver.close()
    with pytest.raises(ValueError, match="approval_receiver_closed"):
        dispatcher._do_without_validation(event_body())


def test_sdk_logs_remove_payload_url_credentials_and_tracebacks():
    ws = adapter()
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    sdk_logger = logging.getLogger("Lark")
    sdk_logger.addHandler(handler)
    try:
        with ws.safe_sdk_logging():
            sdk_logger.info("connected to wss://host?access_token=secret-token [conn_id=secret]")
            sdk_logger.error("handle message failed payload=%s", "private-form")
            try:
                raise ValueError("password=secret-password")
            except ValueError:
                sdk_logger.exception("connection failed")
        text = output.getvalue()
        assert "feishu_ws_connected" in text
        assert "feishu_ws_event_failed" in text
        for value in ["wss://", "secret", "private-form", "Traceback"]:
            assert value not in text
    finally:
        sdk_logger.removeHandler(handler)


@pytest.mark.django_db
def test_check_command_is_read_only_and_does_not_connect(ws_config, monkeypatch):
    ws = adapter()

    def network_forbidden():
        raise AssertionError("预检不得联网")

    monkeypatch.setattr(ws, "run_approval_listener", network_forbidden)
    output = io.StringIO()
    call_command("listen_feishu_approvals", check=True, stdout=output)
    assert "receive_only" in output.getvalue()
    assert not IntegrationInboxEvent.objects.exists()
    ws_config.refresh_from_db()
    assert ws_config.authority_mode == "INITIALIZING"
    assert not ws_config.approval_enabled


@pytest.mark.django_db
def test_command_default_disabled_does_not_connect(ws_config, settings):
    adapter()
    settings.FEISHU_APPROVAL_WEBSOCKET_ENABLED = False
    with pytest.raises(CommandError, match="approval_observation_not_configured"):
        call_command("listen_feishu_approvals", check=True)
    assert not IntegrationInboxEvent.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_identical_deliveries_have_one_committed_observation(ws_config):
    from django.db import connections

    from modules.integration import services

    adapter()
    barrier = threading.Barrier(2)
    body = event_body()

    def ingest():
        try:
            barrier.wait(2)
            return services.observe_approval_event(body).pk
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(ingest) for _ in range(2)]
        ids = [future.result(5) for future in futures]
    assert ids[0] == ids[1]
    assert IntegrationInboxEvent.objects.count() == 1


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("failure", [False, True], ids=["committed", "database-failed"])
def test_sdk_frame_ack_reflects_durable_persistence(ws_config, monkeypatch, failure):
    ws = adapter()
    from lark_oapi.ws.pb.pbbp2_pb2 import Frame

    from modules.integration import services

    if failure:

        def unavailable(body):
            raise RuntimeError("private-database-url")

        monkeypatch.setattr(services, "observe_approval_event", unavailable)

    responses = []
    body = event_body()

    async def deliver(receiver):
        client = ws.create_approval_client(receiver)
        frame = Frame()
        frame.SeqID = frame.LogID = frame.service = frame.method = 0
        frame.method = 1
        frame.payload = body
        for name, value in {
            "message_id": "message-1",
            "trace_id": "trace-1",
            "sum": "1",
            "seq": "0",
            "type": "event",
        }.items():
            item = frame.headers.add()
            item.key, item.value = name, value

        async def write(message):
            response = Frame()
            response.ParseFromString(message)
            responses.append(json.loads(response.payload))

        monkeypatch.setattr(client, "_write_message", write)
        try:
            await client._handle_data_frame(frame)
        finally:
            client.close_dispatcher()
            client._cache._cron.cancel()
            await asyncio.gather(client._cache._cron, return_exceptions=True)

    with ws.safe_sdk_logging(), ws.ApprovalWebsocketReceiver() as receiver:
        asyncio.run(deliver(receiver))
    assert len(responses) == 1
    assert responses[0]["code"] == (500 if failure else 200)
    assert IntegrationInboxEvent.objects.count() == (0 if failure else 1)


@pytest.mark.django_db
@pytest.mark.parametrize("failure", [False, True], ids=["graceful-stop", "startup-failed"])
def test_listener_restores_loop_and_signal_after_stop_or_failed_start(
    ws_config, monkeypatch, failure
):
    import signal

    ws = adapter()
    import lark_oapi as lark
    from lark_oapi.ws import client as sdk_module

    previous_loop, previous_signal = sdk_module.loop, signal.getsignal(signal.SIGTERM)

    def start(client):
        if failure:
            raise RuntimeError("secret-startup-url")
        raise KeyboardInterrupt

    monkeypatch.setattr(lark.ws.Client, "start", start)
    if failure:
        with pytest.raises(ValueError, match="^approval_listener_failed$"):
            ws.run_approval_listener()
    else:
        ws.run_approval_listener()
    assert sdk_module.loop is previous_loop
    assert signal.getsignal(signal.SIGTERM) == previous_signal
    assert not IntegrationInboxEvent.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_committed_receipt_is_visible_with_actual_django_logging(ws_config):
    ws = adapter()
    output = io.StringIO()
    configured_handlers = logging.getLogger(ws.__name__).handlers
    original_streams = [(handler, handler.stream) for handler in configured_handlers]
    try:
        for handler, _ in original_streams:
            handler.setStream(output)
        with ws.ApprovalWebsocketReceiver() as receiver:
            ws.build_dispatcher(receiver)._do_without_validation(event_body())
        assert "feishu_ws_observed receipt=" in output.getvalue()
    finally:
        for handler, stream in original_streams:
            handler.setStream(stream)


@pytest.mark.django_db(transaction=True)
def test_sdk_burst_keeps_heartbeat_running_and_rejects_busy_frames(ws_config, monkeypatch):
    from types import SimpleNamespace

    ws = adapter()
    import lark_oapi as lark
    from lark_oapi.ws.pb.pbbp2_pb2 import Frame

    def slow_database(body):
        time.sleep(0.15)
        return SimpleNamespace(pk=123)

    monkeypatch.setattr("modules.integration.services.observe_approval_event", slow_database)
    responses, heartbeat = [], []

    async def burst(receiver):
        # Characterize the original SDK until the async bridge exists; the same
        # real SDK frame/ACK contract must hold for our production factory.
        factory = getattr(ws, "create_approval_client", None)
        client = (
            factory(receiver)
            if factory
            else lark.ws.Client(
                "synthetic", "synthetic", event_handler=ws.build_dispatcher(receiver)
            )
        )

        async def write(message):
            frame = Frame()
            frame.ParseFromString(message)
            responses.append(json.loads(frame.payload)["code"])

        monkeypatch.setattr(client, "_write_message", write)
        start = time.monotonic()

        async def pulse():
            await asyncio.sleep(0.02)
            heartbeat.append(time.monotonic() - start)

        frames = []
        for index in range(3):
            frame = Frame()
            frame.SeqID = frame.LogID = frame.service = frame.method = 0
            frame.method = 1
            frame.payload = event_body(event_id=f"burst-{index}")
            for key, value in {
                "message_id": f"message-{index}",
                "trace_id": "trace-1",
                "sum": "1",
                "seq": "0",
                "type": "event",
            }.items():
                item = frame.headers.add()
                item.key, item.value = key, value
            frames.append(frame)
        try:
            await asyncio.gather(pulse(), *(client._handle_data_frame(f) for f in frames))
        finally:
            if hasattr(client, "close_dispatcher"):
                client.close_dispatcher()
            client._cache._cron.cancel()
            await asyncio.gather(client._cache._cron, return_exceptions=True)

    with ws.safe_sdk_logging(), ws.ApprovalWebsocketReceiver() as receiver:
        asyncio.run(burst(receiver))
    assert heartbeat[0] < 0.1, "等待持久化不能阻塞 SDK 心跳"
    assert sorted(responses) == [200, 500, 500]


@pytest.mark.django_db(transaction=True)
def test_sdk_fragmented_event_is_assembled_once_before_commit_and_ack(ws_config, monkeypatch):
    ws = adapter()
    from lark_oapi.ws.pb.pbbp2_pb2 import Frame

    responses = []
    body = event_body(event_id="fragmented-1")
    midpoint = len(body) // 2

    async def deliver(receiver):
        client = ws.create_approval_client(receiver)

        async def write(message):
            response = Frame()
            response.ParseFromString(message)
            responses.append(json.loads(response.payload)["code"])

        monkeypatch.setattr(client, "_write_message", write)
        try:
            for index, payload in enumerate((body[:midpoint], body[midpoint:])):
                frame = Frame()
                frame.SeqID = frame.LogID = frame.service = 0
                frame.method, frame.payload = 1, payload
                for key, value in {
                    "message_id": "fragmented-message",
                    "trace_id": "trace-1",
                    "sum": "2",
                    "seq": str(index),
                    "type": "event",
                }.items():
                    item = frame.headers.add()
                    item.key, item.value = key, value
                await client._handle_data_frame(frame)
                if index == 0:
                    assert responses == []
        finally:
            client.close_dispatcher()
            client._cache._cron.cancel()
            await asyncio.gather(client._cache._cron, return_exceptions=True)

    with ws.safe_sdk_logging(), ws.ApprovalWebsocketReceiver() as receiver:
        asyncio.run(deliver(receiver))
    assert responses == [200]
    row = IntegrationInboxEvent.objects.get()
    assert row.external_event_id == "fragmented-1"
    assert row.status == "OBSERVED"
