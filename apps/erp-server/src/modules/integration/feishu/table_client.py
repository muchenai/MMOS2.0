"""Read-only table adapter, including the narrow record batch_get POST."""

import json
import logging
from contextlib import suppress
from time import monotonic, perf_counter
from urllib.parse import quote

import httpx
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from ..dto.project_tables import ProjectTableSourceError
from .apps import business_app
from .oauth_client import TENANT_TOKEN_URL, identifier, object_field


class FeishuTableClient:
    def __init__(self, transport=None):
        self.transport = transport
        self._tenant_token = None
        self._token_until = 0
        self._token_app = None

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
    def _json(self, client, method, url, **kwargs):
        """Keep deterministic failures out of retries; never expose upstream text."""
        from .oauth_client import FeishuError

        token_request = url == TENANT_TOKEN_URL
        try:
            started = perf_counter()
            try:
                response = client.request(method, url, **kwargs)
            finally:
                if getattr(settings, "QUERY_OBSERVATION_ENABLED", False):
                    with suppress(Exception):
                        logging.getLogger("erp_server.query_observation").info(
                            json.dumps(
                                {
                                    "event": "feishu_table_timing",
                                    "phase": "tenant_token" if token_request else "table_read",
                                    "duration_ms": round((perf_counter() - started) * 1000, 3),
                                }
                            )
                        )
        except httpx.HTTPError:
            raise FeishuError("feishu_unavailable") from None
        if response.status_code == 429:
            raise FeishuError("feishu_rate_limited")
        if response.status_code >= 500:
            raise FeishuError("feishu_unavailable")
        if response.status_code in (401, 403):
            raise FeishuError(
                "feishu_credentials_invalid" if token_request else "source_permission_denied"
            )
        if response.is_error:
            raise FeishuError("feishu_rejected")
        try:
            body = response.json()
        except ValueError:
            raise FeishuError("upstream_invalid") from None
        if not isinstance(body, dict):
            raise FeishuError("upstream_invalid")
        code = body.get("code", 0)
        if code == 99991400:
            raise FeishuError("feishu_rate_limited")
        if code != 0 or body.get("error"):
            if token_request:
                raise FeishuError("feishu_credentials_invalid")
            if code in (99991672, 99991676, 99991679, 99991401, 91403):
                raise FeishuError("source_permission_denied")
            raise FeishuError("feishu_rejected")
        return body

    @sensitive_variables()
    def _request(self, method, path, **kwargs):
        from .oauth_client import FeishuError

        try:
            app = business_app("project").require_credentials()
            with httpx.Client(
                timeout=15, follow_redirects=False, transport=self.transport
            ) as client:
                # One reader reuses credentials across pages; no cross-user/global cache.
                if self._token_app != app or monotonic() >= self._token_until:
                    body = self._json(
                        client,
                        "POST",
                        TENANT_TOKEN_URL,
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
                    "https://open.feishu.cn/open-apis/" + path,
                    **kwargs,
                    headers={"Authorization": f"Bearer {token}"},
                )
                return object_field(body, "data")
        except FeishuError as exc:
            self._tenant_token = None
            self._token_until = 0
            code = str(exc)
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


def segment(value):
    return quote(value, safe="")
