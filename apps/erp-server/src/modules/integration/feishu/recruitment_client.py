"""Bounded recruitment Bitable protocol using the isolated HR application."""

import contextlib
import hashlib
import json
import logging
import re
import threading
from collections import Counter
from decimal import Decimal, InvalidOperation
from urllib.parse import quote
from uuid import UUID

import httpx
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import DatabaseError, connection
from django.views.decorators.debug import sensitive_variables

from .apps import business_app
from .oauth_client import TENANT_TOKEN_URL, FeishuError
from .recruitment_fields import FIELDS, LEGACY_TEXT_FIELD_IDS

logger = logging.getLogger(__name__)
_SECRET_MSG_PATTERN = re.compile(
    r"(?i)(bearer\s+\S+|(?:access_token|tenant_access_token|token|secret|password)\s*[=:]\s*\S+)"
)

PRODUCTION_BASE_ID = "UvQjbxGtSaTvf9sNUppcunlEnyg"
BASE_ID = PRODUCTION_BASE_ID
TABLE_ID = "tblA0i6k1AJQ6YpX"
VIEW_ID = "vewXrkjtFH"
BASE_ID = getattr(settings, "FEISHU_RECRUITMENT_BASE_ID", BASE_ID)
TABLE_ID = getattr(settings, "FEISHU_RECRUITMENT_TABLE_ID", TABLE_ID)
VIEW_ID = getattr(settings, "FEISHU_RECRUITMENT_VIEW_ID", VIEW_ID)
TABLE_URL = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{BASE_ID}/tables/{TABLE_ID}"
COMMENTS_URL = f"https://open.feishu.cn/open-apis/drive/v1/files/{BASE_ID}/comments"
NUMBER_FIELD_ID = "fldU4ZpYnR"
HTTP_TIMEOUT_SECONDS = 30
EMPTY_VALUES = (None, "", [])

# 1.0 招聘表 4 个「引用选项」列的源表/源字段映射（仅向源列补下拉选项，绝不插入假数据行）
REFERENCE_OPTION_SOURCES = {
    "fldS5TeF5t": {
        "source_table_id": "tblqW1ViWlbDVTCv",
        "source_table_prefix": "岗位信息表",
        "source_field_name": "部门",
        "display_table_name": "岗位信息表（责任人：肖顺）",
    },
    "fld5jGsFex": {
        "source_table_id": "tblqW1ViWlbDVTCv",
        "source_table_prefix": "岗位信息表",
        "source_field_name": "职位",
        "display_table_name": "岗位信息表（责任人：肖顺）",
    },
    "fld74fnPMf": {
        "source_table_id": "tblDvKJOstv91rYr",
        "source_table_prefix": "工作地点主库",
        "source_field_name": "工作地点",
        "display_table_name": "工作地点主库",
    },
    "fldklnKdsO": {
        "source_table_id": "tblbFkI1IlhzhrTt",
        "source_table_prefix": "招聘HR人员账号对照",
        "source_field_name": "招聘HR",
        "display_table_name": "招聘HR人员账号对照",
    },
}


class RecruitmentDeliveryError(Exception):
    def __init__(self, code, message="", *, unknown=False, record_id="", upstream_code=None):
        self.code = code
        self.message = message or {
            "write_disabled": "招聘飞书回写开关未开启",
            "configuration_invalid": "HR飞书应用凭据未配置",
            "tenant_invalid": "招聘回写租户校验失败",
            "person_mapping_missing": "招聘人员飞书映射缺失或失效",
            "field_mapping_invalid": "招聘目标字段缺失、改名或类型变化",
            "option_mapping_missing": "招聘目标字段缺少既有选项",
            "metadata_invalid": "招聘目标表字段配置读取异常",
            "metadata_limit": "招聘目标表字段配置超出读取上限",
            "snapshot_invalid": "招聘回写快照不完整或格式错误",
            "date_invalid": "招聘日期格式错误",
            "client_token_invalid": "招聘回写请求标识必须为UUIDv4",
            "record_id_invalid": "招聘飞书记录标识无效",
            "payload_invalid": "招聘回写内容为空或超出大小限制",
            "response_invalid": "飞书响应格式异常，请核对招聘回写结果",
            "response_too_large": "飞书响应超出大小限制",
            "upstream_unavailable": "飞书服务暂不可用，请核对招聘回写结果",
            "upstream_rejected": "飞书拒绝招聘回写",
            "readback_invalid": "招聘飞书记录回读异常",
            "readback_mismatch": "招聘飞书记录回读值与目标值不一致",
            "number_field_missing": "招聘飞书自动编号字段缺失",
            "number_unavailable": "招聘飞书自动编号尚未生成",
            "delivery_stopped": "招聘需求已结束，停止新增回写",
            "option_sync_failed": "招聘目标字段缺少选项且自动补齐失败",
            "comment_failed": "飞书记录驳回批注写入失败",
        }.get(code, "招聘飞书回写异常")
        self.unknown = unknown
        self.record_id = record_id
        self.upstream_code = upstream_code
        super().__init__(self.message)


