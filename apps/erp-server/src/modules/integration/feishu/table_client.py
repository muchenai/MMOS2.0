"""Read-only table adapter, including the narrow record batch_get POST."""

import json
import logging
import math
import re
from contextlib import contextmanager, suppress
from time import monotonic, perf_counter, sleep
from urllib.parse import quote, urlsplit

import httpx
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from ..dto.project_tables import ProjectTableSourceError
from .apps import business_app
from .oauth_client import TENANT_TOKEN_URL, identifier, object_field

logger = logging.getLogger(__name__)

OPEN_APIS_PREFIX = "https://open.feishu.cn/open-apis/"
DEFAULT_CONNECT_TIMEOUT_SECONDS = 10.0
DEFAULT_READ_TIMEOUT_SECONDS = 30.0
TOKEN_READ_TIMEOUT_SECONDS = 10.0
MIN_READ_TIMEOUT_SECONDS = 5.0
MAX_READ_TIMEOUT_SECONDS = 120.0
TRANSIENT_RETRY_DELAY_SECONDS = 0.5
TRANSIENT_HTTP_STATUS_CODES = frozenset({502, 503, 504})
TRANSIENT_NETWORK_ERRORS = (httpx.RemoteProtocolError, httpx.ConnectError, httpx.ReadError)


class _TransientRetry(Exception):
    """Internal signal to recycle the connection and retry an idempotent GET once."""


def _resolve_read_timeout(explicit=None):
    raw = (
        explicit
        if explicit is not None
        else getattr(settings, "FEISHU_TABLE_READ_TIMEOUT_SECONDS", DEFAULT_READ_TIMEOUT_SECONDS)
    )
    if isinstance(raw, bool):
        return DEFAULT_READ_TIMEOUT_SECONDS
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_READ_TIMEOUT_SECONDS
    if not math.isfinite(value):
        return DEFAULT_READ_TIMEOUT_SECONDS
    return max(MIN_READ_TIMEOUT_SECONDS, min(MAX_READ_TIMEOUT_SECONDS, value))


def _endpoint_label(url):
    """Map upstream URLs to a fixed allowlist so IDs and query strings never enter logs."""
    if url == TENANT_TOKEN_URL:
        return "tenant_token"
    path = urlsplit(url).path
    prefix = "/open-apis/"
    if path.startswith(prefix):
        path = path[len(prefix) :]
    if re.fullmatch(r"bitable/v1/apps/[^/]+/tables/[^/]+/records/batch_get", path):
        return "bitable_records_batch_get"
    if re.fullmatch(r"bitable/v1/apps/[^/]+/tables/[^/]+/records", path):
        return "bitable_records"
    if re.fullmatch(r"bitable/v1/apps/[^/]+/tables/[^/]+/fields", path):
        return "bitable_fields"
    if re.fullmatch(r"bitable/v1/apps/[^/]+/tables/[^/]+/views", path):
        return "bitable_views"
    if re.fullmatch(r"bitable/v1/apps/[^/]+/tables", path):
        return "bitable_tables"
    if re.fullmatch(r"sheets/v3/spreadsheets/[^/]+/sheets/query", path):
        return "sheets_query"
    if re.fullmatch(r"sheets/v2/spreadsheets/[^/]+/metainfo", path):
        return "sheets_metainfo"
    if re.fullmatch(r"sheets/v2/spreadsheets/[^/]+/values/.+", path):
        return "sheets_values"
    if re.fullmatch(r"sheet_ai/v2/spreadsheets/[^/]+/tools/invoke_read", path):
        return "sheets_calculated_read"
    if path == "drive/v1/export_tasks":
        return "drive_export_create"
    if re.fullmatch(r"drive/v1/export_tasks/file/[^/]+/download", path):
        return "drive_export_download"
    if re.fullmatch(r"drive/v1/export_tasks/[^/]+", path):
        return "drive_export_poll"
    if path == "wiki/v2/spaces/get_node":
        return "wiki_get_node"
    return "other"


def _log_failure(
    *,
    endpoint,
    method,
    error_code,
    reason,
    duration_ms,
    attempt,
    will_retry=False,
    exception_type=None,
    status_code=None,
    feishu_code=None,
):
    payload = {
        "event": "feishu_table_request_failed",
        "endpoint": endpoint,
        "method": method,
        "error_code": error_code,
        "reason": reason,
        "attempt": attempt,
        "will_retry": will_retry,
        "duration_ms": duration_ms,
    }
    if exception_type is not None:
        payload["exception_type"] = exception_type
    if status_code is not None:
        payload["status_code"] = status_code
    if isinstance(feishu_code, int) and not isinstance(feishu_code, bool):
        payload["feishu_code"] = feishu_code
    with suppress(Exception):
        logger.warning(json.dumps(payload, sort_keys=True))


