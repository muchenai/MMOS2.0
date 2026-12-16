"""Integration-layer orchestration for syncing MMOS 2.0 projects to Feishu 1.0 Project Master.

Strictly module-boundary clean: does not import from modules.annotation.
All Feishu HTTP I/O runs outside database transactions.
"""

from __future__ import annotations

import hashlib
import json
import logging
from uuid import uuid4

from django.conf import settings

from ..feishu.apps import business_app
from ..feishu.oauth_client import FeishuError
from ..feishu.project_master_client import (
    FeishuProjectMasterClient,
    ProjectMasterSyncError,
    clean_project_name,
    extract_cell_text,
    match_existing_option,
    normalize_project_code,
    normalize_project_name,
)
from ..feishu.recruitment_client import identifier
from ..models import FeishuPersonMapping

logger = logging.getLogger(__name__)

# Reverse mapping aligned with annotation.use_cases.feishu_historical_import.STATUS_MAP.
PROJECT_STATUS_TO_FEISHU: dict[str, str] = {
    "TRIAL": "试标中",
    "QUOTING": "报价中",
    "WAITING_QUOTE": "报价中",
    "ESTABLISHED": "已立项",
    "WAITING_START": "已立项",
    "OPERATING": "已立项",
    "PAUSED": "已暂停",
    "STAGE_DELIVERED": "阶段验收",
    "DELIVERY_COMPLETED": "已交付",
    "FINAL_DELIVERED": "已交付",
    "CLOSED": "已验收",
    "ENDED": "试标结束",
    "CANCELLED": "放弃入项",
    "VOIDED": "废单",
}


def resolve_project_master_pm_user_id(pm_person_id: int | None) -> str | None:
    """安全解析 PM 对应的飞书 user_id；缺失或失效时仅打 warning 并降级跳过，绝不阻塞建档。"""
    if not pm_person_id:
        return None
    tenant = getattr(settings, "FEISHU_RECRUITMENT_TENANT_KEY", "")
    if not tenant or tenant not in settings.FEISHU_ALLOWED_TENANT_KEYS:
        logger.warning(
            "Skip PM field in Feishu project master sync: tenant invalid for pm_person_id=%s",
            pm_person_id,
        )
        return None
    try:
        app = business_app("hr").require_credentials()
    except FeishuError:
        logger.warning(
            "Skip PM field in Feishu project master sync: HR app credentials missing for pm=%s",
            pm_person_id,
        )
        return None
    mapping = (
        FeishuPersonMapping.objects.select_related("person")
        .filter(app_id=app.app_id, tenant__tenant_key=tenant, person_id=pm_person_id)
        .first()
    )
    if (
        not mapping
        or not identifier(mapping.user_id)
        or mapping.user_id.startswith(("ou_", "on_", "oc_"))
        or not mapping.employee_no_snapshot
        or mapping.employee_no_snapshot != mapping.person.employee_no
        or mapping.person.person_type != "INTERNAL"
        or not mapping.person.company_id
    ):
        logger.warning(
            "Skip PM field in Feishu project master sync: missing/invalid mapping pm_person_id=%s",
            pm_person_id,
        )
        return None
    return mapping.user_id


def _field_map(metadata: list[dict]) -> dict[str, dict]:
    by_name: dict[str, dict] = {}
    for item in metadata:
        if isinstance(item, dict) and isinstance(item.get("field_name"), str):
            by_name[item["field_name"]] = item
    return by_name


def _resolve_optional_text_or_select(field: dict | None, raw_val: str) -> str | None:
    """文本列直接写；单选列仅在命中既有选项时写；其他类型安全跳过。"""
    clean_val = (raw_val or "").strip()
    if not clean_val or not isinstance(field, dict):
        return None
    ftype = field.get("type")
    if ftype == 1:
        return clean_val
    if ftype == 3:
        prop = field.get("property") if isinstance(field.get("property"), dict) else {}
        options = prop.get("options") if isinstance(prop.get("options"), list) else []
        matched = match_existing_option(options, clean_val)
        if matched is None:
            logger.warning(
                "Skip optional single-select field %s in project master sync: option missing",
                field.get("field_name", ""),
            )
        return matched
    return None