def _sanitize_upstream_msg(raw_msg):
    """脱敏并截断飞书返回的 msg（最多 160 字符），避免日志/异常夹带控制字符或凭据片段。"""
    if not isinstance(raw_msg, str):
        return ""
    cleaned = re.sub(r"[\r\n\t\x00-\x1f\x7f]+", " ", raw_msg)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return ""
    cleaned = _SECRET_MSG_PATTERN.sub("[REDACTED]", cleaned)
    return cleaned[:160]


_SELECT_FIELD_THREAD_LOCKS_GUARD = threading.Lock()
_SELECT_FIELD_THREAD_LOCKS: dict[tuple[str, str, str], threading.Lock] = {}


def _select_field_advisory_key(base_id: str, table_id: str, field_id: str) -> int:
    digest = hashlib.sha256(
        f"feishu-select-field:{base_id}:{table_id}:{field_id}".encode()
    ).digest()[:8]
    return int.from_bytes(digest, "big", signed=True)


@contextlib.contextmanager
def _select_field_lock(base_id: str, table_id: str, field_id: str):
    """字段级并发互斥锁：PG 下使用事务外会话级 pg_advisory_lock，无 DB/非 PG 环境降级为线程锁。"""
    lock_tuple = (str(base_id), str(table_id), str(field_id))
    with _SELECT_FIELD_THREAD_LOCKS_GUARD:
        thread_lock = _SELECT_FIELD_THREAD_LOCKS.setdefault(lock_tuple, threading.Lock())

    with thread_lock:
        pg_key = _select_field_advisory_key(*lock_tuple)
        pg_locked = False
        try:
            if getattr(connection, "vendor", None) == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_lock(%s)", [pg_key])
                pg_locked = True
        except (DatabaseError, ImproperlyConfigured, RuntimeError):
            # 无数据库单测（pytest 未加 django_db）或非 PG/不可用连接时自动降级为进程内线程锁
            pg_locked = False
        try:
            yield
        finally:
            if pg_locked:
                with (
                    contextlib.suppress(DatabaseError, ImproperlyConfigured, RuntimeError),
                    connection.cursor() as cursor,
                ):
                    cursor.execute("SELECT pg_advisory_unlock(%s)", [pg_key])


def _clean_select_options(existing, missing_names):
    """原样保留所有既有单选/多选选项（绝不删改已有 option.id/name），仅以只增不删方式追加缺失项。"""
    cleaned_options = []
    existing_exact = set()
    for item in existing:
        if not isinstance(item, dict):
            continue
        cleaned_options.append(dict(item))
        raw_name = item.get("name")
        if isinstance(raw_name, str) and raw_name:
            existing_exact.add(raw_name)

    added = 0
    added_folded = set()
    for name in missing_names:
        if not isinstance(name, str):
            continue
        clean_name = name.strip()
        if not clean_name:
            continue
        if clean_name in existing_exact:
            continue
        folded = clean_name.casefold()
        if folded in added_folded:
            continue
        added_folded.add(folded)
        cleaned_options.append({"name": clean_name})
        added += 1
    return cleaned_options, added


def _assert_select_options_append_only(existing, updated_options, *, error_cls, field_label):
    """Fail-Closed 防缩水硬断言：发 PUT /fields 前确保旧 option (id, name) 全量保留且递增。"""
    if not isinstance(existing, list) or not isinstance(updated_options, list):
        raise error_cls(
            "option_sync_failed",
            f"字段「{field_label}」选项防缩水拦截：选项列表格式无效，已阻断写入",
        )
    if len(updated_options) <= len(existing):
        raise error_cls(
            "option_sync_failed",
            f"字段「{field_label}」选项防缩水拦截：更新后数量（{len(updated_options)}）"
            f"未大于既有数量（{len(existing)}），已阻断写入",
        )
    expected_pairs = Counter()
    for item in existing:
        if not isinstance(item, dict):
            continue
        opt_id = item.get("id")
        if isinstance(opt_id, str) and opt_id.strip():
            expected_pairs[(opt_id, item.get("name"))] += 1

    actual_pairs = Counter()
    for item in updated_options:
        if not isinstance(item, dict):
            continue
        opt_id = item.get("id")
        if isinstance(opt_id, str) and opt_id.strip():
            actual_pairs[(opt_id, item.get("name"))] += 1

    missing_pairs = expected_pairs - actual_pairs
    if missing_pairs:
        sample_ids = ", ".join(opt_id for (opt_id, _name) in list(missing_pairs)[:5])
        raise error_cls(
            "option_sync_failed",
            f"字段「{field_label}」选项防缩水拦截：检测到 {sum(missing_pairs.values())} 个既有选项"
            f"（id={sample_ids}）缺失或被改名，已阻断写入",
        )


def identifier(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value))


