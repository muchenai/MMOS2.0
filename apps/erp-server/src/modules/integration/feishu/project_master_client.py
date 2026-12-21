"""Bounded Feishu 1.0 Project Master Bitable client using the isolated HR application."""

from __future__ import annotations

import json
import logging
import time
from urllib.parse import quote
from uuid import UUID

import httpx
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from .apps import business_app
from .oauth_client import TENANT_TOKEN_URL, FeishuError
from .recruitment_client import (
    HTTP_TIMEOUT_SECONDS,
    _assert_select_options_append_only,
    _clean_select_options,
    _sanitize_upstream_msg,
    _select_field_lock,
    identifier,
)

logger = logging.getLogger(__name__)

DEFAULT_PROJECT_MASTER_BASE_ID = "UvQjbxGtSaTvf9sNUppcunlEnyg"
DEFAULT_PROJECT_MASTER_TABLE_ID = "tbl4JSVcE1olorFI"
DEFAULT_SEARCH_FIELD_NAMES = ("项目名称", "项目编号")
MAX_RESPONSE_BYTES = 5_242_880
MAX_FIELD_PAGES = 10
MAX_RECORD_PAGES = 40
READ_RETRY_BACKOFF_SECONDS = 0.5
RECORD_NOT_FOUND_CODES = {1254043, 1254040}

# Frozen Python str.strip whitespace matching annotation.project_names.NAME_WHITESPACE.
NAME_WHITESPACE = (
    " \t\n\r\v\f\x1c\x1d\x1e\x1f\x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004"
    "\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000"
)


class ProjectMasterSyncError(Exception):
    def __init__(
        self,
        code: str,
        message: str = "",
        *,
        unknown: bool = False,
        record_id: str = "",
        upstream_code: int | None = None,
    ):
        self.code = code
        self.message = message or {
            "write_disabled": "飞书 1.0 项目主库同步开关未开启",
            "configuration_invalid": "HR 飞书应用凭据未配置",
            "tenant_invalid": "项目主库同步租户校验失败",
            "metadata_invalid": "飞书 1.0 项目主库字段配置读取异常",
            "metadata_limit": "飞书 1.0 项目主库字段配置超出读取上限",
            "records_limit": "飞书 1.0 项目主库记录分页超出读取上限",
            "required_field_missing": "飞书 1.0 项目主库缺少必需字段「项目名称」或类型不支持",
            "client_token_invalid": "项目主库同步请求标识必须为 UUIDv4",
            "record_id_invalid": "项目主库飞书记录标识无效",
            "record_not_found": "飞书 1.0 项目主库对应记录已不存在",
            "payload_invalid": "项目主库同步内容为空或格式无效",
            "response_invalid": "飞书响应格式异常，请核对项目主库同步结果",
            "response_too_large": "飞书响应超出大小限制",
            "upstream_unavailable": "飞书服务暂不可用，请稍后重试项目主库同步",
            "upstream_rejected": "飞书拒绝项目主库同步写入",
            "option_sync_failed": "飞书 1.0 项目主库「项目名称」单选列补齐选项失败",
        }.get(code, "飞书 1.0 项目主库同步异常")
        self.unknown = unknown
        self.record_id = record_id
        self.upstream_code = upstream_code
        super().__init__(self.message)


def normalize_project_code(value: str | None) -> str:
    return (value or "").strip().casefold()


def normalize_project_name(value: str | None) -> str:
    return (value or "").strip(NAME_WHITESPACE).casefold()


def clean_project_name(value: str | None) -> str:
    return (value or "").strip(NAME_WHITESPACE)


def _raw_cell_text(value: object) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(value)
    if isinstance(value, dict):
        if "text" in value and value["text"] is not None:
            return str(value["text"])
        if "value" in value:
            return _raw_cell_text(value["value"])
        if "name" in value and value["name"] is not None:
            return str(value["name"])
        return ""
    if isinstance(value, list):
        return "".join(_raw_cell_text(item) for item in value)
    return str(value)


def extract_cell_text(value: object) -> str:
    return _raw_cell_text(value).strip()