def _search_field_names(by_name: dict[str, dict]) -> list[str]:
    """仅向 /records/search 传入实际存在于 metadata 中的查重列名，避免缺列被拒单。"""
    names = [name for name in ("项目名称", "项目编号") if name in by_name]
    return names or ["项目名称"]


def build_project_master_fields(
    project_data: dict,
    metadata: list[dict],
    *,
    resolved_project_name: str,
    pm_user_id: str | None = None,
) -> dict:
    """仅构造精简管辖字段，绝不覆盖或清空 1.0 项目主库其他人工列。"""
    by_name = _field_map(metadata)
    name_field = by_name.get("项目名称")
    if not name_field or name_field.get("type") not in (1, 3):
        raise ProjectMasterSyncError("required_field_missing")

    if not resolved_project_name:
        raise ProjectMasterSyncError("payload_invalid", "项目名称不能为空")

    payload: dict[str, object] = {
        "项目名称": resolved_project_name,
    }

    # 仅「项目编号」为可写文本列（type==1）时才写入；公式列（20）/自动编号（1005）跳过写入
    code_field = by_name.get("项目编号")
    project_code = (project_data.get("project_code") or "").strip()
    if code_field and code_field.get("type") == 1 and project_code:
        payload["项目编号"] = project_code

    pm_field = by_name.get("PM")
    if pm_field and pm_field.get("type") == 11 and pm_user_id:
        payload["PM"] = [{"id": pm_user_id}]

    status_label = PROJECT_STATUS_TO_FEISHU.get((project_data.get("status") or "").strip(), "")
    status_val = _resolve_optional_text_or_select(by_name.get("项目状态"), status_label)
    if status_val is not None:
        payload["项目状态"] = status_val

    customer_val = _resolve_optional_text_or_select(
        by_name.get("客户"), project_data.get("customer_name") or ""
    )
    if customer_val is not None:
        payload["客户"] = customer_val

    parent_name = (project_data.get("parent_name") or "").strip()
    if parent_name:
        parent_val = _resolve_optional_text_or_select(by_name.get("主项目名称"), parent_name)
        if parent_val is not None:
            payload["主项目名称"] = parent_val

    return payload