def field_type_matches(field_id, expected, actual):
    return type(actual) is int and (
        actual == expected
        or (actual in (1, 15) and (expected == 1 or field_id in LEGACY_TEXT_FIELD_IDS))
    )


def encode_recruitment_url(value):
    if isinstance(value, str) and value.lower().startswith(("http://", "https://")):
        return {"link": value, "text": value}
    return value


class FeishuRecruitmentClient:
    def __init__(self, transport=None):
        self.transport = transport

    @sensitive_variables()
    def _json(self, client, method, url, *, writing=False, **kwargs):
        try:
            with client.stream(method, url, **kwargs) as response:
                if response.status_code >= 500:
                    raise RecruitmentDeliveryError("upstream_unavailable", unknown=writing)
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > 2_097_152:
                        raise RecruitmentDeliveryError("response_too_large", unknown=writing)
                    chunks.append(chunk)
                body = json.loads(b"".join(chunks))
                if not isinstance(body, dict) or type(body.get("code")) is not int:
                    raise RecruitmentDeliveryError("response_invalid", unknown=writing)
                if body["code"] != 0:
                    detail = _sanitize_upstream_msg(body.get("msg"))
                    logger.warning(
                        "Feishu recruitment API rejected: method=%s path=%s code=%s msg=%s",
                        method,
                        url.split("?", 1)[0],
                        body["code"],
                        detail or "-",
                    )
                    error_msg = (
                        f"飞书拒绝招聘回写，错误码 {body['code']}（{detail}）"
                        if detail
                        else f"飞书拒绝招聘回写，错误码 {body['code']}"
                    )
                    raise RecruitmentDeliveryError(
                        "upstream_rejected", error_msg, upstream_code=body["code"]
                    )
                if response.status_code != 200:
                    raise RecruitmentDeliveryError("response_invalid", unknown=writing)
                return body
        except httpx.HTTPError:
            raise RecruitmentDeliveryError("upstream_unavailable", unknown=writing) from None
        except (ValueError, UnicodeError):
            raise RecruitmentDeliveryError("response_invalid", unknown=writing) from None

    @sensitive_variables()
    def _headers(self, client):
        tenant_key = getattr(settings, "FEISHU_RECRUITMENT_TENANT_KEY", "")
        if not tenant_key or tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS:
            raise RecruitmentDeliveryError("tenant_invalid")
        try:
            app = business_app("hr").require_credentials()
        except FeishuError:
            raise RecruitmentDeliveryError("configuration_invalid") from None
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
            raise RecruitmentDeliveryError("response_invalid")
        headers = {"Authorization": f"Bearer {token}"}
        data = self._json(
            client,
            "GET",
            "https://open.feishu.cn/open-apis/tenant/v2/tenant/query",
            headers=headers,
        ).get("data")
        tenant = data.get("tenant") if isinstance(data, dict) else None
        if not isinstance(tenant, dict) or tenant.get("tenant_key") != tenant_key:
            raise RecruitmentDeliveryError("tenant_invalid")
        return headers

    def _fetch_fields(self, client, headers):
        items, seen, token = [], set(), ""
        for _ in range(10):
            params = {"page_size": 100}
            if token:
                params["page_token"] = token
            data = self._json(
                client, "GET", TABLE_URL + "/fields", headers=headers, params=params
            ).get("data")
            if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                raise RecruitmentDeliveryError("metadata_invalid")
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
                raise RecruitmentDeliveryError("metadata_invalid")
            seen.add(token)
        raise RecruitmentDeliveryError("metadata_limit")

    def fields(self):
        with httpx.Client(
            timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False, transport=self.transport
        ) as client:
            headers = self._headers(client)
            return self._fetch_fields(client, headers)

    def _record(self, client, headers, record_id):
        data = self._json(
            client,
            "GET",
            TABLE_URL + "/records/" + quote(record_id, safe=""),
            headers=headers,
            params={"user_id_type": "user_id"},
        ).get("data")
        record = data.get("record") if isinstance(data, dict) else None
        if not isinstance(record, dict) or record.get("record_id") != record_id:
            raise RecruitmentDeliveryError("readback_invalid", unknown=True, record_id=record_id)
        return record

    def verify(self, fields, *, record_id, allow_form_update=False):
        if not identifier(record_id):
            raise RecruitmentDeliveryError("record_id_invalid")
        try:
            metadata = self.fields()
            number_name = _number_name(metadata)
            with httpx.Client(
                timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False, transport=self.transport
            ) as client:
                record = self._record(client, self._headers(client), record_id)
            return verify_record(
                fields,
                record,
                number_name=number_name,
                metadata=metadata,
                allow_empty=allow_form_update,
            )
        except RecruitmentDeliveryError as error:
            raise RecruitmentDeliveryError(
                error.code, error.message, unknown=True, record_id=record_id
            ) from None

    @sensitive_variables()
    def ensure_field_options(self, field_meta, missing_names):
        if not getattr(settings, "FEISHU_RECRUITMENT_WRITE_ENABLED", False):
            raise RecruitmentDeliveryError(
                "option_mapping_missing",
                f"字段 {field_meta.get('field_id', '')} 缺少既有选项 {'、'.join(missing_names)}",
            )
        field_id = field_meta.get("field_id")
        field_name = field_meta.get("field_name")
        field_type = field_meta.get("type")
        prop = field_meta.get("property") if isinstance(field_meta.get("property"), dict) else {}
        existing = prop.get("options") if isinstance(prop.get("options"), list) else []
        if not identifier(field_id) or not isinstance(field_name, str) or field_type not in (3, 4):
            raise RecruitmentDeliveryError("metadata_invalid")
        cleaned_options, added = _clean_select_options(existing, missing_names)
        if added == 0:
            return {**field_meta, "property": {**prop, "options": cleaned_options}}

        active_base_id = (getattr(settings, "FEISHU_RECRUITMENT_BASE_ID", "") or BASE_ID).strip()
        active_table_id = (getattr(settings, "FEISHU_RECRUITMENT_TABLE_ID", "") or TABLE_ID).strip()
        with (
            _select_field_lock(active_base_id, active_table_id, field_id),
            httpx.Client(
                timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False, transport=self.transport
            ) as client,
        ):
            headers = self._headers(client)
            fresh_fields = self._fetch_fields(client, headers)
            fresh_field = next(
                (
                    item
                    for item in fresh_fields
                    if isinstance(item, dict) and item.get("field_id") == field_id
                ),
                None,
            )
            if (
                not isinstance(fresh_field, dict)
                or not isinstance(fresh_field.get("field_name"), str)
                or fresh_field.get("type") not in (3, 4)
            ):
                raise RecruitmentDeliveryError("metadata_invalid")
            fresh_field_name = fresh_field["field_name"]
            fresh_field_type = fresh_field["type"]
            fresh_prop = (
                fresh_field.get("property") if isinstance(fresh_field.get("property"), dict) else {}
            )
            fresh_existing = (
                fresh_prop.get("options") if isinstance(fresh_prop.get("options"), list) else []
            )
            cleaned_options, added = _clean_select_options(fresh_existing, missing_names)
            if added == 0:
                return fresh_field
            _assert_select_options_append_only(
                fresh_existing,
                cleaned_options,
                error_cls=RecruitmentDeliveryError,
                field_label=f"{fresh_field_name}({field_id})",
            )
            updated_property = {**fresh_prop, "options": cleaned_options}
            try:
                data = self._json(
                    client,
                    "PUT",
                    TABLE_URL + "/fields/" + quote(field_id, safe=""),
                    headers=headers,
                    json={
                        "field_name": fresh_field_name,
                        "type": fresh_field_type,
                        "property": updated_property,
                    },
                ).get("data")
            except RecruitmentDeliveryError as exc:
                raise RecruitmentDeliveryError(
                    "option_sync_failed",
                    f"字段 {field_id} 补齐选项 {'、'.join(missing_names)} 失败：{exc.message}",
                    upstream_code=exc.upstream_code,
                ) from None
        updated = data.get("field") if isinstance(data, dict) else None
        if isinstance(updated, dict) and isinstance(updated.get("property"), dict):
            return updated
        return {**fresh_field, "property": updated_property}

    def _list_base_tables(self, client, headers, base_id):
        items, seen, token = [], set(), ""
        tables_url = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{base_id}/tables"
        for _ in range(10):
            params = {"page_size": 100}
            if token:
                params["page_token"] = token
            data = self._json(client, "GET", tables_url, headers=headers, params=params).get("data")
            if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                raise RecruitmentDeliveryError("metadata_invalid")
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
                raise RecruitmentDeliveryError("metadata_invalid")
            seen.add(token)
        raise RecruitmentDeliveryError("metadata_limit")

    def _list_table_fields(self, client, headers, base_id, table_id):
        items, seen, token = [], set(), ""
        fields_url = (
            f"https://open.feishu.cn/open-apis/bitable/v1/apps/{base_id}"
            f"/tables/{quote(table_id, safe='')}/fields"
        )
        for _ in range(10):
            params = {"page_size": 100}
            if token:
                params["page_token"] = token
            data = self._json(client, "GET", fields_url, headers=headers, params=params).get("data")
            if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                raise RecruitmentDeliveryError("metadata_invalid")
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
                raise RecruitmentDeliveryError("metadata_invalid")
            seen.add(token)
        raise RecruitmentDeliveryError("metadata_limit")

    @sensitive_variables()
    def ensure_reference_source_options(self, field_id, missing_names):
        """对开启「引用选项」的招聘列，仅向同 Base 下源表源字段补齐下拉选项，绝不插入数据行。"""
        if not getattr(settings, "FEISHU_RECRUITMENT_WRITE_ENABLED", False):
            raise RecruitmentDeliveryError(
                "option_mapping_missing",
                f"字段 {field_id} 缺少既有选项 {'、'.join(missing_names)}",
            )
        source_cfg = REFERENCE_OPTION_SOURCES.get(field_id)
        if not source_cfg:
            raise RecruitmentDeliveryError(
                "option_sync_failed",
                f"字段 {field_id} 未配置引用源表映射，无法自动补齐选项 {'、'.join(missing_names)}",
            )
        active_base_id = (getattr(settings, "FEISHU_RECRUITMENT_BASE_ID", "") or BASE_ID).strip()
        if not identifier(active_base_id):
            raise RecruitmentDeliveryError("configuration_invalid", "招聘多维表格 Base 配置无效")

        prefix = source_cfg["source_table_prefix"]
        target_field_name = source_cfg["source_field_name"]
        display_table_name = source_cfg["display_table_name"]

        with httpx.Client(
            timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False, transport=self.transport
        ) as client:
            headers = self._headers(client)
            if active_base_id == PRODUCTION_BASE_ID:
                source_table_id = source_cfg["source_table_id"]
                resolved_table_name = display_table_name
            else:
                try:
                    tables = self._list_base_tables(client, headers, active_base_id)
                except RecruitmentDeliveryError as exc:
                    raise RecruitmentDeliveryError(
                        "option_sync_failed",
                        f"读取引用源表「{display_table_name}」列表失败：{exc.message}",
                        upstream_code=exc.upstream_code,
                    ) from None
                matched_table = next(
                    (
                        item
                        for item in tables
                        if isinstance(item, dict)
                        and isinstance(item.get("name"), str)
                        and item["name"].strip().startswith(prefix)
                        and identifier(item.get("table_id"))
                    ),
                    None,
                )
                if not matched_table:
                    raise RecruitmentDeliveryError(
                        "option_sync_failed",
                        f"在当前多维表格中未找到引用源表「{prefix}」"
                        f"（源列「{target_field_name}」），"
                        f"无法补齐选项 {'、'.join(missing_names)}",
                    )
                source_table_id = matched_table["table_id"]
                resolved_table_name = matched_table["name"].strip()

            try:
                source_fields = self._list_table_fields(
                    client, headers, active_base_id, source_table_id
                )
            except RecruitmentDeliveryError as exc:
                raise RecruitmentDeliveryError(
                    "option_sync_failed",
                    f"读取引用源表「{resolved_table_name}」字段「{target_field_name}」失败："
                    f"{exc.message}",
                    upstream_code=exc.upstream_code,
                ) from None

            source_field = next(
                (
                    item
                    for item in source_fields
                    if isinstance(item, dict) and item.get("field_name") == target_field_name
                ),
                None,
            )
            source_field_id = source_field.get("field_id") if source_field else None
            source_field_type = source_field.get("type") if source_field else None
            if (
                not source_field
                or not identifier(source_field_id)
                or source_field_type
                not in (
                    3,
                    4,
                )
            ):
                raise RecruitmentDeliveryError(
                    "option_sync_failed",
                    f"引用源表「{resolved_table_name}」缺少单选/多选列「{target_field_name}」，"
                    f"无法补齐选项 {'、'.join(missing_names)}",
                )

            prop = (
                source_field.get("property")
                if isinstance(source_field.get("property"), dict)
                else {}
            )
            existing = prop.get("options") if isinstance(prop.get("options"), list) else []
            _, added = _clean_select_options(existing, missing_names)
            if added == 0:
                return {
                    "source_table_id": source_table_id,
                    "source_table_name": resolved_table_name,
                    "source_field_id": source_field_id,
                    "source_field_name": target_field_name,
                    "added": 0,
                }

            update_url = (
                f"https://open.feishu.cn/open-apis/bitable/v1/apps/{active_base_id}"
                f"/tables/{quote(source_table_id, safe='')}"
                f"/fields/{quote(source_field_id, safe='')}"
            )
            with _select_field_lock(active_base_id, source_table_id, source_field_id):
                try:
                    fresh_source_fields = self._list_table_fields(
                        client, headers, active_base_id, source_table_id
                    )
                except RecruitmentDeliveryError as exc:
                    raise RecruitmentDeliveryError(
                        "option_sync_failed",
                        f"读取引用源表「{resolved_table_name}」字段「{target_field_name}」失败："
                        f"{exc.message}",
                        upstream_code=exc.upstream_code,
                    ) from None
                fresh_source_field = next(
                    (
                        item
                        for item in fresh_source_fields
                        if isinstance(item, dict) and item.get("field_id") == source_field_id
                    ),
                    None,
                )
                if fresh_source_field is None:
                    fresh_source_field = next(
                        (
                            item
                            for item in fresh_source_fields
                            if isinstance(item, dict)
                            and item.get("field_name") == target_field_name
                        ),
                        None,
                    )
                fresh_field_type = (
                    fresh_source_field.get("type") if isinstance(fresh_source_field, dict) else None
                )
                fresh_field_name = (
                    fresh_source_field.get("field_name")
                    if isinstance(fresh_source_field, dict)
                    and isinstance(fresh_source_field.get("field_name"), str)
                    else target_field_name
                )
                if not isinstance(fresh_source_field, dict) or fresh_field_type not in (3, 4):
                    raise RecruitmentDeliveryError(
                        "option_sync_failed",
                        f"引用源表「{resolved_table_name}」缺少单选/多选列「{target_field_name}」，"
                        f"无法补齐选项 {'、'.join(missing_names)}",
                    )
                fresh_prop = (
                    fresh_source_field.get("property")
                    if isinstance(fresh_source_field.get("property"), dict)
                    else {}
                )
                fresh_existing = (
                    fresh_prop.get("options") if isinstance(fresh_prop.get("options"), list) else []
                )
                cleaned_options, added = _clean_select_options(fresh_existing, missing_names)
                if added == 0:
                    return {
                        "source_table_id": source_table_id,
                        "source_table_name": resolved_table_name,
                        "source_field_id": source_field_id,
                        "source_field_name": fresh_field_name,
                        "added": 0,
                    }
                _assert_select_options_append_only(
                    fresh_existing,
                    cleaned_options,
                    error_cls=RecruitmentDeliveryError,
                    field_label=f"{resolved_table_name}.{fresh_field_name}({source_field_id})",
                )
                updated_property = {**fresh_prop, "options": cleaned_options}
                try:
                    self._json(
                        client,
                        "PUT",
                        update_url,
                        headers=headers,
                        json={
                            "field_name": fresh_field_name,
                            "type": fresh_field_type,
                            "property": updated_property,
                        },
                    )
                except RecruitmentDeliveryError as exc:
                    raise RecruitmentDeliveryError(
                        "option_sync_failed",
                        f"向引用源表「{resolved_table_name}」字段「{fresh_field_name}」"
                        f"补齐选项 {'、'.join(missing_names)} 失败：{exc.message}",
                        upstream_code=exc.upstream_code,
                    ) from None

        return {
            "source_table_id": source_table_id,
            "source_table_name": resolved_table_name,
            "source_field_id": source_field_id,
            "source_field_name": target_field_name,
            "added": added,
        }

    def _list_comments(self, client, headers):
        items, seen, token = [], set(), ""
        for _ in range(10):
            params = {"file_type": "bitable", "page_size": 50}
            if token:
                params["page_token"] = token
            data = self._json(client, "GET", COMMENTS_URL, headers=headers, params=params).get(
                "data"
            )
            if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                raise RecruitmentDeliveryError("response_invalid", unknown=True)
            items.extend(data["items"])
            if not data.get("has_more"):
                return items
            token = data.get("page_token")
            if not isinstance(token, str) or not token or token in seen:
                raise RecruitmentDeliveryError("response_invalid", unknown=True)
            seen.add(token)
        return items

    @staticmethod
    def _comment_text(comment):
        replies = ((comment.get("reply_list") or {}).get("replies")) or []
        parts = []
        for reply in replies:
            for element in ((reply.get("content") or {}).get("elements")) or []:
                if element.get("type") == "text_run":
                    parts.append(((element.get("text_run") or {}).get("text")) or "")
        return "".join(parts)

    @sensitive_variables()
    def send_comment(
        self,
        *,
        record_id,
        comment_text,
        existing_comment_id="",
        check_existing=False,
        known_comment_ids=(),
        before_send=None,
        on_written=None,
    ):
        if not getattr(settings, "FEISHU_RECRUITMENT_WRITE_ENABLED", False):
            raise RecruitmentDeliveryError("write_disabled")
        if not identifier(record_id):
            raise RecruitmentDeliveryError("record_id_invalid")
        text = (comment_text or "").strip()
        if not text:
            raise RecruitmentDeliveryError("payload_invalid", "驳回批注内容不能为空")
        expected_anchor = f"{TABLE_ID}!{record_id}!{VIEW_ID}"
        known_ids = {str(cid) for cid in known_comment_ids if cid}
        with httpx.Client(
            timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False, transport=self.transport
        ) as client:
            headers = self._headers(client)
            if existing_comment_id or check_existing:
                comments = self._list_comments(client, headers)
                for item in comments:
                    if not isinstance(item, dict):
                        continue
                    cid = str(item.get("comment_id") or "")
                    if existing_comment_id and cid == existing_comment_id:
                        return {"record_id": record_id, "comment_id": cid}
                    anchor = item.get("anchor")
                    anchor_matches = (
                        not isinstance(anchor, str)
                        or not anchor
                        or anchor == expected_anchor
                        or record_id in anchor.split("!")
                    )
                    if (
                        not existing_comment_id
                        and check_existing
                        and cid not in known_ids
                        and anchor_matches
                        and self._comment_text(item) == text
                    ):
                        if cid and on_written is not None:
                            on_written(cid)
                        return {"record_id": record_id, "comment_id": cid}
            if before_send is not None and before_send() is False:
                raise RecruitmentDeliveryError("delivery_stopped", record_id=record_id)
            body = {
                "is_whole": False,
                "quote": text[:100],
                "anchor": f"{TABLE_ID}!{record_id}!{VIEW_ID}",
                "reply_list": {
                    "replies": [
                        {
                            "content": {
                                "elements": [{"type": "text_run", "text_run": {"text": text}}]
                            }
                        }
                    ]
                },
            }
            data = self._json(
                client,
                "POST",
                COMMENTS_URL,
                writing=True,
                headers=headers,
                params={"file_type": "bitable", "user_id_type": "user_id"},
                json=body,
            ).get("data")
            comment_id = ""
            if isinstance(data, dict):
                comment_id = str(
                    data.get("comment_id") or (data.get("comment") or {}).get("comment_id") or ""
                )
            if not comment_id:
                raise RecruitmentDeliveryError(
                    "comment_failed",
                    "飞书记录驳回批注未返回批注标识",
                    unknown=True,
                    record_id=record_id,
                )
            if on_written is not None:
                on_written(comment_id)
            return {"record_id": record_id, "comment_id": comment_id}

    @sensitive_variables()
    def send(
        self,
        fields,
        *,
        client_token,
        record_id="",
        allow_form_update=False,
        before_send=None,
        on_written=None,
    ):
        if not getattr(settings, "FEISHU_RECRUITMENT_WRITE_ENABLED", False):
            raise RecruitmentDeliveryError("write_disabled")
        try:
            token = UUID(client_token)
            if token.version != 4 or str(token) != client_token:
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            raise RecruitmentDeliveryError("client_token_invalid") from None
        if record_id and not identifier(record_id):
            raise RecruitmentDeliveryError("record_id_invalid")
        if not isinstance(fields, dict) or not fields or len(json.dumps(fields).encode()) > 262144:
            raise RecruitmentDeliveryError("payload_invalid")
        metadata = self.fields()
        fields = validated_fields(
            fields,
            metadata,
            update_only=bool(record_id) and not allow_form_update,
            allow_empty=allow_form_update,
        )
        number_name = _number_name(metadata)
        with httpx.Client(
            timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False, transport=self.transport
        ) as client:
            headers = self._headers(client)
            url = TABLE_URL + "/records"
            params = {"user_id_type": "user_id"}
            if record_id:
                url += "/" + quote(record_id, safe="")
            else:
                params["client_token"] = client_token
            # Business eligibility and call-start persistence run after all adapter reads.
            # Callback exceptions propagate before any external write is attempted.
            if before_send is not None and before_send() is False:
                raise RecruitmentDeliveryError("delivery_stopped", record_id=record_id)
            written = False
            try:
                data = self._json(
                    client,
                    "PUT" if record_id else "POST",
                    url,
                    writing=True,
                    headers=headers,
                    params=params,
                    json={"fields": fields},
                ).get("data")
                record = data.get("record") if isinstance(data, dict) else None
                returned_id = record.get("record_id") if isinstance(record, dict) else None
                if not identifier(returned_id) or (record_id and returned_id != record_id):
                    raise RecruitmentDeliveryError("response_invalid", unknown=True)
                record_id = returned_id
                written = True
                if on_written is not None:
                    try:
                        on_written(record_id)
                    except Exception:
                        raise RecruitmentDeliveryError(
                            "persistence_failed",
                            "已取得飞书记录，关联保存失败",
                            unknown=True,
                            record_id=record_id,
                        ) from None
                record = self._record(client, headers, record_id)
                return verify_record(
                    fields,
                    record,
                    number_name=number_name,
                    metadata=metadata,
                    allow_empty=allow_form_update,
                )
            except RecruitmentDeliveryError as error:
                raise RecruitmentDeliveryError(
                    error.code,
                    error.message,
                    unknown=error.unknown or written,
                    record_id=record_id,
                ) from None


