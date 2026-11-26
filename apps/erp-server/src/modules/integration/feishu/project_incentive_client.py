"""Read-only project bot adapter. Wire contracts: official approval v4 get/list.

attachmentV2 has a URL array and comma-separated names in ext. Unknown forms
fail closed. Signed URL queries are transient and never become file identity.
"""

import csv
import hashlib
import json
import re
import time
from contextlib import suppress
from datetime import UTC, datetime
from urllib.parse import quote, urlsplit

import httpx
from django.conf import settings
from django.utils.dateparse import parse_date, parse_datetime
from django.views.decorators.debug import sensitive_variables

from .apps import business_app
from .oauth_client import TENANT_TOKEN_URL

DEFINITION = "3F3054C4-7F77-4C43-BA19-7D9C83726514"
WIDGETS = {
    "project_name": ("widget17707719352180001", "input"),
    "execution_date": ("widget17707719524170001", "date"),
    "rules": ("widget17707145473960001", "attachmentV2"),
    "financial": ("widget17707146027640001", "attachmentV2"),
    "supplemental": ("widget17907533177550001", "attachmentV2"),
}
ROOT = "https://open.feishu.cn/open-apis"


def configured_definition():
    return getattr(settings, "PROJECT_INCENTIVE_APPROVAL_CODE", DEFINITION)


class ProjectIncentiveError(Exception):
    def __init__(self, code="source_invalid", *, retryable=False):
        self.code = code
        self.retryable = retryable
        super().__init__(code)


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise ProjectIncentiveError("source_identity_invalid")
    return value


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProjectIncentiveError("form_invalid")
        result[key] = value
    return result


def _json(value):
    try:
        return json.loads(value, object_pairs_hook=_unique)
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise ProjectIncentiveError("form_invalid") from None


def parse_form(value):
    if not isinstance(value, str) or len(value.encode()) > 1024 * 1024:
        raise ProjectIncentiveError("form_invalid")
    rows = _json(value)
    if not isinstance(rows, list) or len(rows) > 500:
        raise ProjectIncentiveError("form_invalid")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            raise ProjectIncentiveError("form_invalid")
        if row["id"] in result:
            raise ProjectIncentiveError("form_invalid")
        result[row["id"]] = row
    return result


def _url(value):
    try:
        if not isinstance(value, str) or len(value) > 8192:
            raise ValueError
        url = urlsplit(value)
        # Exact deployment-reviewed CDN hosts, never wildcard trust of a caller's URL.
        hosts = settings.PROJECT_INCENTIVE_ATTACHMENT_HOSTS
        if (
            url.scheme != "https"
            or url.hostname not in hosts
            or url.username
            or url.password
            or url.port not in (None, 443)
            or not url.path
            or any(ord(c) <= 32 or ord(c) == 127 for c in value)
        ):
            raise ValueError
        return url
    except (ValueError, TypeError):
        raise ProjectIncentiveError("attachment_host_unconfirmed") from None


@sensitive_variables()
def parse_attachment_control(control, group):
    values = control.get("value")
    if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
        raise ProjectIncentiveError("attachment_shape_unconfirmed")
    if len(values) > settings.PROJECT_INCENTIVE_MAX_FILES_PER_GROUP:
        raise ProjectIncentiveError("attachment_operational_count_limit")
    ext = control.get("ext", "")
    names = []
    if isinstance(ext, str):
        with suppress(csv.Error, StopIteration):
            names = next(csv.reader([ext], quotechar="'", skipinitialspace=True, strict=True))
    if len(names) != len(values):
        names = [f"{group}-{index + 1}" for index in range(len(values))]
    result = []
    for index, (name, url) in enumerate(zip(names, values, strict=True)):
        _url(url)
        name = re.sub(r"[\x00-\x1f\x7f/\\]", "_", name).strip()[:255] or group
        result.append(
            {
                "group": group,
                "identity": hashlib.sha256(f"{group}:{index}".encode()).hexdigest(),
                "name": name,
                "url": url,
            }
        )
    return result