def payload_digest(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def index_remote_records(records: list[dict]) -> dict[str, dict[str, dict]]:
    """构造远端项目主库双向索引（项目编号优先、归一化项目名称次之）。"""
    by_code: dict[str, dict] = {}
    by_name: dict[str, dict] = {}
    for rec in records:
        if not isinstance(rec, dict):
            continue
        rid = rec.get("record_id")
        if not identifier(rid):
            continue
        fields = rec.get("fields") if isinstance(rec.get("fields"), dict) else {}
        entry = {"record_id": rid, "fields": fields}
        code_key = normalize_project_code(extract_cell_text(fields.get("项目编号")))
        if code_key and code_key not in by_code:
            by_code[code_key] = entry
        name_key = normalize_project_name(extract_cell_text(fields.get("项目名称")))
        if name_key and name_key not in by_name:
            by_name[name_key] = entry
    return {"by_code": by_code, "by_name": by_name}


def lookup_remote_match(
    remote_index: dict[str, dict[str, dict]], *, project_code: str, project_name: str
) -> dict | None:
    code_key = normalize_project_code(project_code)
    if code_key and code_key in remote_index["by_code"]:
        matched = remote_index["by_code"][code_key]
        return {**matched, "matched_by": "project_code"}
    name_key = normalize_project_name(project_name)
    if name_key and name_key in remote_index["by_name"]:
        matched = remote_index["by_name"][name_key]
        return {**matched, "matched_by": "project_name"}
    return None


def fetch_project_master_metadata(*, transport=None) -> list[dict]:
    return FeishuProjectMasterClient(transport=transport).fields()


def fetch_project_master_remote_index(*, transport=None) -> dict[str, dict[str, dict]]:
    client = FeishuProjectMasterClient(transport=transport)
    metadata = client.fields()
    search_fields = _search_field_names(_field_map(metadata))
    records = client.list_records(field_names=search_fields)
    return index_remote_records(records)


def ensure_project_master_name_option(name: str, *, transport=None) -> dict:
    """仅在 1.0 项目主库「项目名称」单选列补齐选项，绝不插入假项目行。"""
    return FeishuProjectMasterClient(transport=transport).ensure_name_option(name)


def sync_project_master_record(
    project_data: dict,
    *,
    external_record_id: str = "",
    client_token: str = "",
    last_payload_hash: str = "",
    force: bool = False,
    transport=None,
) -> dict:
    """执行单条项目向 1.0 项目主库的单向同步（含远端去重、选项补齐、哈希短路与误删自愈）。"""
    if not getattr(settings, "FEISHU_PROJECT_MASTER_WRITE_ENABLED", False):
        return {
            "action": "skipped_disabled",
            "record_id": external_record_id,
            "payload_hash": last_payload_hash,
            "client_token": client_token,
            "matched_by": "",
        }

    client = FeishuProjectMasterClient(transport=transport)
    metadata = client.fields()
    by_name = _field_map(metadata)
    name_field = by_name.get("项目名称")
    if not name_field or name_field.get("type") not in (1, 3):
        raise ProjectMasterSyncError("required_field_missing")

    raw_name = clean_project_name(project_data.get("project_name"))
    raw_code = (project_data.get("project_code") or "").strip()
    if not raw_name:
        raise ProjectMasterSyncError("payload_invalid", "项目名称不能为空")

    search_fields = _search_field_names(by_name)

    # 1. 若项目名称为单选列，先确保该选项已存在（复用既有或只增不删），再构造载荷
    opt_res = client.ensure_name_option(raw_name, field_meta=name_field)
    resolved_name = opt_res["option_name"]

    pm_user_id = resolve_project_master_pm_user_id(project_data.get("pm_person_id"))
    fields_payload = build_project_master_fields(
        project_data,
        metadata,
        resolved_project_name=resolved_name,
        pm_user_id=pm_user_id,
    )
    digest = payload_digest(fields_payload)

    # 2. 若已绑定远端 record_id 且精简载荷哈希未变化且非 force，幂等短路跳过多余写请求
    target_record_id = (external_record_id or "").strip()
    if target_record_id and not force and last_payload_hash and last_payload_hash == digest:
        return {
            "action": "unchanged",
            "record_id": target_record_id,
            "payload_hash": digest,
            "client_token": client_token,
            "matched_by": "local_mapping",
        }

    # 3. 本地无绑定 record_id 时，先做远端双向查重（项目编号优先、归一化名称次之）
    matched_by = "local_mapping" if target_record_id else ""
    if not target_record_id:
        remote_index = index_remote_records(client.list_records(field_names=search_fields))
        found = lookup_remote_match(remote_index, project_code=raw_code, project_name=resolved_name)
        if found is not None:
            target_record_id = found["record_id"]
            matched_by = found["matched_by"]

    # 4. 更新或新建（若已绑定记录在远端被误删，则重新远端查重后轮换 client_token 自愈重建）
    active_token = client_token or str(uuid4())
    if target_record_id:
        try:
            updated = client.update_record(target_record_id, fields_payload)
            return {
                "action": "updated",
                "record_id": updated["record_id"],
                "payload_hash": digest,
                "client_token": active_token,
                "matched_by": matched_by,
            }
        except ProjectMasterSyncError as exc:
            if exc.code != "record_not_found":
                raise
            logger.warning(
                "Feishu project master record missing remotely; re-checking before recreate: "
                "old_record_id=%s project_code=%s",
                target_record_id,
                raw_code,
            )
            remote_index = index_remote_records(client.list_records(field_names=search_fields))
            refound = lookup_remote_match(
                remote_index, project_code=raw_code, project_name=resolved_name
            )
            if refound is not None:
                updated = client.update_record(refound["record_id"], fields_payload)
                return {
                    "action": "rebound_updated",
                    "record_id": updated["record_id"],
                    "payload_hash": digest,
                    "client_token": active_token,
                    "matched_by": refound["matched_by"],
                }
            # 确认远端确实已无重复行，轮换新 client_token 自愈新建
            active_token = str(uuid4())
            created = client.create_record(fields_payload, client_token=active_token)
            return {
                "action": "recreated",
                "record_id": created["record_id"],
                "payload_hash": digest,
                "client_token": active_token,
                "matched_by": "recreated_after_delete",
            }

    created = client.create_record(fields_payload, client_token=active_token)
    return {
        "action": "created",
        "record_id": created["record_id"],
        "payload_hash": digest,
        "client_token": active_token,
        "matched_by": "created",
    }