def _value(value):
    if isinstance(value, list):
        if all(isinstance(item, dict) and "id" in item for item in value):
            return sorted(item["id"] for item in value)
        if all(isinstance(item, dict) and "text" in item for item in value):
            return "".join(item["text"] for item in value)
        return sorted(value) if all(isinstance(item, str) for item in value) else value
    return value


def _field_bindings(names, metadata, *, update_only=False):
    expected = {
        field_id: kind
        for key, field_id, kind in FIELDS
        if not update_only or key in ("hr", "synchronized")
    }
    if not update_only:
        expected[NUMBER_FIELD_ID] = 1
    bindings = {}
    id_counts = Counter()
    for field in metadata:
        if not isinstance(field, dict) or not identifier(field.get("field_id")):
            raise RecruitmentDeliveryError("metadata_invalid")
        field_id = field["field_id"]
        id_counts[field_id] += 1
        name = field.get("field_name")
        if not isinstance(name, str) or name not in names:
            continue
        if name in bindings:
            raise RecruitmentDeliveryError("metadata_invalid")
        expected_type = expected.get(field_id)
        if expected_type is None or not field_type_matches(
            field_id, expected_type, field.get("type")
        ):
            raise RecruitmentDeliveryError("field_mapping_invalid")
        bindings[name] = field
    if bindings.keys() != names or any(
        id_counts[field["field_id"]] != 1 for field in bindings.values()
    ):
        raise RecruitmentDeliveryError("field_mapping_invalid")
    return bindings


