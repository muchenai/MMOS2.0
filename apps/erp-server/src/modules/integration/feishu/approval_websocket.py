"""只用于 SDK 长连接的接收适配器；不能挂载为 HTTP Handler。"""

import asyncio
import logging
import signal
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import contextmanager
from contextvars import ContextVar

from django.conf import settings
from django.db import close_old_connections, connections
from django.views.decorators.debug import sensitive_variables

from .apps import approval_app
from .event_verifier import (
    MAX_BODY,
    VerificationError,
    _json,
    approval_observation_codes,
    parse_approval_notification,
)
from .onboarding_contact_event import dispatch_onboarding_contact_change

logger = logging.getLogger(__name__)
ACK_ONLY = object()
_channel_body = ContextVar("feishu_approval_channel_body", default=None)
_prepared_dispatch = ContextVar("feishu_approval_prepared_dispatch", default=None)


class ApprovalWebsocketReceiver:
    """最多一条在途持久化；超时后不释放名额，直到原任务确实结束。"""

    def __init__(self, *, timeout=2.0):
        if not 0 < timeout <= 2.0:
            raise ValueError("approval_receive_budget_invalid")
        self._timeout = timeout
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="approval-inbox")
        self._slot = threading.BoundedSemaphore(1)
        self._guard = threading.Lock()
        self._closed = False

    @staticmethod
    @sensitive_variables()
    def _persist(body):
        from modules.integration.services import observe_approval_event

        close_old_connections()
        try:
            return observe_approval_event(body).pk
        finally:
            connections.close_all()

    @sensitive_variables()
    def handle_sdk_event(self, data):
        # Only our raw SDK-dispatch wrapper installs this context. No caller-provided
        # verified flag, HTTP headers or serialized SDK object can install it.
        body = _channel_body.get()
        if body is None:
            raise VerificationError("approval_channel_required")
        with self._guard:
            if self._closed:
                raise VerificationError("approval_receiver_closed")
            if not self._slot.acquire(blocking=False):
                raise VerificationError("approval_receiver_busy")
            try:
                future = self._executor.submit(self._persist, body)
            except Exception:
                self._slot.release()
                raise VerificationError("approval_receive_failed") from None
        future.add_done_callback(lambda _: self._slot.release())
        try:
            event_id = future.result(timeout=self._timeout)
        except TimeoutError:
            raise VerificationError("approval_receive_timeout") from None
        except VerificationError:
            raise
        except Exception:
            raise VerificationError("approval_receive_failed") from None
        logger.info("feishu_ws_observed receipt=%s", event_id)

    def close(self):
        with self._guard:
            self._closed = True
            self._executor.shutdown(wait=False, cancel_futures=True)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class _SdkOnlyDispatcher:
    def __init__(self, dispatcher, *, parser=None):
        self._dispatcher = dispatcher
        self._parser = parser

    @sensitive_variables()
    def _do_without_validation(self, body):
        prepared = _prepared_dispatch.get()
        if prepared is not None and prepared[0] is self and prepared[1] == body:
            _, _, result, error = prepared
            if error:
                raise VerificationError(error)
            return result
        # Validate original bytes before the SDK JSON decoder can discard duplicate
        # object keys. This is SDK protocol glue, never a public HTTP receive route.
        if self._parser is None:
            app_id = approval_app().app_id
            if dispatch_onboarding_contact_change(body, app_id):
                if not settings.FEISHU_ONBOARDING_ACTIVATION_ENABLED:
                    logger.info("feishu_ws_contact_activation_disabled")
                return None
            parse_approval_notification(
                body,
                app_id=app_id,
                allowed_tenants=settings.FEISHU_ALLOWED_TENANT_KEYS,
                now=time.time(),
                approval_codes=approval_observation_codes(),
            )
        elif self._parser(body) is ACK_ONLY:
            return None
        token = _channel_body.set(body)
        try:
            return self._dispatcher._do_without_validation(body)
        except VerificationError:
            raise
        except Exception:
            raise VerificationError("approval_receive_failed") from None
        finally:
            _channel_body.reset(token)


def build_dispatcher(receiver, *, parser=None):
    import lark_oapi as lark

    dispatcher = (
        lark.EventDispatcherHandler.builder("", "")
        .register_p1_customized_event("approval_instance", receiver.handle_sdk_event)
        .build()
    )
    return _SdkOnlyDispatcher(dispatcher, parser=parser)


def create_approval_client(receiver):
    import lark_oapi as lark

    from .approval_websocket_client import ApprovalWebsocketClient

    return ApprovalWebsocketClient(
        approval_app().app_id,
        approval_app().app_secret,
        log_level=lark.LogLevel.INFO,
        event_handler=build_dispatcher(receiver),
        auto_reconnect=True,
    )


