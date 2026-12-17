"""Finance-only source reads, isolated from HR mappings and login credentials."""

import json
import re
from collections.abc import Mapping
from urllib.parse import quote

import httpx
from django.views.decorators.debug import sensitive_variables

from ..dto.finance_approval_source import (
    FinanceApprovalInstancePage,
    FinanceApprovalSource,
    FinanceApprovalSourceError,
)
from .apps import business_app
from .oauth_client import TENANT_TOKEN_URL

_INSTANCE_URL = "https://open.feishu.cn/open-apis/approval/v4/instances/"
_TYPES = {"PROJECT_PAYMENT", "EXPENSE_CLAIM", "CORPORATE_PAYMENT", "LOAN_REQUEST"}
_STATUSES = {"PENDING", "APPROVED", "REJECTED", "CANCELED", "DELETED"}
_MAX_BODY = 1048576
_MAX_FORM = 262144


def _identifier(value, code="finance_approval_source_invalid"):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value):
        raise FinanceApprovalSourceError(code)
    return value


@sensitive_variables()
def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise FinanceApprovalSourceError()
        result[key] = value
    return result


@sensitive_variables()
def _load_json(value):
    try:
        return json.loads(value, object_pairs_hook=_unique_object)
    except (ValueError, UnicodeError, RecursionError):
        raise FinanceApprovalSourceError() from None


def _timestamp(value):
    if value is None:
        return None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,16}", value):
        value = int(value)
    if type(value) is not int or not 0 <= value < 10000000000000000:
        raise FinanceApprovalSourceError()
    return value