def validated_fields(fields, metadata, *, update_only=False, allow_empty=False):
    bindings = _field_bindings(fields.keys(), metadata, update_only=update_only)
    encoded = fields.copy()
    for name, value in fields.items():
        field = bindings[name]
        if allow_empty and value in EMPTY_VALUES:
            encoded[name] = [] if field["type"] in (4, 11) else ("" if field["type"] == 1 else None)
            continue
        if field["type"] in (3, 4):
            values = [value] if field["type"] == 3 else value
            prop = field.get("property")
            options = prop.get("options") if isinstance(prop, dict) else None
            if not isinstance(options, list) or not isinstance(values, list):
                raise RecruitmentDeliveryError("metadata_invalid")
            allowed = {option.get("name") for option in options if isinstance(option, dict)}
            if any(not isinstance(item, str) or item not in allowed for item in values):
                raise RecruitmentDeliveryError("option_mapping_missing")
        elif field["type"] == 15:
            value = encode_recruitment_url(value)
            if not isinstance(value, str) and not (
                isinstance(value, dict)
                and set(value) == {"link", "text"}
                and isinstance(value["link"], str)
                and isinstance(value["text"], str)
            ):
                raise RecruitmentDeliveryError("snapshot_invalid")
            encoded[name] = value
        elif (isinstance(value, dict) and "link" in value) or (
            field["field_id"] in LEGACY_TEXT_FIELD_IDS and not isinstance(value, str)
        ):
            raise RecruitmentDeliveryError("snapshot_invalid")
    return encoded


