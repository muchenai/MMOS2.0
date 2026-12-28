"""固定飞书域名的只读审批实例适配；不将响应直接写入 HR。"""

import json
import re
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import httpx
from django.views.decorators.debug import sensitive_variables

from .approval_controls import project_approval_controls
from .approval_field_mapping import DISPLAY_MAPPINGS, MAPPINGS
from .apps import approval_app, approval_app_for_id, business_app
from .attendance_forms import form_spec_for, read_form_detail
from .finance_approval_attachments import validated_url
from .hr_approval_forms import (
    _extract_attachment_names,
    _index_controls,
    extract_hr_display_form,
)
from .oauth_client import TENANT_TOKEN_URL
from .outing import OUTING_CODES, read_outing_form

INSTANCE_URL = "https://open.feishu.cn/open-apis/approval/v4/instances/"
# 飞书频控、临时 token 刷新与审批服务短暂繁忙错误码，按可重试异常处理。
RETRYABLE_UPSTREAM_CODES = frozenset(
    {99991400, 99991401, 99991403, 99991661, 99991663, 99991664, 99991668, 1390003}
)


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
    start_time: datetime | None = None
    end_time: datetime | None = None

    @property
    def actionable(self):
        return self.status == "APPROVED" and not self.reverted


@dataclass(frozen=True)
class ApprovalDisplayDetail:
    instance: ApprovalInstanceDetail = field(repr=False)
    serial_number: str | None
    # 外出/请假/加班的组控件明细；其他审批为 None。
    form_fields: dict | None = field(default=None, repr=False)


def _form_reader(approval_code, app):
    """只有人事应用读到的考勤类审批才有表单明细读取器。"""
    if app != business_app("hr"):
        return None
    if approval_code in OUTING_CODES:
        return read_outing_form
    if form_spec_for(approval_code) is not None:
        return lambda controls: read_form_detail(approval_code, controls)
    return None