@sensitive_variables()
def normalize_instance(data, instance_code):
    if (
        not isinstance(data, dict)
        or data.get("instance_code") != instance_code
        or data.get("approval_code") != configured_definition()
        or data.get("status") not in {"PENDING", "APPROVED", "REJECTED", "CANCELED", "DELETED"}
        or type(data.get("reverted")) is not bool
    ):
        raise ProjectIncentiveError("source_identity_invalid")
    status = "REVERTED" if data["reverted"] else data["status"]
    values = {
        "status": status,
        "serial_number": data.get("serial_number") or "",
        "applicant_name": "",
        "approved_at": None,
        "execution_date": None,
        "project_name": "",
    }
    attachments, errors = [], []
    if status == "APPROVED":
        controls = parse_form(data.get("form"))
        for logical, (widget, kind) in WIDGETS.items():
            control = controls.get(widget)
            if control is None and logical == "supplemental":
                continue
            if not control or control.get("type") != kind:
                raise ProjectIncentiveError("fields_changed")
            if kind == "attachmentV2":
                try:
                    files = parse_attachment_control(control, logical)
                    if not files and logical != "supplemental":
                        raise ProjectIncentiveError("required_attachment_missing")
                    attachments.extend(files)
                except ProjectIncentiveError as exc:
                    errors.append({"group": logical, "code": exc.code})
            else:
                value = control.get("value")
                if not isinstance(value, str) or not value.strip():
                    raise ProjectIncentiveError("fields_invalid")
                if logical == "execution_date":
                    try:
                        parsed = parse_date(value)
                        if parsed is None:
                            moment = parse_datetime(value)
                            parsed = moment.date() if moment else None
                        if parsed is None:
                            raise ValueError
                    except ValueError:
                        raise ProjectIncentiveError("execution_date_invalid") from None
                    values[logical] = parsed
                else:
                    values[logical] = value.strip()
        try:
            values["approved_at"] = datetime.fromtimestamp(int(data["end_time"]) / 1000, UTC)
            if int(data["end_time"]) <= 0:
                raise ValueError
        except (KeyError, ValueError, TypeError, OverflowError, OSError):
            raise ProjectIncentiveError("approved_time_invalid") from None
    stable = {
        **values,
        "files": [{k: v for k, v in f.items() if k != "url"} for f in attachments],
        "attachment_errors": errors,
    }
    values["digest"] = hashlib.sha256(
        json.dumps(stable, sort_keys=True, default=str).encode()
    ).hexdigest()
    return {"values": values, "attachments": attachments, "attachment_errors": errors}