def _dispatch_failure():
    # The SDK includes the raw envelope in its own error. Keep only known categories.
    prepared = _prepared_dispatch.get()
    if prepared is None:
        return "sdk"
    _, body, _, error = prepared
    if error in {
        "approval_receiver_busy",
        "approval_receiver_closed",
        "approval_receive_timeout",
        "approval_receive_failed",
        "invalid_contact_event",
        "project_incentive_observation_not_configured",
    }:
        return error
    if error != "invalid_approval_event" or not body or len(body) > MAX_BODY:
        return "other"
    try:
        envelope = _json(body)
    except VerificationError:
        return "invalid_json"
    header = envelope.get("header")
    if isinstance(header, dict):
        if header.get("event_type") == "contact.user.updated_v3":
            return "contact_update"
        return "other_header_event"
    event = envelope.get("event")
    if isinstance(event, dict) and event.get("type") == "approval_instance":
        return "invalid_approval_instance"
    return "other_envelope"


class _SafeSdkLog(logging.Filter):
    """SDK 可在 INFO 输出带凭证的 WS URL；所有记录转译为固定安全码。"""

    def filter(self, record):
        message = str(record.msg)
        if "connected to" in message and "disconnected" not in message:
            code = "feishu_ws_connected"
        elif "disconnected" in message or "receive message loop exit" in message:
            code = "feishu_ws_disconnected"
        elif "reconnect" in message:
            code = "feishu_ws_reconnecting"
        elif "handle message failed" in message:
            code = "feishu_ws_event_failed cause=" + _dispatch_failure()
        else:
            code = "feishu_ws_sdk_status"
        record.msg, record.args = code, ()
        record.exc_info = record.exc_text = record.stack_info = None
        return True


@contextmanager
def safe_sdk_logging():
    saved = []
    sanitizer = _SafeSdkLog()
    for name in ("Lark", "websockets", "websockets.client", "websockets.asyncio.client"):
        item = logging.getLogger(name)
        saved.append((item, item.level))
        item.addFilter(sanitizer)
        item.setLevel(logging.INFO if name == "Lark" else logging.WARNING)
    try:
        yield
    finally:
        for item, level in saved:
            item.removeFilter(sanitizer)
            item.setLevel(level)


async def _stop_client(client, loop):
    if client is not None:
        client.close_dispatcher()
        try:
            await asyncio.wait_for(client._disconnect(), timeout=2)
        except Exception:
            logger.warning("feishu_ws_disconnect_failed")
    current = asyncio.current_task(loop)
    pending = [task for task in asyncio.all_tasks(loop) if task is not current]
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)


@sensitive_variables()
def run_approval_listener():
    """Dedicated management-process lifecycle; never starts from AppConfig/runserver."""
    from modules.integration.services import check_approval_observation_config

    return _run_listener(
        preflight=check_approval_observation_config,
        receiver_factory=ApprovalWebsocketReceiver,
        client_factory=create_approval_client,
    )


@sensitive_variables()
def _run_listener(*, preflight, receiver_factory, client_factory):
    """Share only SDK lifecycle; each domain supplies its own identity boundary."""
    preflight()
    if threading.current_thread() is not threading.main_thread():
        raise VerificationError("approval_listener_main_thread_required")
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        raise VerificationError("approval_listener_nested_loop")
    from lark_oapi.ws import client as sdk_module

    # The pinned SDK owns a module-level loop. Bind it explicitly in this dedicated
    # process, rather than reusing a closed loop left by asyncio.run or test code.
    previous_loop = sdk_module.loop
    loop = asyncio.new_event_loop()
    sdk_module.loop = loop
    asyncio.set_event_loop(loop)
    previous_signal = signal.getsignal(signal.SIGTERM)

    def terminate(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, terminate)
    client = None
    with safe_sdk_logging(), receiver_factory() as receiver:
        try:
            client = client_factory(receiver)
            client.on_reconnecting = lambda: logger.warning("feishu_ws_reconnecting")
            client.on_reconnected = lambda: logger.info("feishu_ws_reconnected")
            logger.info("feishu_ws_starting receive_only")
            client.start()
        except KeyboardInterrupt:
            logger.info("feishu_ws_stopping")
        except Exception:
            raise VerificationError("approval_listener_failed") from None
        finally:
            try:
                loop.run_until_complete(_stop_client(client, loop))
            finally:
                loop.close()
                sdk_module.loop = previous_loop
                asyncio.set_event_loop(previous_loop)
                signal.signal(signal.SIGTERM, previous_signal)