def match_existing_option(options: list, raw_value: str) -> str | None:
    """精确匹配优先，其次按 strip().casefold() 唯一命中已有单选选项。"""
    if not isinstance(raw_value, str) or not raw_value.strip():
        return None
    allowed = set()
    folded_matches: dict[str, list[str]] = {}
    for option in options:
        if not isinstance(option, dict):
            continue
        opt_name = option.get("name")
        if not isinstance(opt_name, str) or not opt_name.strip():
            continue
        allowed.add(opt_name)
        key = opt_name.strip().casefold()
        bucket = folded_matches.setdefault(key, [])
        if opt_name not in bucket:
            bucket.append(opt_name)
    if raw_value in allowed:
        return raw_value
    candidates = folded_matches.get(raw_value.strip().casefold(), [])
    if len(candidates) == 1:
        return candidates[0]
    return None


def _base_and_table_ids() -> tuple[str, str]:
    base_id = (
        getattr(settings, "FEISHU_PROJECT_MASTER_BASE_ID", DEFAULT_PROJECT_MASTER_BASE_ID)
        or DEFAULT_PROJECT_MASTER_BASE_ID
    ).strip()
    table_id = (
        getattr(settings, "FEISHU_PROJECT_MASTER_TABLE_ID", DEFAULT_PROJECT_MASTER_TABLE_ID)
        or DEFAULT_PROJECT_MASTER_TABLE_ID
    ).strip()
    if not identifier(base_id) or not identifier(table_id):
        raise ProjectMasterSyncError("configuration_invalid", "飞书 1.0 项目主库表配置无效")
    return base_id, table_id


def _table_url() -> str:
    base_id, table_id = _base_and_table_ids()
    return f"https://open.feishu.cn/open-apis/bitable/v1/apps/{base_id}/tables/{table_id}"


def _is_record_not_found(upstream_code: int, detail: str) -> bool:
    if upstream_code in RECORD_NOT_FOUND_CODES:
        return True
    low = (detail or "").lower()
    return "recordidnotfound" in low or "record not found" in low or "notexist" in low


def _validate_uuid4(token: str) -> str:
    try:
        parsed = UUID(str(token))
    except (ValueError, TypeError, AttributeError):
        raise ProjectMasterSyncError("client_token_invalid") from None
    if parsed.version != 4 or str(parsed) != str(token):
        raise ProjectMasterSyncError("client_token_invalid")
    return str(parsed)