def _number_name(metadata):
    matches = [
        item
        for item in metadata
        if isinstance(item, dict) and item.get("field_id") == NUMBER_FIELD_ID
    ]
    if len(matches) != 1:
        raise RecruitmentDeliveryError("number_field_missing")
    name = matches[0].get("field_name")
    kind = matches[0].get("type")
    if (
        not isinstance(name, str)
        or not name
        or type(kind) is not int
        or kind not in (1, 15, 1005)
        or sum(1 for item in metadata if isinstance(item, dict) and item.get("field_name") == name)
        != 1
    ):
        raise RecruitmentDeliveryError("number_field_missing")
    return name


def verify_record(fields, record, *, number_name, metadata, allow_empty=False):
    actual = record.get("fields")
    record_id = record["record_id"]
    try:
        bindings = _field_bindings(fields.keys(), metadata)
    except RecruitmentDeliveryError:
        raise RecruitmentDeliveryError(
            "readback_mismatch", unknown=True, record_id=record_id
        ) from None
    if not isinstance(actual, dict) or any(
        not _values_equal(
            actual.get(key),
            value,
            url_field=bindings[key]["type"] == 15,
            allow_empty=allow_empty,
        )
        for key, value in fields.items()
    ):
        raise RecruitmentDeliveryError("readback_mismatch", unknown=True, record_id=record_id)
    number = _value(actual.get(number_name))
    if not isinstance(number, (str, int)) or isinstance(number, bool) or number == "":
        raise RecruitmentDeliveryError("number_unavailable", unknown=True, record_id=record_id)
    return {"record_id": record_id, "external_number": str(number)}