class FeishuProjectIncentiveClient:
    def __init__(self, source, *, transport=None):
        self.source = source
        self.app = business_app("project")
        self.transport = transport
        if (
            not self.app.app_id
            or not self.app.app_secret
            or source.app_id != self.app.app_id
            or source.tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS
            or source.approval_code != configured_definition()
        ):
            raise ProjectIncentiveError("project_app_not_configured")

    @sensitive_variables()
    def _request(self, client, method, url, **kwargs):
        deadline = time.monotonic() + 30
        try:
            with client.stream(method, url, **kwargs) as response:
                if response.status_code == 429 or response.status_code >= 500:
                    raise ProjectIncentiveError("source_unavailable", retryable=True)
                if response.status_code != 200:
                    raise ProjectIncentiveError("source_rejected")
                content = bytearray()
                for chunk in response.iter_bytes():
                    if time.monotonic() > deadline:
                        raise ProjectIncentiveError("source_read_timeout", retryable=True)
                    content.extend(chunk)
                    if len(content) > 2 * 1024 * 1024:
                        raise ProjectIncentiveError("source_response_limit")
        except httpx.HTTPError:
            raise ProjectIncentiveError("source_unavailable", retryable=True) from None
        body = _json(content)
        if not isinstance(body, dict) or type(body.get("code")) is not int or body["code"] != 0:
            raise ProjectIncentiveError("source_rejected")
        return body

    @sensitive_variables()
    def _read(self, path, params=None):
        with httpx.Client(
            timeout=15, follow_redirects=False, trust_env=False, transport=self.transport
        ) as client:
            token = self._request(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={"app_id": self.app.app_id, "app_secret": self.app.app_secret},
            ).get("tenant_access_token")
            if not isinstance(token, str) or not re.fullmatch(r"[!-~]{1,4096}", token):
                raise ProjectIncentiveError("source_rejected")
            headers = {"Authorization": f"Bearer {token}"}
            tenant = (
                self._request(client, "GET", ROOT + "/tenant/v2/tenant/query", headers=headers)
                .get("data", {})
                .get("tenant", {})
            )
            if tenant.get("tenant_key") != self.source.tenant_key:
                raise ProjectIncentiveError("tenant_mismatch")
            return self._request(client, "GET", ROOT + path, headers=headers, params=params).get(
                "data"
            )

    def fetch_instance(self, code):
        data = self._read(
            "/approval/v4/instances/" + quote(identifier(code), safe=""),
            {"locale": "zh-CN", "user_id_type": "open_id"},
        )
        return normalize_instance(data, code)

    def verify_definition(self):
        data = self._read("/approval/v4/approvals/" + configured_definition())
        controls = parse_form(data.get("form") if isinstance(data, dict) else None)
        for logical, (widget, kind) in WIDGETS.items():
            control = controls.get(widget, {})
            if control.get("type") != kind or control.get("required") != (
                logical != "supplemental"
            ):
                raise ProjectIncentiveError("definition_changed")

    def list_instances(self, start, end, page_token=""):
        if not 0 < (end - start).total_seconds() <= 10 * 3600:
            raise ProjectIncentiveError("poll_window_invalid")
        data = self._read(
            "/approval/v4/instances",
            {
                "approval_code": configured_definition(),
                "start_time": int(start.timestamp() * 1000),
                "end_time": int(end.timestamp() * 1000),
                "page_size": 100,
                "page_token": page_token,
            },
        )
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("instance_code_list"), list)
            or type(data.get("has_more")) is not bool
        ):
            raise ProjectIncentiveError("poll_response_invalid")
        codes = [identifier(code) for code in data["instance_code_list"]]
        token = data.get("page_token") or ""
        if (
            len(codes) > 100
            or not isinstance(token, str)
            or (data["has_more"] and (not token or token == page_token))
        ):
            raise ProjectIncentiveError("poll_response_invalid")
        return codes, token, data["has_more"]


@sensitive_variables()
def download_attachment(url, *, transport=None):
    _url(url)
    budget = settings.PROJECT_INCENTIVE_ATTACHMENT_READ_SECONDS
    if not 0 < budget <= 180:
        raise ProjectIncentiveError("attachment_operational_timeout_config_invalid")
    deadline = time.monotonic() + budget
    try:
        with (
            httpx.Client(
                timeout=30, follow_redirects=False, trust_env=False, transport=transport
            ) as client,
            client.stream("GET", url) as response,
        ):
            if response.status_code != 200:
                raise ProjectIncentiveError("attachment_unavailable", retryable=True)
            content = bytearray()
            for chunk in response.iter_bytes():
                if time.monotonic() > deadline:
                    raise ProjectIncentiveError("attachment_unavailable", retryable=True)
                content.extend(chunk)
                if len(content) > settings.PROJECT_INCENTIVE_MAX_ATTACHMENT_BYTES:
                    raise ProjectIncentiveError("attachment_operational_size_limit")
            if not content:
                raise ProjectIncentiveError("attachment_empty")
            return bytes(content)
    except httpx.HTTPError:
        raise ProjectIncentiveError("attachment_unavailable", retryable=True) from None