class FeishuTableClient:
    def __init__(self, transport=None, *, read_timeout=None):
        self.transport = transport
        self._read_timeout = read_timeout
        self._tenant_token = None
        self._token_until = 0
        self._token_app = None
        self._client = None
        self._managed = False

    def __enter__(self):
        self._managed = True
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def close(self):
        self._managed = False
        self._reset_client()

    def _reset_client(self):
        client, self._client = self._client, None
        if client is not None:
            client.close()

    def _timeout(self):
        return httpx.Timeout(
            connect=DEFAULT_CONNECT_TIMEOUT_SECONDS,
            read=_resolve_read_timeout(self._read_timeout),
            write=DEFAULT_CONNECT_TIMEOUT_SECONDS,
            pool=DEFAULT_CONNECT_TIMEOUT_SECONDS,
        )

    @staticmethod
    def _token_timeout():
        return httpx.Timeout(
            connect=DEFAULT_CONNECT_TIMEOUT_SECONDS,
            read=TOKEN_READ_TIMEOUT_SECONDS,
            write=DEFAULT_CONNECT_TIMEOUT_SECONDS,
            pool=DEFAULT_CONNECT_TIMEOUT_SECONDS,
        )

    def _build_client(self):
        return httpx.Client(
            timeout=self._timeout(),
            follow_redirects=False,
            transport=self.transport,
        )

    @contextmanager
    def _request_client(self):
        if self._managed:
            if self._client is None or self._client.is_closed:
                self._client = self._build_client()
            yield self._client
            return
        with self._build_client() as client:
            yield client

    @sensitive_variables()
    def get(self, path, params=None):
        return self._request("GET", path, params=params)

    def batch_get_records(self, document_id, table_id, record_ids):
        if not 1 <= len(record_ids) <= 100:
            raise ProjectTableSourceError("invalid_record_batch")
        return self._request(
            "POST",
            f"bitable/v1/apps/{segment(document_id)}/tables/{segment(table_id)}/records/batch_get",
            json={"record_ids": list(record_ids)},
        )

    def read_calculated_cells(self, document_id, table_id, start, stop, columns):
        """Narrow read-only CLI compatibility endpoint, never an arbitrary tool invocation."""
        if (
            any(type(n) is not int for n in (start, stop, columns))
            or not 1 <= start <= stop <= 100_000
            or not 1 <= columns <= 1000
            or (stop - start + 1) * columns > 20_000
        ):
            raise ProjectTableSourceError("source_too_large")
        column, number = "", columns
        while number:
            number, digit = divmod(number - 1, 26)
            column = chr(65 + digit) + column

        return self._request(
            "POST",
            f"sheet_ai/v2/spreadsheets/{segment(document_id)}/tools/invoke_read",
            json={
                "tool_name": "get_cell_ranges",
                "input": json.dumps(
                    {
                        "excel_id": document_id,
                        "sheet_id": table_id,
                        "ranges": [f"A{start}:{column}{stop}"],
                        "include_styles": False,
                        "skip_hidden": False,
                        "cell_limit": (stop - start + 1) * columns,
                        "max_chars": 1_000_000,
                    }
                ),
            },
        )

    @sensitive_variables()
    def _json(self, client, method, url, *, attempt=1, can_retry=False, **kwargs):
        """Keep deterministic failures out of retries; never expose upstream text."""
        from .oauth_client import FeishuError

        token_request = url == TENANT_TOKEN_URL
        endpoint = _endpoint_label(url)
        started = perf_counter()
        try:
            try:
                response = client.request(method, url, **kwargs)
            finally:
                duration_ms = round((perf_counter() - started) * 1000, 3)
                if getattr(settings, "QUERY_OBSERVATION_ENABLED", False):
                    with suppress(Exception):
                        logging.getLogger("erp_server.query_observation").info(
                            json.dumps(
                                {
                                    "event": "feishu_table_timing",
                                    "phase": "tenant_token" if token_request else "table_read",
                                    "duration_ms": duration_ms,
                                }
                            )
                        )
        except httpx.HTTPError as exc:
            will_retry = (
                can_retry
                and isinstance(exc, TRANSIENT_NETWORK_ERRORS)
                and not isinstance(exc, httpx.TimeoutException)
            )
            _log_failure(
                endpoint=endpoint,
                method=method,
                error_code="feishu_unavailable",
                reason="http_error",
                duration_ms=duration_ms,
                attempt=attempt,
                will_retry=will_retry,
                exception_type=type(exc).__name__,
            )
            if will_retry:
                raise _TransientRetry from None
            raise FeishuError("feishu_unavailable") from None
        if response.status_code == 429:
            _log_failure(
                endpoint=endpoint,
                method=method,
                error_code="feishu_rate_limited",
                reason="http_status",
                duration_ms=duration_ms,
                attempt=attempt,
                status_code=response.status_code,
            )
            raise FeishuError("feishu_rate_limited")
        if response.status_code >= 500:
            will_retry = can_retry and response.status_code in TRANSIENT_HTTP_STATUS_CODES
            _log_failure(
                endpoint=endpoint,
                method=method,
                error_code="feishu_unavailable",
                reason="http_status",
                duration_ms=duration_ms,
                attempt=attempt,
                will_retry=will_retry,
                status_code=response.status_code,
            )
            if will_retry:
                raise _TransientRetry
            raise FeishuError("feishu_unavailable")
        if response.status_code in (401, 403):
            code = "feishu_credentials_invalid" if token_request else "source_permission_denied"
            _log_failure(
                endpoint=endpoint,
                method=method,
                error_code=code,
                reason="http_status",
                duration_ms=duration_ms,
                attempt=attempt,
                status_code=response.status_code,
            )
            raise FeishuError(code)
        if response.is_error:
            _log_failure(
                endpoint=endpoint,
                method=method,
                error_code="feishu_rejected",
                reason="http_status",
                duration_ms=duration_ms,
                attempt=attempt,
                status_code=response.status_code,
            )
            raise FeishuError("feishu_rejected")
        try:
            body = response.json()
        except ValueError:
            _log_failure(
                endpoint=endpoint,
                method=method,
                error_code="upstream_invalid",
                reason="invalid_json",
                duration_ms=duration_ms,
                attempt=attempt,
                status_code=response.status_code,
            )
            raise FeishuError("upstream_invalid") from None
        if not isinstance(body, dict):
            _log_failure(
                endpoint=endpoint,
                method=method,
                error_code="upstream_invalid",
                reason="invalid_json",
                duration_ms=duration_ms,
                attempt=attempt,
                status_code=response.status_code,
            )
            raise FeishuError("upstream_invalid")
        code = body.get("code", 0)
        if code == 99991400:
            _log_failure(
                endpoint=endpoint,
                method=method,
                error_code="feishu_rate_limited",
                reason="api_code",
                duration_ms=duration_ms,
                attempt=attempt,
                status_code=response.status_code,
                feishu_code=code,
            )
            raise FeishuError("feishu_rate_limited")
        if code != 0 or body.get("error"):
            if token_request:
                mapped = "feishu_credentials_invalid"
            elif code in (99991672, 99991676, 99991679, 99991401, 91403):
                mapped = "source_permission_denied"
            else:
                mapped = "feishu_rejected"
            _log_failure(
                endpoint=endpoint,
                method=method,
                error_code=mapped,
                reason="api_code",
                duration_ms=duration_ms,
                attempt=attempt,
                status_code=response.status_code,
                feishu_code=code,
            )
            raise FeishuError(mapped)
        return body

    @sensitive_variables()
    def _request(self, method, path, **kwargs):
        from .oauth_client import FeishuError

        max_attempts = 2 if method == "GET" else 1
        try:
            app = business_app("project").require_credentials()
            for attempt in range(1, max_attempts + 1):
                try:
                    with self._request_client() as client:
                        # One reader reuses credentials across pages; no cross-user/global cache.
                        if self._token_app != app or monotonic() >= self._token_until:
                            body = self._json(
                                client,
                                "POST",
                                TENANT_TOKEN_URL,
                                attempt=1,
                                can_retry=False,
                                timeout=self._token_timeout(),
                                json={"app_id": app.app_id, "app_secret": app.app_secret},
                            )
                            self._tenant_token = identifier(body, "tenant_access_token", 4096)
                            expires = body.get("expire", 0)
                            ttl = min(max(expires - 60, 0), 3600) if type(expires) is int else 0
                            self._token_until = monotonic() + ttl
                            self._token_app = app
                        token = self._tenant_token
                        body = self._json(
                            client,
                            method,
                            OPEN_APIS_PREFIX + path,
                            attempt=attempt,
                            can_retry=attempt < max_attempts,
                            **kwargs,
                            headers={"Authorization": f"Bearer {token}"},
                        )
                        return object_field(body, "data")
                except _TransientRetry:
                    self._reset_client()
                    if TRANSIENT_RETRY_DELAY_SECONDS > 0:
                        sleep(TRANSIENT_RETRY_DELAY_SECONDS)
            raise FeishuError("feishu_unavailable")
        except FeishuError as exc:
            self._tenant_token = None
            self._token_until = 0
            code = str(exc)
            if code == "feishu_unavailable":
                self._reset_client()
            if code not in {
                "feishu_unavailable",
                "feishu_app_not_configured",
                "feishu_credentials_invalid",
                "feishu_rate_limited",
                "source_permission_denied",
                "feishu_rejected",
                "upstream_invalid",
                "identity_incomplete",
            }:
                code = "upstream_invalid"
            raise ProjectTableSourceError(code) from None

    def pages(self, path, params=None):
        params = dict(params or {}, page_size=100)
        result, seen = [], set()
        for _ in range(1000):
            data = self.get(path, params)
            items = data.get("items")
            if not isinstance(items, list):
                raise ProjectTableSourceError("upstream_invalid")
            result.extend(items)
            if data.get("has_more") is False:
                return result
            token = data.get("page_token")
            if not token or token in seen:
                raise ProjectTableSourceError("incomplete_pagination")
            seen.add(token)
            params["page_token"] = token
        raise ProjectTableSourceError("source_too_large")

    @sensitive_variables()
    def _download_bytes(self, path):
        from .oauth_client import FeishuError

        try:
            app = business_app("project").require_credentials()
            with self._request_client() as client:
                if self._token_app != app or monotonic() >= self._token_until:
                    body = self._json(
                        client,
                        "POST",
                        TENANT_TOKEN_URL,
                        attempt=1,
                        can_retry=False,
                        timeout=self._token_timeout(),
                        json={"app_id": app.app_id, "app_secret": app.app_secret},
                    )
                    self._tenant_token = identifier(body, "tenant_access_token", 4096)
                    expires = body.get("expire", 0)
                    ttl = min(max(expires - 60, 0), 3600) if type(expires) is int else 0
                    self._token_until = monotonic() + ttl
                    self._token_app = app
                token = self._tenant_token
                url = OPEN_APIS_PREFIX + path
                try:
                    response = client.request(
                        "GET",
                        url,
                        headers={"Authorization": f"Bearer {token}"},
                    )
                except httpx.HTTPError:
                    raise FeishuError("feishu_unavailable") from None
                if response.status_code in (401, 403):
                    raise FeishuError("source_permission_denied")
                if response.status_code == 429:
                    raise FeishuError("feishu_rate_limited")
                if response.status_code >= 500:
                    raise FeishuError("feishu_unavailable")
                if response.is_error:
                    raise FeishuError("feishu_rejected")
                return response.content
        except FeishuError as exc:
            code = str(exc)
            raise ProjectTableSourceError(code) from None

    @sensitive_variables()
    def export_spreadsheet_xlsx(self, document_id, *, max_polls=12, poll_interval=0.5):
        """通过飞书云文档导出任务获取 .xlsx 原始字节，用于精确读取隐藏行与隐藏列。"""
        created = self._request(
            "POST",
            "drive/v1/export_tasks",
            json={"file_extension": "xlsx", "token": document_id, "type": "sheet"},
        )
        ticket = created.get("ticket") if isinstance(created, dict) else None
        if not isinstance(ticket, str) or not ticket.strip():
            raise ProjectTableSourceError("upstream_invalid")
        file_token = ""
        for poll in range(max_polls):
            polled = self._request(
                "GET",
                f"drive/v1/export_tasks/{segment(ticket)}",
                params={"token": document_id},
            )
            result = polled.get("result") if isinstance(polled, dict) else None
            if not isinstance(result, dict):
                raise ProjectTableSourceError("upstream_invalid")
            job_status = result.get("job_status")
            if job_status == 0:
                file_token = str(result.get("file_token") or "")
                break
            if job_status in (1, 2):
                if poll + 1 < max_polls and poll_interval > 0:
                    sleep(poll_interval)
                continue
            raise ProjectTableSourceError("export_task_failed")
        if not file_token:
            raise ProjectTableSourceError("export_task_timeout")
        return self._download_bytes(f"drive/v1/export_tasks/file/{segment(file_token)}/download")


def segment(value):
    return quote(value, safe="")