class FeishuProjectMasterClient:
    """只面向飞书 1.0 项目主库（tbl4JSVcE1olorFI）的受控读写客户端。"""

    def __init__(self, transport=None):
        self.transport = transport
        self._cached_headers: dict[str, str] | None = None

    @sensitive_variables()
    def _json(
        self, client: httpx.Client, method: str, url: str, *, writing: bool = False, **kwargs
    ):
        max_attempts = 1 if writing else 2
        for attempt in range(max_attempts):
            try:
                with client.stream(method, url, **kwargs) as response:
                    if response.status_code >= 500:
                        if not writing and attempt + 1 < max_attempts:
                            time.sleep(READ_RETRY_BACKOFF_SECONDS)
                            continue
                        raise ProjectMasterSyncError("upstream_unavailable", unknown=writing)
                    chunks, size = [], 0
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > MAX_RESPONSE_BYTES:
                            raise ProjectMasterSyncError("response_too_large", unknown=writing)
                        chunks.append(chunk)
                    body = json.loads(b"".join(chunks))
                    if not isinstance(body, dict) or type(body.get("code")) is not int:
                        raise ProjectMasterSyncError("response_invalid", unknown=writing)
                    if body["code"] != 0:
                        detail = _sanitize_upstream_msg(body.get("msg"))
                        logger.warning(
                            "Feishu project master API rejected: method=%s path=%s code=%s msg=%s",
                            method,
                            url.split("?", 1)[0],
                            body["code"],
                            detail or "-",
                        )
                        error_msg = (
                            f"飞书拒绝项目主库操作，错误码 {body['code']}（{detail}）"
                            if detail
                            else f"飞书拒绝项目主库操作，错误码 {body['code']}"
                        )
                        raise ProjectMasterSyncError(
                            "upstream_rejected",
                            error_msg,
                            upstream_code=body["code"],
                        )
                    if response.status_code != 200:
                        raise ProjectMasterSyncError("response_invalid", unknown=writing)
                    return body
            except httpx.HTTPError:
                if not writing and attempt + 1 < max_attempts:
                    time.sleep(READ_RETRY_BACKOFF_SECONDS)
                    continue
                raise ProjectMasterSyncError("upstream_unavailable", unknown=writing) from None
            except (ValueError, UnicodeError):
                raise ProjectMasterSyncError("response_invalid", unknown=writing) from None
        raise ProjectMasterSyncError("upstream_unavailable", unknown=writing)

    @sensitive_variables()
    def _headers(self, client: httpx.Client) -> dict[str, str]:
        if self._cached_headers is not None:
            return dict(self._cached_headers)
        tenant_key = getattr(settings, "FEISHU_RECRUITMENT_TENANT_KEY", "")
        if not tenant_key or tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS:
            raise ProjectMasterSyncError("tenant_invalid")
        try:
            app = business_app("hr").require_credentials()
        except FeishuError:
            raise ProjectMasterSyncError("configuration_invalid") from None
        token = self._json(
            client,
            "POST",
            TENANT_TOKEN_URL,
            json={"app_id": app.app_id, "app_secret": app.app_secret},
        ).get("tenant_access_token")
        if (
            not isinstance(token, str)
            or not token
            or len(token) > 4096
            or not token.isascii()
            or any(ord(char) <= 32 or ord(char) == 127 for char in token)
        ):
            raise ProjectMasterSyncError("response_invalid")
        headers = {"Authorization": f"Bearer {token}"}
        data = self._json(
            client,
            "GET",
            "https://open.feishu.cn/open-apis/tenant/v2/tenant/query",
            headers=headers,
        ).get("data")
        tenant = data.get("tenant") if isinstance(data, dict) else None
        if not isinstance(tenant, dict) or tenant.get("tenant_key") != tenant_key:
            raise ProjectMasterSyncError("tenant_invalid")
        self._cached_headers = dict(headers)
        return headers

    def fields(self) -> list[dict]:
        table_url = _table_url()
        items, seen, token = [], set(), ""
        with httpx.Client(
            timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False, transport=self.transport
        ) as client:
            headers = self._headers(client)
            for _ in range(MAX_FIELD_PAGES):
                params: dict[str, object] = {"page_size": 100}
                if token:
                    params["page_token"] = token
                data = self._json(
                    client, "GET", table_url + "/fields", headers=headers, params=params
                ).get("data")
                if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                    raise ProjectMasterSyncError("metadata_invalid")
                items.extend(data["items"])
                if data.get("has_more") is False:
                    return items
                token = data.get("page_token")
                if (
                    data.get("has_more") is not True
                    or not isinstance(token, str)
                    or not token
                    or len(token) > 1024
                    or token in seen
                ):
                    raise ProjectMasterSyncError("metadata_invalid")
                seen.add(token)
        raise ProjectMasterSyncError("metadata_limit")

    def list_records(self, *, field_names: list[str] | None = None) -> list[dict]:
        """用 POST /records/search 仅拉指定列，避开 1.0 项目主库 60+ 公式列超时或超限。"""
        selected_fields = [
            name.strip()
            for name in (field_names or DEFAULT_SEARCH_FIELD_NAMES)
            if isinstance(name, str) and name.strip()
        ]
        selected_fields = list(dict.fromkeys(selected_fields)) or list(DEFAULT_SEARCH_FIELD_NAMES)
        table_url = _table_url()
        items, seen, token = [], set(), ""
        with httpx.Client(
            timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False, transport=self.transport
        ) as client:
            headers = self._headers(client)
            for _ in range(MAX_RECORD_PAGES):
                params: dict[str, object] = {"page_size": 500, "user_id_type": "user_id"}
                if token:
                    params["page_token"] = token
                data = self._json(
                    client,
                    "POST",
                    table_url + "/records/search",
                    headers=headers,
                    params=params,
                    json={"field_names": selected_fields},
                ).get("data")
                if not isinstance(data, dict):
                    raise ProjectMasterSyncError("response_invalid")
                page_items = data.get("items")
                if page_items is None:
                    page_items = []
                if not isinstance(page_items, list):
                    raise ProjectMasterSyncError("response_invalid")
                items.extend(page_items)
                if data.get("has_more") is False:
                    return items
                token = data.get("page_token")
                if (
                    data.get("has_more") is not True
                    or not isinstance(token, str)
                    or not token
                    or len(token) > 1024
                    or token in seen
                ):
                    raise ProjectMasterSyncError("response_invalid")
                seen.add(token)
        raise ProjectMasterSyncError("records_limit")

    @sensitive_variables()
    def ensure_name_option(self, name: str, *, field_meta: dict | None = None) -> dict:
        """在项目主库「项目名称」单选列补齐选项（只增不删，绝不插入数据行）。"""
        if not getattr(settings, "FEISHU_PROJECT_MASTER_WRITE_ENABLED", False):
            raise ProjectMasterSyncError("write_disabled")
        clean_val = clean_project_name(name)
        if not clean_val:
            raise ProjectMasterSyncError("payload_invalid", "项目/岗位名称不能为空")

        if field_meta is None:
            metadata = self.fields()
            field_meta = next(
                (
                    item
                    for item in metadata
                    if isinstance(item, dict) and item.get("field_name") == "项目名称"
                ),
                None,
            )
        if not isinstance(field_meta, dict):
            raise ProjectMasterSyncError(
                "required_field_missing", "飞书 1.0 项目主库缺少「项目名称」字段"
            )
        field_id = field_meta.get("field_id")
        field_name = field_meta.get("field_name")
        field_type = field_meta.get("type")
        if not identifier(field_id) or field_name != "项目名称":
            raise ProjectMasterSyncError("metadata_invalid")
        if field_type == 1:
            return {"field": field_meta, "option_name": clean_val, "added": False}
        if field_type != 3:
            raise ProjectMasterSyncError(
                "required_field_missing",
                f"飞书 1.0 项目主库「项目名称」字段类型不支持（type={field_type}）",
            )

        prop = field_meta.get("property") if isinstance(field_meta.get("property"), dict) else {}
        existing = prop.get("options") if isinstance(prop.get("options"), list) else []
        matched = match_existing_option(existing, clean_val)
        if matched is not None:
            return {"field": field_meta, "option_name": matched, "added": False}

        _, added = _clean_select_options(existing, [clean_val])
        if added == 0:
            return {"field": field_meta, "option_name": clean_val, "added": False}

        base_id, table_id = _base_and_table_ids()
        table_url = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{base_id}/tables/{table_id}"
        with _select_field_lock(base_id, table_id, field_id):
            fresh_metadata = self.fields()
            fresh_field = next(
                (
                    item
                    for item in fresh_metadata
                    if isinstance(item, dict) and item.get("field_id") == field_id
                ),
                None,
            )
            if fresh_field is None:
                fresh_field = next(
                    (
                        item
                        for item in fresh_metadata
                        if isinstance(item, dict) and item.get("field_name") == "项目名称"
                    ),
                    None,
                )
            if not isinstance(fresh_field, dict):
                raise ProjectMasterSyncError(
                    "required_field_missing", "飞书 1.0 项目主库缺少「项目名称」字段"
                )
            fresh_field_id = fresh_field.get("field_id")
            fresh_field_name = fresh_field.get("field_name")
            fresh_field_type = fresh_field.get("type")
            if not identifier(fresh_field_id) or fresh_field_name != "项目名称":
                raise ProjectMasterSyncError("metadata_invalid")
            if fresh_field_type == 1:
                return {"field": fresh_field, "option_name": clean_val, "added": False}
            if fresh_field_type != 3:
                raise ProjectMasterSyncError(
                    "required_field_missing",
                    f"飞书 1.0 项目主库「项目名称」字段类型不支持（type={fresh_field_type}）",
                )
            fresh_prop = (
                fresh_field.get("property") if isinstance(fresh_field.get("property"), dict) else {}
            )
            fresh_existing = (
                fresh_prop.get("options") if isinstance(fresh_prop.get("options"), list) else []
            )
            fresh_matched = match_existing_option(fresh_existing, clean_val)
            if fresh_matched is not None:
                return {"field": fresh_field, "option_name": fresh_matched, "added": False}

            cleaned_options, added = _clean_select_options(fresh_existing, [clean_val])
            if added == 0:
                return {"field": fresh_field, "option_name": clean_val, "added": False}

            _assert_select_options_append_only(
                fresh_existing,
                cleaned_options,
                error_cls=ProjectMasterSyncError,
                field_label=f"{fresh_field_name}({fresh_field_id})",
            )
            updated_property = {**fresh_prop, "options": cleaned_options}
            with httpx.Client(
                timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False, transport=self.transport
            ) as client:
                headers = self._headers(client)
                try:
                    data = self._json(
                        client,
                        "PUT",
                        table_url + "/fields/" + quote(fresh_field_id, safe=""),
                        writing=True,
                        headers=headers,
                        json={
                            "field_name": fresh_field_name,
                            "type": 3,
                            "property": updated_property,
                        },
                    ).get("data")
                except ProjectMasterSyncError as exc:
                    raise ProjectMasterSyncError(
                        "option_sync_failed",
                        f"项目主库「项目名称」补齐选项 {clean_val} 失败：{exc.message}",
                        upstream_code=exc.upstream_code,
                    ) from None
        updated = data.get("field") if isinstance(data, dict) else None
        if not isinstance(updated, dict) or not isinstance(updated.get("property"), dict):
            updated = {**fresh_field, "property": updated_property}
        return {"field": updated, "option_name": clean_val, "added": True}

    @sensitive_variables()
    def create_record(self, fields_payload: dict, *, client_token: str) -> dict:
        if not getattr(settings, "FEISHU_PROJECT_MASTER_WRITE_ENABLED", False):
            raise ProjectMasterSyncError("write_disabled")
        if not isinstance(fields_payload, dict) or not fields_payload:
            raise ProjectMasterSyncError("payload_invalid")
        token_str = _validate_uuid4(client_token)
        table_url = _table_url()
        with httpx.Client(
            timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False, transport=self.transport
        ) as client:
            headers = self._headers(client)
            data = self._json(
                client,
                "POST",
                table_url + "/records",
                writing=True,
                headers=headers,
                params={"user_id_type": "user_id", "client_token": token_str},
                json={"fields": fields_payload},
            ).get("data")
        record = data.get("record") if isinstance(data, dict) else None
        record_id = record.get("record_id") if isinstance(record, dict) else None
        if not identifier(record_id):
            raise ProjectMasterSyncError("response_invalid", unknown=True)
        return {"record_id": record_id, "fields": record.get("fields") or fields_payload}

    @sensitive_variables()
    def update_record(self, record_id: str, fields_payload: dict) -> dict:
        if not getattr(settings, "FEISHU_PROJECT_MASTER_WRITE_ENABLED", False):
            raise ProjectMasterSyncError("write_disabled")
        if not identifier(record_id):
            raise ProjectMasterSyncError("record_id_invalid")
        if not isinstance(fields_payload, dict) or not fields_payload:
            raise ProjectMasterSyncError("payload_invalid")
        table_url = _table_url()
        with httpx.Client(
            timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False, transport=self.transport
        ) as client:
            headers = self._headers(client)
            try:
                data = self._json(
                    client,
                    "PUT",
                    table_url + "/records/" + quote(record_id, safe=""),
                    writing=True,
                    headers=headers,
                    params={"user_id_type": "user_id"},
                    json={"fields": fields_payload},
                ).get("data")
            except ProjectMasterSyncError as exc:
                if exc.upstream_code is not None and _is_record_not_found(
                    exc.upstream_code, exc.message
                ):
                    raise ProjectMasterSyncError(
                        "record_not_found",
                        f"飞书 1.0 项目主库记录 {record_id} 已不存在",
                        record_id=record_id,
                        upstream_code=exc.upstream_code,
                    ) from None
                raise
        record = data.get("record") if isinstance(data, dict) else None
        returned_id = record.get("record_id") if isinstance(record, dict) else record_id
        if not identifier(returned_id):
            raise ProjectMasterSyncError("response_invalid", unknown=True, record_id=record_id)
        return {"record_id": returned_id, "fields": (record or {}).get("fields") or fields_payload}
