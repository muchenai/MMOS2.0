"""Pinned SDK 1.7.4 async bridge: retain SDK assembly/ACK, don't block heartbeat."""

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor

from lark_oapi.ws.client import Client, _get_by_key
from lark_oapi.ws.const import HEADER_MESSAGE_ID, HEADER_SEQ, HEADER_SUM, HEADER_TYPE

from .approval_websocket import _prepared_dispatch
from .event_verifier import VerificationError


class ApprovalWebsocketClient(Client):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._dispatch_executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="approval-sdk"
        )
        self._dispatch_slot = threading.BoundedSemaphore(1)
        self._dispatch_closed = False

    async def _handle_data_frame(self, frame):
        headers = frame.headers
        if _get_by_key(headers, HEADER_TYPE) != "event":
            return await super()._handle_data_frame(frame)
        body = frame.payload
        count = int(_get_by_key(headers, HEADER_SUM))
        if count > 1:
            # Use SDK fragment cache once; its ACK path then sees the complete frame.
            body = self._combine(
                _get_by_key(headers, HEADER_MESSAGE_ID),
                count,
                int(_get_by_key(headers, HEADER_SEQ)),
                body,
            )
            if body is None:
                return
            frame.payload = body
            for header in headers:
                if header.key == HEADER_SUM:
                    header.value = "1"
                elif header.key == HEADER_SEQ:
                    header.value = "0"
        result, error = None, None
        if self._dispatch_closed:
            error = "approval_receiver_closed"
        elif not self._dispatch_slot.acquire(blocking=False):
            error = "approval_receiver_busy"
        else:
            try:
                future = self._dispatch_executor.submit(
                    self._event_handler._do_without_validation, body
                )
            except Exception:
                self._dispatch_slot.release()
                error = "approval_receive_failed"
            else:
                future.add_done_callback(lambda _: self._dispatch_slot.release())
                try:
                    # Preserve the in-flight slot through timeouts/cancellation. A
                    # retry is rejected busy until the actual dispatcher finishes.
                    wrapped = asyncio.wrap_future(future)
                    # A shielded, timed-out dispatch may fail later; consume that
                    # exception rather than leaking it through asyncio's logger.
                    wrapped.add_done_callback(lambda f: None if f.cancelled() else f.exception())
                    result = await asyncio.wait_for(asyncio.shield(wrapped), timeout=2.25)
                except TimeoutError:
                    error = "approval_receive_timeout"
                except VerificationError as exc:
                    error = exc.code
                except Exception:
                    error = "approval_receive_failed"
        token = _prepared_dispatch.set((self._event_handler, body, result, error))
        try:
            # Original SDK creates 200/500 response and writes it on its own loop.
            # It sees our already completed result, never performs a second write.
            await super()._handle_data_frame(frame)
        finally:
            _prepared_dispatch.reset(token)

    def close_dispatcher(self):
        self._dispatch_closed = True
        self._dispatch_executor.shutdown(wait=False, cancel_futures=True)
