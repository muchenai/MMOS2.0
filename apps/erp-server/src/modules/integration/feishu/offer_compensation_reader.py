"""MMOS 2.18.0 闭环 B：飞书 Offer 审批底表（tblY0I2ZMgD6XbQ8）读取与薪酬严格清洗。

严格对齐 2.18.0 v1.1 §4.1 & §4.4：
- 仅接受 审批情况 == "通过" 的记录，非"通过"一律忽略；
- 同 recruitment_number 存在多条"通过"记录时取最新创建日期并打 warning 日志（禁止打印薪资明文）；
- "/" 或空值按 Decimal("0") 处理；严格正则 ^\\d+(\\.\\d{1,2})?$ 校验；
- 不合法值记录 salary_parse_error 供发单预检标红阻断；
- 转正基本工资 = 转正 P+A+M，试用期基本工资 = 试用期 P+A+M（独立计算，绩效 V 绝不计入）。
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace
from typing import Any

from django.views.decorators.debug import sensitive_variables

from .apps import business_app
from .contract_client import BitableViewReader, ContractClientError

logger = logging.getLogger("modules.integration.offer_compensation")

DEFAULT_OFFER_COMPENSATION_TABLE_ID = "tblY0I2ZMgD6XbQ8"

OFFER_COMPENSATION_FIELD_IDS: dict[str, str] = {
    "recruitment_number": "fldYaeRL7f",  # 招聘入职编号
    "approval_status": "fldxMNw5jG",  # 审批情况
    "department_label": "fldC5qD6jj",  # 部门
    "employment_nature": "fldIcmePZ0",  # 岗位性质
    "position_category": "fld40IEye6",  # 岗位信息
    "position_title": "fldHNiyAhs",  # 职位
    "grade_level": "fldGkdV2t3",  # 职级定级
    "regular_p": "fldD7CWiNE",  # 转正 P
    "regular_a": "fldCoobVwY",  # 转正 A
    "regular_m": "fldsNcDxfX",  # 转正 M
    "performance_v_raw": "fldZIvxe7D",  # 绩效/奖金 V（绝不计入基本工资）
    "probation_p": "fldaudtl1t",  # 试用期 P
    "probation_a": "fldEhm1EYW",  # 试用期 A
    "probation_m": "fld44KTLWd",  # 试用期 M
    "probation_salary_raw": "fldzruvpwz",  # 辅助试用期薪资文本
    "regular_salary_raw": "fldxkyK3ma",  # 辅助转正薪资文本
}

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$", re.ASCII)
_STRICT_AMOUNT_RE = re.compile(r"^\d+(\.\d{1,2})?$")

_REQUIRED_FIELD_KEYS = (
    "recruitment_number",
    "approval_status",
)

_AMOUNT_LABELS = {
    "regular_p": "转正P基础底薪",
    "regular_a": "转正A能力补贴",
    "regular_m": "转正M管理责任补贴",
    "probation_p": "试用期P基础底薪",
    "probation_a": "试用期A能力补贴",
    "probation_m": "试用期M管理责任补贴",
}


class OfferCompensationSourceError(ValueError):
    """Raised when the Offer compensation Bitable source configuration or transport fails."""


def extract_bitable_text(value: Any) -> str:
    """Safely flatten Feishu Bitable cell values (text/number/select/rich-text/lookup)."""

    if value is None:
        return ""
    if isinstance(value, bool):
        return ""
    if isinstance(value, (int, float, Decimal)):
        if isinstance(value, Decimal):
            text = format(value, "f")
            if "." in text:
                text = text.rstrip("0").rstrip(".")
            return text
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        if "value" in value:
            return extract_bitable_text(value["value"])
        if isinstance(value.get("text"), str):
            return value["text"].strip()
        if isinstance(value.get("name"), str):
            return value["name"].strip()
        return ""
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            part = extract_bitable_text(item)
            if part:
                parts.append(part)
        return "".join(parts).strip()
    return ""


def _parse_created_time(raw: Any) -> datetime | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=UTC)
    if isinstance(raw, (int, float, Decimal)):
        try:
            ts = float(raw)
        except (TypeError, ValueError):
            return None
        if ts > 10_000_000_000:
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        if text.isdigit():
            return _parse_created_time(int(text))
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError:
            return None
    return None


@sensitive_variables()
def parse_offer_amount(raw: Any, *, field_label: str) -> tuple[Decimal | None, str]:
    """Strict cleaning for Offer P/A/M cells.

    - Empty or "/" -> Decimal("0.00")
    - Strict regex ^\\d+(\\.\\d{1,2})?$ -> quantized Decimal
    - Anything else (e.g. "待定", negative, non-numeric) -> (None, safe error message)
    """

    text = extract_bitable_text(raw)
    if not text or text == "/":
        return Decimal("0.00"), ""
    if not _STRICT_AMOUNT_RE.fullmatch(text):
        return None, f"{field_label}格式非法，仅允许非负数字（最多两位小数）或 /"
    try:
        dec = Decimal(text).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None, f"{field_label}格式非法"
    if not dec.is_finite() or dec < 0:
        return None, f"{field_label}不能为负数"
    return dec, ""


def infer_pay_unit(
    *,
    probation_salary_raw: str,
    regular_salary_raw: str,
    employment_nature: str,
) -> str:
    combined = f"{regular_salary_raw} {probation_salary_raw}".strip()
    if any(token in combined for token in ("元/时", "/时", "/小时", "元/小时", "时薪")):
        return "HOURLY"
    if any(token in combined for token in ("元/天", "/天", "元/日", "/日", "日薪")):
        return "DAILY"
    if any(token in combined for token in ("元/月", "/月", "月薪")):
        return "MONTHLY"
    if "实习" in employment_nature and any(token in combined for token in ("天", "日")):
        return "DAILY"
    if "兼职" in employment_nature and "时" in combined:
        return "HOURLY"
    if "全职" in employment_nature:
        return "MONTHLY"
    return ""


@sensitive_variables()
def clean_offer_compensation_row(
    *,
    record_id: str,
    values: dict[str, Any],
    field_names: dict[str, str],
    created_time: Any = None,
) -> dict[str, Any] | None:
    """Clean one raw Bitable record into an OfferCompensationSnapshot payload.

    Returns None when approval_status != "通过" or recruitment_number is empty.
    """

    def _cell(key: str) -> Any:
        name = field_names.get(key)
        if not name:
            return None
        return values.get(name)

    approval_status = extract_bitable_text(_cell("approval_status"))
    if approval_status != "通过":
        return None

    recruitment_number = extract_bitable_text(_cell("recruitment_number"))
    if not recruitment_number:
        return None

    errors: list[str] = []
    parsed_amounts: dict[str, Decimal | None] = {}
    for key, label in _AMOUNT_LABELS.items():
        amount, err = parse_offer_amount(_cell(key), field_label=label)
        parsed_amounts[key] = amount
        if err:
            errors.append(err)

    if all(parsed_amounts[k] is not None for k in ("regular_p", "regular_a", "regular_m")):
        regular_base = (
            parsed_amounts["regular_p"] + parsed_amounts["regular_a"] + parsed_amounts["regular_m"]
        ).quantize(Decimal("0.01"))
    else:
        regular_base = None

    if all(parsed_amounts[k] is not None for k in ("probation_p", "probation_a", "probation_m")):
        probation_base = (
            parsed_amounts["probation_p"]
            + parsed_amounts["probation_a"]
            + parsed_amounts["probation_m"]
        ).quantize(Decimal("0.01"))
    else:
        probation_base = None

    department_label = extract_bitable_text(_cell("department_label"))[:128]
    employment_nature = extract_bitable_text(_cell("employment_nature"))[:64]
    position_category = extract_bitable_text(_cell("position_category"))[:128]
    position_title = extract_bitable_text(_cell("position_title"))[:128]
    grade_level = extract_bitable_text(_cell("grade_level"))[:64]
    performance_v_raw = extract_bitable_text(_cell("performance_v_raw"))[:255]
    probation_salary_raw = extract_bitable_text(_cell("probation_salary_raw"))[:255]
    regular_salary_raw = extract_bitable_text(_cell("regular_salary_raw"))[:255]

    inferred_unit = infer_pay_unit(
        probation_salary_raw=probation_salary_raw,
        regular_salary_raw=regular_salary_raw,
        employment_nature=employment_nature,
    )
    source_created_at = _parse_created_time(created_time)

    # raw_payload stores non-sensitive metadata & field map keys for audit/traceability
    raw_meta = {
        "record_id": record_id,
        "approval_status": approval_status,
        "department_label": department_label,
        "employment_nature": employment_nature,
        "position_category": position_category,
        "position_title": position_title,
        "grade_level": grade_level,
        "inferred_pay_unit": inferred_unit,
    }

    return {
        "recruitment_number": recruitment_number[:64],
        "feishu_record_id": record_id[:128],
        "approval_status": "通过",
        "source_created_at": source_created_at,
        "department_label": department_label,
        "employment_nature": employment_nature,
        "position_category": position_category,
        "position_title": position_title,
        "grade_level": grade_level,
        "regular_p": parsed_amounts["regular_p"],
        "regular_a": parsed_amounts["regular_a"],
        "regular_m": parsed_amounts["regular_m"],
        "regular_base_salary": regular_base,
        "performance_v_raw": performance_v_raw,
        "probation_p": parsed_amounts["probation_p"],
        "probation_a": parsed_amounts["probation_a"],
        "probation_m": parsed_amounts["probation_m"],
        "probation_base_salary": probation_base,
        "inferred_pay_unit": inferred_unit,
        "probation_salary_raw": probation_salary_raw,
        "regular_salary_raw": regular_salary_raw,
        "salary_parse_error": "；".join(errors)[:255],
        "raw_payload": raw_meta,
    }


@sensitive_variables()
def read_offer_compensation_snapshots(
    config: dict[str, Any],
    *,
    transport=None,
) -> list[dict[str, Any]]:
    """Read approved Offer compensation rows from Feishu Bitable (tblY0I2ZMgD6XbQ8)."""

    if not isinstance(config, dict):
        raise OfferCompensationSourceError("offer_compensation_config_invalid")

    tenant_key = str(config.get("tenant_key") or "").strip()
    base_id = str(config.get("base_id") or "").strip()
    table_id = str(config.get("table_id") or DEFAULT_OFFER_COMPENSATION_TABLE_ID).strip()
    view_id = str(config.get("view_id") or "").strip()
    if not all(_IDENTIFIER_RE.fullmatch(x) for x in (tenant_key, base_id, table_id)):
        raise OfferCompensationSourceError("offer_compensation_config_invalid")
    if view_id and not _IDENTIFIER_RE.fullmatch(view_id):
        raise OfferCompensationSourceError("offer_compensation_config_invalid")

    field_id_overrides = (
        config.get("field_ids") if isinstance(config.get("field_ids"), dict) else {}
    )
    effective_field_ids = {**OFFER_COMPENSATION_FIELD_IDS}
    for key, fid in field_id_overrides.items():
        if key in effective_field_ids and isinstance(fid, str) and _IDENTIFIER_RE.fullmatch(fid):
            effective_field_ids[key] = fid

    source = SimpleNamespace(
        tenant_key=tenant_key,
        base_id=base_id,
        table_id=table_id,
        view_id=view_id or None,
        app_id=business_app("hr").app_id,
    )

    try:
        reader = BitableViewReader(
            source,
            app_profile="hr",
            transport=transport,
            table_only=not bool(view_id),
        )
        fields_by_id = {
            f.get("field_id"): f
            for f in reader.fields()
            if isinstance(f, dict) and isinstance(f.get("field_id"), str)
        }
        field_names: dict[str, str] = {}
        for key, fid in effective_field_ids.items():
            meta = fields_by_id.get(fid)
            if isinstance(meta, dict) and isinstance(meta.get("field_name"), str):
                fname = meta["field_name"].strip()
                if fname:
                    field_names[key] = fname

        missing_required = [k for k in _REQUIRED_FIELD_KEYS if k not in field_names]
        if missing_required:
            raise OfferCompensationSourceError("offer_compensation_fields_not_verified")

        query_names = list(dict.fromkeys(field_names.values()))
        # Deduplicate approved rows by recruitment_number, keeping latest created date.
        deduped: dict[str, tuple[datetime, int, dict[str, Any]]] = {}
        duplicate_counts: dict[str, int] = {}
        seq = 0
        for page in reader.record_pages(query_names, automatic_fields=True):
            for item in page:
                if not isinstance(item, dict):
                    continue
                record_id = str(item.get("record_id") or "").strip()
                values = item.get("fields")
                if not record_id or not isinstance(values, dict):
                    continue
                seq += 1
                cleaned = clean_offer_compensation_row(
                    record_id=record_id,
                    values=values,
                    field_names=field_names,
                    created_time=item.get("created_time") or item.get("last_modified_time"),
                )
                if cleaned is None:
                    continue
                rn = cleaned["recruitment_number"]
                sort_ts = cleaned["source_created_at"] or datetime(1970, 1, 1, tzinfo=UTC)
                if rn in deduped:
                    duplicate_counts[rn] = duplicate_counts.get(rn, 1) + 1
                    prev_ts, prev_seq, _ = deduped[rn]
                    if (sort_ts, seq) >= (prev_ts, prev_seq):
                        deduped[rn] = (sort_ts, seq, cleaned)
                else:
                    deduped[rn] = (sort_ts, seq, cleaned)

        for rn, count in duplicate_counts.items():
            # Strictly log identifier + count only; NEVER log salary numbers or PII.
            logger.warning(
                "offer_compensation_duplicate recruitment_number=%s approved_count=%s kept=latest",
                rn,
                count,
            )

        return [entry[2] for entry in deduped.values()]
    except ContractClientError as exc:
        raise OfferCompensationSourceError(str(exc).replace("contract_", "offer_")) from None