@dataclass(frozen=True)
class ApprovalInstancePage:
    instance_codes: tuple[str, ...]
    has_more: bool
    page_token: str | None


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
        upstream_code = body.get("code") if isinstance(body, dict) else None
        if type(upstream_code) is int and upstream_code in RETRYABLE_UPSTREAM_CODES:
            raise ApprovalReadError(
                "approval_read_unavailable", retryable=True, upstream_code=upstream_code
            )
        if (
            response.status_code != 200
            or not isinstance(body, dict)
            or type(upstream_code) is not int
            or upstream_code != 0
        ):
            raise ApprovalReadError("approval_read_rejected", upstream_code=upstream_code)
        return body

    @sensitive_variables()
    def fetch_instance(self, instance_code, approval_code) -> ApprovalInstanceDetail:
        return self._fetch_instance(instance_code, approval_code)[0]

    @sensitive_variables()
    def fetch_display_metadata(self, instance_code, approval_code) -> ApprovalDisplayDetail:
        detail, serial, fields = self._fetch_instance(instance_code, approval_code, display=True)
        return ApprovalDisplayDetail(detail, serial, fields)

    @sensitive_variables()
    def fetch_evidence_attachment_urls(
        self, instance_code: str, approval_code: str, widget_id: str
    ) -> list[tuple[str, str]]:
        """实时读取飞书审批实例指定附件控件，经严格域名白名单校验后返回 (url, name) 列表。"""
        instance_code, approval_code = _identifier(instance_code), _identifier(approval_code)
        if not self.app.app_id or not self.app.app_secret:
            raise ApprovalReadError("approval_read_not_configured")
        with httpx.Client(timeout=10, follow_redirects=False, transport=self.transport) as client:
            token = self._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={"app_id": self.app.app_id, "app_secret": self.app.app_secret},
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
                    "nested_mutable_group": "false",
                },
            ).get("data")
        if (
            not isinstance(data, dict)
            or data.get("instance_code") != instance_code
            or data.get("approval_code") != approval_code
        ):
            raise ApprovalReadError()
        form = data.get("form")
        if not isinstance(form, str) or len(form.encode()) > 262144:
            raise ApprovalReadError()
        try:
            controls = json.loads(form)
        except (ValueError, UnicodeError, RecursionError):
            raise ApprovalReadError() from None
        if not isinstance(controls, list) or len(controls) > 500:
            raise ApprovalReadError()
        control = _index_controls(controls).get(widget_id)
        if not isinstance(control, dict) or not isinstance(control.get("value"), list):
            return []
        raw_items = [item for item in control["value"] if item is not None and item != ""]
        safe_names = _extract_attachment_names(control)
        results: list[tuple[str, str]] = []
        for idx, item in enumerate(raw_items[:20]):
            raw_url = item.get("url") if isinstance(item, dict) else item
            if not isinstance(raw_url, str) or not raw_url.strip():
                raise ApprovalReadError("approval_detail_invalid")
            url = validated_url(raw_url.strip())
            display_name = (
                str(safe_names[idx]["name"]) if idx < len(safe_names) else f"证明材料 {idx + 1}"
            )
            results.append((url, display_name))
        return results

    @sensitive_variables()
    def list_instances(
        self, approval_code, *, start_time, end_time, page_token=None, page_size=100
    ):
        """Official creation-time index, one bounded page; callers persist continuation."""
        approval_code = _identifier(approval_code)
        if (
            not isinstance(start_time, datetime)
            or not isinstance(end_time, datetime)
            or start_time.tzinfo is None
            or end_time.tzinfo is None
            or not timedelta(0) < end_time - start_time <= timedelta(days=7)
            or type(page_size) is not int
            or not 1 <= page_size <= 100
            or page_token is not None
            and (not isinstance(page_token, str) or not page_token or len(page_token) > 4096)
        ):
            raise ApprovalReadError("approval_scan_bounds_invalid")
        is_hr_outing = (
            approval_code in OUTING_CODES and self.app.app_id == business_app("hr").app_id
        )
        if (
            not is_hr_outing
            and not any(m.approval_code == approval_code for m in DISPLAY_MAPPINGS.values())
            or not self.app.app_id
            or not self.app.app_secret
        ):
            raise ApprovalReadError("approval_read_not_configured")
        params = dict(
            approval_code=approval_code,
            start_time=str(int(start_time.timestamp() * 1000)),
            end_time=str(int(end_time.timestamp() * 1000)),
            page_size=page_size,
        )
        if page_token is not None:
            params["page_token"] = page_token
        with httpx.Client(timeout=10, follow_redirects=False, transport=self.transport) as client:
            token = self._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={"app_id": self.app.app_id, "app_secret": self.app.app_secret},
            ).get("tenant_access_token")
            if not isinstance(token, str) or not token or len(token) > 4096:
                raise ApprovalReadError()
            data = self._json(
                client,
                "GET",
                INSTANCE_URL.rstrip("/"),
                headers={"Authorization": f"Bearer {token}"},
                params=params,
            ).get("data")
        if not isinstance(data, dict) or type(data.get("has_more")) is not bool:
            raise ApprovalReadError()
        codes = data.get("instance_code_list")
        if not isinstance(codes, list) or len(codes) > page_size:
            raise ApprovalReadError()
        codes = tuple(_identifier(code) for code in codes)
        token = data.get("page_token")
        if data["has_more"] and (
            not isinstance(token, str) or not token or len(token) > 4096 or token == page_token
        ):
            raise ApprovalReadError()
        return ApprovalInstancePage(codes, data["has_more"], token if data["has_more"] else None)

    @sensitive_variables()
    def _fetch_instance(self, instance_code, approval_code, *, display=False):
        instance_code, approval_code = _identifier(instance_code), _identifier(approval_code)
        execution_mapping = next(
            (m for m in MAPPINGS.values() if m.approval_code == approval_code), None
        )
        mapping = next(
            (m for m in DISPLAY_MAPPINGS.values() if m.approval_code == approval_code), None
        )
        reader = _form_reader(approval_code, self.app) if display else None
        if (
            (execution_mapping is None and not display)
            or (mapping is None and reader is None)
            or not self.app.app_id
            or not self.app.app_secret
        ):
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
            projection = mapping if display else execution_mapping
            if display and reader is None:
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
            # 组控件审批（外出/请假/加班）保留读取器归一后的明细；
            # 若声明了 FORM_CONTACT 主体控件（如加班人 widgetWorkGroupOvertimeWorkers），
            # 额外只投影该主体联系人控件供归属匹配，不泄露其他原始字段。
            if reader:
                if (
                    display
                    and mapping is not None
                    and mapping.subject_policy == "FORM_CONTACT"
                    and mapping.subject_widget_id
                ):
                    safe = project_approval_controls(controls, replace(mapping, fields={}))
                else:
                    safe = ()
            else:
                safe = project_approval_controls(controls, projection)
            form_fields = (
                reader(controls)
                if reader
                else (extract_hr_display_form(mapping, controls) if display else None)
            )
        except ValueError:
            raise ApprovalReadError() from None
        serial = data.get("serial_number") if display else None
        if serial is not None and (
            not isinstance(serial, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", serial)
        ):
            raise ApprovalReadError()
        start_time = data.get("start_time")
        if start_time is not None:
            if not isinstance(start_time, str) or not re.fullmatch(r"\d{13}", start_time):
                raise ApprovalReadError("approval_creation_time_invalid")
            try:
                start_time = datetime.fromtimestamp(int(start_time) / 1000, UTC)
            except (OverflowError, OSError, ValueError):
                raise ApprovalReadError("approval_creation_time_invalid") from None
        end_time = None
        raw_end = data.get("end_time")
        if (
            execution_mapping
            and execution_mapping.approval_type == "PERSONAL_INFO_CHANGE"
            and not display
        ):
            if data["status"] == "APPROVED" and not data["reverted"]:
                if not isinstance(raw_end, str) or not re.fullmatch(r"\d{13}", raw_end):
                    raise ApprovalReadError("personal_info_approval_time_invalid")
                end_time = datetime.fromtimestamp(int(raw_end) / 1000, UTC)
                if start_time is None or end_time < start_time:
                    raise ApprovalReadError("personal_info_approval_time_invalid")
        elif isinstance(raw_end, str) and re.fullmatch(r"\d{13}", raw_end) and raw_end != "0":
            end_time = datetime.fromtimestamp(int(raw_end) / 1000, UTC)
        return (
            ApprovalInstanceDetail(
                instance_code,
                approval_code,
                data["status"],
                data["reverted"],
                open_id,
                safe,
                start_time,
                end_time,
            ),
            serial,
            form_fields,
        )