def _values_equal(actual, expected, *, url_field, allow_empty=False):
    if allow_empty and expected in EMPTY_VALUES:
        return actual in EMPTY_VALUES
    if url_field:
        # Older receipts stored the outgoing URL as a string; both forms attest the target.
        expected = encode_recruitment_url(expected)
        if isinstance(expected, dict):
            target = expected.get("link")
            if isinstance(actual, str):
                return actual == target
            if isinstance(actual, list) and len(actual) == 1:
                actual = actual[0]
            return (
                isinstance(actual, dict)
                and actual.get("type") in (None, "url")
                and isinstance(target, str)
                and actual.get("link") == target
            )
    elif isinstance(expected, dict) and "link" in expected:
        return False
    if isinstance(expected, str) and isinstance(actual, list):
        # A plain-text request cannot attest a different link hidden under the same label.
        for part in actual:
            if (
                isinstance(part, dict)
                and ("link" in part or part.get("type") == "url")
                and (not isinstance(part.get("link"), str) or part["link"] != part.get("text"))
            ):
                return False
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        try:
            actual_number = Decimal(str(actual))
            expected_number = Decimal(str(expected))
        except (InvalidOperation, ValueError):
            pass
        else:
            if actual_number.is_finite() and expected_number.is_finite():
                return actual_number == expected_number
    return _value(actual) == _value(expected)
