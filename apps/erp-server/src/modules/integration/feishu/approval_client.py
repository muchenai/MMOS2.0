"""固定飞书域名的只读审批实例适配；不将响应直接写入 HR。"""

import json
import re
from dataclasses import dataclass, field, replace
from urllib.parse import quote

import httpx
from django.views.decorators.debug import sensitive_variables

from .approval_controls import project_approval_controls
from .approval_field_mapping import MAPPINGS
from .apps import approval_app, approval_app_for_id
from .oauth_client import TENANT_TOKEN_URL

INSTANCE_URL = "https://open.feishu.cn/open-apis/approval/v4/instances/"


class ApprovalReadError(ValueError):
    def __init__(self, code="approval_detail_invalid", *, retryable=False, upstream_code=None):
        self.code, self.retryable = code, retryable
        self.upstream_code = upstream_code if type(upstream_code) is int else None
        super().__init__(code)


@dataclass(frozen=True)
class ApprovalInstanceDetail:
    instance_code: str
    approval_code: str
    status: str
    reverted: bool
    initiator_open_id: str
    controls: tuple[dict, ...] = field(repr=False)

    @property
    def actionable(self):
        return self.status == "APPROVED" and not self.reverted


@dataclass(frozen=True)
class ApprovalDisplayDetail:
    instance: ApprovalInstanceDetail = field(repr=False)
    serial_number: str | None


def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value):
        raise ApprovalReadError()
    return value


class FeishuApprovalClient:
    def __init__(self, transport=None, *, app_id=None):
        self.transport = transport
        self.app = approval_app_for_id(app_id) if app_id is not None else approval_app()

    @sensitive_variables()
    def _json(self, client, method, url, **kwargs):
        try:
            response = client.request(method, url, **kwargs)
        except httpx.HTTPError:
            raise ApprovalReadError("approval_read_unavailable", retryable=True) from None
        if response.status_code == 429 or response.status_code >= 500:
            raise ApprovalReadError("approval_read_unavailable", retryable=True)
        if len(response.content) > 1048576:
            raise ApprovalReadError()
        try:
            body = response.json()
        except ValueError:
            raise ApprovalReadError() from None
        if (
            response.status_code != 200
            or not isinstance(body, dict)
            or type(body.get("code")) is not int
            or body["code"] != 0
        ):
            raise ApprovalReadError(
                "approval_read_rejected",
                upstream_code=body.get("code") if isinstance(body, dict) else None,
            )
        return body

    @sensitive_variables()
    def fetch_instance(self, instance_code, approval_code) -> ApprovalInstanceDetail:
        return self._fetch_instance(instance_code, approval_code)[0]

    @sensitive_variables()
    def fetch_display_metadata(self, instance_code, approval_code) -> ApprovalDisplayDetail:
        detail, serial = self._fetch_instance(instance_code, approval_code, display=True)
        return ApprovalDisplayDetail(detail, serial)

    @sensitive_variables()
    def _fetch_instance(self, instance_code, approval_code, *, display=False):
        instance_code, approval_code = _identifier(instance_code), _identifier(approval_code)
        mapping = next((m for m in MAPPINGS.values() if m.approval_code == approval_code), None)
        if mapping is None or not self.app.app_id or not self.app.app_secret:
            raise ApprovalReadError("approval_read_not_configured")
        with httpx.Client(timeout=10, follow_redirects=False, transport=self.transport) as client:
            token = self._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={
                    "app_id": self.app.app_id,
                    "app_secret": self.app.app_secret,
                },
            ).get("tenant_access_token")
            if not isinstance(token, str) or not token or len(token) > 4096:
                raise ApprovalReadError()
            data = self._json(
                client,
                "GET",
                INSTANCE_URL + quote(instance_code, safe=""),
                headers={"Authorization": f"Bearer {token}"},
                params={
                    "locale": "zh-CN",
                    "user_id_type": "open_id",
                    # 实测嵌套引用组的 contact 没有 open_ids；扁平返回同时提供两类 ID。
                    "nested_mutable_group": "false",
                },
            ).get("data")
        if (
            not isinstance(data, dict)
            or data.get("instance_code") != instance_code
            or data.get("approval_code") != approval_code
        ):
            raise ApprovalReadError()
        open_id = _identifier(data.get("open_id"))
        if (
            not open_id.startswith("ou_")
            or type(data.get("reverted")) is not bool
            or not isinstance(data.get("status"), str)
            or data.get("status") not in {"APPROVED", "PENDING", "REJECTED", "CANCELED", "DELETED"}
        ):
            raise ApprovalReadError()
        form = data.get("form")
        if not isinstance(form, str):
            raise ApprovalReadError()
        try:
            if len(form.encode()) > 262144:
                raise ApprovalReadError()
            controls = json.loads(form)
        except (ValueError, UnicodeError, RecursionError):
            raise ApprovalReadError() from None
        if (
            not isinstance(controls, list)
            or len(controls) > 500
            or not all(isinstance(c, dict) for c in controls)
        ):
            raise ApprovalReadError()
        ids = [c.get("id") for c in controls]
        if any(not isinstance(i, str) for i in ids) or len(ids) != len(set(ids)):
            raise ApprovalReadError()
        try:
            projection = mapping
            if display:
                # Only identifiers, dates and explicit target option values survive;
                # resignation reason and narrative probation fields never leave the adapter.
                keys = {
                    "last_workday",
                    "conversion_date",
                    "effective_date",
                    "department",
                    "position",
                    "application_type",
                }
                projection = replace(
                    mapping, fields={k: v for k, v in mapping.fields.items() if k in keys}
                )
            safe = project_approval_controls(controls, projection)
        except ValueError:
            raise ApprovalReadError() from None
        serial = data.get("serial_number") if display else None
        if serial is not None and (
            not isinstance(serial, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", serial)
        ):
            raise ApprovalReadError()
        return (
            ApprovalInstanceDetail(
                instance_code, approval_code, data["status"], data["reverted"], open_id, safe
            ),
            serial,
        )