class FeishuFinanceApprovalClient:
    allowed_types = _TYPES

    def __init__(self, *, definitions, transport=None):
        # An internal caller supplies reviewed configuration. Unconfirmed types have
        # no default mapping, and a source definition cannot represent two types.
        if not isinstance(definitions, Mapping):
            raise FinanceApprovalSourceError("finance_approval_config_invalid")
        self._definitions = dict(definitions)
        if any(kind not in self.allowed_types for kind in self._definitions):
            raise FinanceApprovalSourceError("finance_approval_config_invalid")
        for code in self._definitions.values():
            _identifier(code, "finance_approval_config_invalid")
        if len(set(self._definitions.values())) != len(self._definitions):
            raise FinanceApprovalSourceError("finance_approval_config_invalid")
        self._app = business_app("finance")
        self._transport = transport

    @sensitive_variables()
    def _json(self, client, method, url, **kwargs):
        try:
            with client.stream(method, url, **kwargs) as response:
                if response.status_code == 429 or response.status_code >= 500:
                    raise FinanceApprovalSourceError("finance_approval_unavailable", retryable=True)
                if response.status_code != 200:
                    raise FinanceApprovalSourceError("finance_approval_rejected")
                raw = bytearray()
                for chunk in response.iter_bytes(chunk_size=65536):
                    raw.extend(chunk)
                    if len(raw) > _MAX_BODY:
                        raise FinanceApprovalSourceError()
        except httpx.HTTPError:
            raise FinanceApprovalSourceError(
                "finance_approval_unavailable", retryable=True
            ) from None
        body = _load_json(raw)
        if not isinstance(body, dict) or type(body.get("code")) is not int:
            raise FinanceApprovalSourceError()
        if body["code"] != 0:
            raise FinanceApprovalSourceError("finance_approval_rejected")
        return body

    @sensitive_variables()
    def fetch_instance(self, approval_type, instance_code) -> FinanceApprovalSource:
        if not isinstance(approval_type, str):
            raise FinanceApprovalSourceError("finance_approval_not_configured")
        approval_code = self._definitions.get(approval_type)
        if not approval_code or not self._app.app_id or not self._app.app_secret:
            raise FinanceApprovalSourceError("finance_approval_not_configured")
        instance_code = _identifier(instance_code)
        with httpx.Client(timeout=10, follow_redirects=False, transport=self._transport) as client:
            token = self._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={"app_id": self._app.app_id, "app_secret": self._app.app_secret},
            ).get("tenant_access_token")
            if (
                not isinstance(token, str)
                or not token
                or len(token) > 4096
                or not token.isascii()
                or any(ord(char) <= 32 or ord(char) == 127 for char in token)
            ):
                raise FinanceApprovalSourceError()
            data = self._json(
                client,
                "GET",
                _INSTANCE_URL + quote(instance_code, safe=""),
                headers={"Authorization": f"Bearer {token}"},
                params={"locale": "zh-CN", "user_id_type": "open_id"},
            ).get("data")
        if (
            not isinstance(data, dict)
            or data.get("instance_code") != instance_code
            or data.get("approval_code") != approval_code
            or not isinstance(data.get("status"), str)
            or (approval_type != "PROJECT_PAYMENT" and data.get("status") not in _STATUSES)
            or not data.get("status")
            or len(data.get("status")) > 128
            or type(data.get("reverted")) is not bool
        ):
            raise FinanceApprovalSourceError()
        form = data.get("form")
        if not isinstance(form, str):
            raise FinanceApprovalSourceError()
        try:
            if len(form.encode("utf-8")) > _MAX_FORM:
                raise FinanceApprovalSourceError()
        except UnicodeError:
            raise FinanceApprovalSourceError() from None
        controls = _load_json(form)
        if (
            not isinstance(controls, list)
            or len(controls) > 500
            or not all(isinstance(control, dict) for control in controls)
        ):
            raise FinanceApprovalSourceError()
        if any(
            not isinstance(control.get("type"), str) or not control["type"] for control in controls
        ):
            raise FinanceApprovalSourceError()
        ids = [control.get("id") for control in controls]
        if any(not isinstance(value, str) or not value for value in ids) or len(ids) != len(
            set(ids)
        ):
            raise FinanceApprovalSourceError()
        serial = data.get("serial_number")
        if serial is not None and (not isinstance(serial, str) or len(serial) > 128):
            raise FinanceApprovalSourceError()
        applicant = data.get("open_id", "")
        if not isinstance(applicant, str) or len(applicant) > 128:
            raise FinanceApprovalSourceError()
        return FinanceApprovalSource(
            app_id=self._app.app_id,
            approval_type=approval_type,
            approval_code=approval_code,
            instance_code=instance_code,
            status=data["status"],
            reverted=data["reverted"],
            form_json=form,
            serial_number=serial,
            applicant_open_id=applicant,
            start_time=_timestamp(data.get("start_time")),
            end_time=_timestamp(data.get("end_time")),
        )

    @sensitive_variables()
    def query_instances(self, approval_type, *, page_token=""):
        code = self._definitions.get(approval_type)
        if not code or not self._app.app_id or not self._app.app_secret:
            raise FinanceApprovalSourceError("finance_approval_not_configured")
        if not isinstance(page_token, str) or len(page_token) > 4096:
            raise FinanceApprovalSourceError()
        with httpx.Client(timeout=10, follow_redirects=False, transport=self._transport) as client:
            token = self._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={"app_id": self._app.app_id, "app_secret": self._app.app_secret},
            ).get("tenant_access_token")
            if (
                not isinstance(token, str)
                or not token
                or len(token) > 4096
                or not token.isascii()
                or any(ord(c) <= 32 or ord(c) == 127 for c in token)
            ):
                raise FinanceApprovalSourceError()
            params = {"page_size": 20, "user_id_type": "open_id"}
            if page_token:
                params["page_token"] = page_token
            data = self._json(
                client,
                "POST",
                _INSTANCE_URL + "query",
                params=params,
                json={"approval_code": code, "with_revoked_instance": True},
                headers={"Authorization": f"Bearer {token}"},
            ).get("data")
        if not isinstance(data, dict) or type(data.get("has_more")) is not bool:
            raise FinanceApprovalSourceError()
        rows, cursor = data.get("instance_list"), data.get("page_token", "")
        if (
            not isinstance(rows, list)
            or len(rows) > 20
            or not isinstance(cursor, str)
            or len(cursor) > 4096
            or data["has_more"]
            and (not cursor or cursor == page_token)
        ):
            raise FinanceApprovalSourceError()
        codes = []
        statuses = []
        for row in rows:
            if (
                not isinstance(row, dict)
                or not isinstance(row.get("approval"), dict)
                or row["approval"].get("code") != code
                or not isinstance(row.get("instance"), dict)
            ):
                raise FinanceApprovalSourceError()
            codes.append(_identifier(row["instance"].get("code")))
            status = row["instance"].get("status", "")
            if not isinstance(status, str) or len(status) > 128:
                raise FinanceApprovalSourceError()
            statuses.append({"approved": "APPROVED", "pending": "PENDING"}.get(status, ""))
        return FinanceApprovalInstancePage(tuple(codes), data["has_more"], cursor, tuple(statuses))
