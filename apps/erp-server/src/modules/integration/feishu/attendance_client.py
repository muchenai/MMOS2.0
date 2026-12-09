"""Small, read-only adapter for the Feishu Attendance server APIs."""

import json
from contextlib import suppress
from time import monotonic, perf_counter

import httpx
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from .apps import business_app
from .oauth_client import TENANT_TOKEN_URL, FeishuError, identifier, object_field


class FeishuAttendanceError(FeishuError):
    """Stable errors that the integration use case can persist safely."""


class FeishuAttendanceClient:
    def __init__(self, transport=None):
        self.transport = transport
        self._tenant_token = None
        self._token_until = 0.0
        self._token_app = None

    def query_user_tasks(self, user_id, start_date, end_date, *, employee_type="employee_id"):
        return self._request(
            "POST",
            "attendance/v1/user_tasks/query",
            params={
                "employee_type": employee_type,
                "ignore_invalid_users": "true",
                "include_terminated_user": "true",
            },
            json={
                "user_ids": [user_id],
                "check_date_from": int(start_date.strftime("%Y%m%d")),
                "check_date_to": int(end_date.strftime("%Y%m%d")),
            },
        )

    def query_user_stats(self, user_id, start_date, end_date, *, employee_type="employee_id"):
        return self._request(
            "POST",
            "attendance/v1/user_stats_datas/query",
            params={"employee_type": employee_type},
            json={
                "locale": "zh",
                "stats_type": "month",
                "start_date": int(start_date.strftime("%Y%m%d")),
                "end_date": int(end_date.strftime("%Y%m%d")),
                "user_ids": [user_id],
                "need_history": True,
                "current_group_only": False,
                "user_id": user_id,
            },
        )

    @sensitive_variables()
    def _request(self, method, path, *, params, json):
        app = business_app("hr").require_credentials()
        with httpx.Client(timeout=15, follow_redirects=False, transport=self.transport) as client:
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
            try:
                body = self._json(
                    client,
                    method,
                    "https://open.feishu.cn/open-apis/" + path,
                    params=params,
                    json=json,
                    headers={
                        "Authorization": f"Bearer {self._tenant_token}",
                        "Content-Type": "application/json; charset=utf-8",
                    },
                )
            except FeishuError:
                self._tenant_token = None
                self._token_until = 0
                raise
            return object_field(body, "data")

    @sensitive_variables()
    def _json(self, client, method, url, **kwargs):
        try:
            started = perf_counter()
            try:
                response = client.request(method, url, **kwargs)
            finally:
                if getattr(settings, "QUERY_OBSERVATION_ENABLED", False):
                    with suppress(Exception):
                        # Do not log URL query strings, user IDs, tokens, or response bodies.
                        import logging

                        logging.getLogger("erp_server.query_observation").info(
                            json.dumps(
                                {
                                    "event": "feishu_attendance_timing",
                                    "duration_ms": round((perf_counter() - started) * 1000, 3),
                                }
                            )
                        )
        except httpx.HTTPError:
            raise FeishuAttendanceError("feishu_unavailable") from None
        if response.status_code == 429:
            raise FeishuAttendanceError("feishu_rate_limited")
        if response.status_code >= 500:
            raise FeishuAttendanceError("feishu_unavailable")
        if response.status_code in (401, 403):
            raise FeishuAttendanceError("source_permission_denied")
        if response.is_error:
            raise FeishuAttendanceError("feishu_rejected")
        try:
            body = response.json()
        except ValueError:
            raise FeishuAttendanceError("upstream_invalid") from None
        if not isinstance(body, dict):
            raise FeishuAttendanceError("upstream_invalid")
        code = body.get("code", 0)
        if code != 0 or body.get("error"):
            if code in (1220005, 1220004, 99991672, 99991676, 99991679):
                raise FeishuAttendanceError("source_permission_denied")
            if code == 99991400:
                raise FeishuAttendanceError("feishu_rate_limited")
            raise FeishuAttendanceError("feishu_rejected")
        return body
