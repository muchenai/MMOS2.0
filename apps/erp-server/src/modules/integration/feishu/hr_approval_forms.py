"""只读提取各类型飞书人事审批的差异化表单展示字段。

严格遵循最小可见原则：
- 不提取银行卡号/手机号/详细住址/薪资金额等高敏信息；
- 提取各类型审批的核心业务展示字段（含离职原因与转正自评叙述文本），供列表与详情差异化呈现；
- 解析失败或字段为空时安全跳过，不影响审批记录本体读取。
"""

import csv
import json
import re
from contextlib import suppress
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

BEIJING = ZoneInfo("Asia/Shanghai")
MAX_TEXT = 1000
MAX_NARRATIVE_TEXT = 4000


def _clean_narrative(value):
    return _clean_text(value, limit=MAX_NARRATIVE_TEXT)


def _clean_text(value, limit=MAX_TEXT):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        return text[:limit] if text else None
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        for key in ("text", "name", "label", "value"):
            found = _clean_text(value.get(key), limit)
            if found:
                return found
        return None
    if isinstance(value, list):
        parts = []
        for item in value:
            part = _clean_text(item, limit=200)
            if part and part not in parts:
                parts.append(part)
        joined = "、".join(parts)
        return joined[:limit] if joined else None
    return None


def _clean_date(value):
    text = _clean_text(value, limit=64)
    if not text:
        return None
    slash_day = re.fullmatch(r"(\d{4})/(\d{1,2})/(\d{1,2})", text)
    if slash_day:
        return f"{slash_day.group(1)}-{int(slash_day.group(2)):02d}-{int(slash_day.group(3)):02d}"
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.utcoffset() is not None:
            return parsed.astimezone(BEIJING).isoformat()
        return parsed.isoformat()
    except (ValueError, OverflowError):
        return text


def _attachment_count(value):
    if isinstance(value, list):
        items = [item for item in value if item is not None and item != ""]
        return str(len(items)) if items else None
    return None


def _sanitize_attachment_name(raw, index: int) -> str:
    fallback = f"证明材料 {index + 1}"
    if not isinstance(raw, str):
        return fallback
    text = raw.strip()
    if not text:
        return fallback
    if text.startswith(("http://", "https://")):
        path = unquote(urlsplit(text).path)
        text = PurePosixPath(path).name
    else:
        text = re.split(r"[/\\]", text)[-1]
    cleaned = re.sub(r"[\x00-\x1f\x7f<>:\"/\\|?*]", "", text).strip(" .")
    if not cleaned or len(cleaned) > 180 or re.fullmatch(r"[0-9a-f]{24,}", cleaned, re.IGNORECASE):
        return fallback
    return cleaned


def _extract_attachment_names(control) -> list[dict[str, object]]:
    """安全提取证明材料附件序号与文件名，绝不保留原始飞书签名链接。"""
    if not isinstance(control, dict):
        return []
    value = control.get("value")
    if not isinstance(value, list):
        return []
    raw_items = [item for item in value if item is not None and item != ""]
    if not raw_items:
        return []
    ext_names: list[str] = []
    ext = control.get("ext")
    if isinstance(ext, str) and ext.strip():
        stripped_ext = ext.strip()
        if stripped_ext.startswith("["):
            try:
                parsed_ext = json.loads(stripped_ext)
                if isinstance(parsed_ext, list):
                    ext_names = [str(x) if isinstance(x, str) else "" for x in parsed_ext]
            except ValueError:
                pass
        if not ext_names:
            with suppress(csv.Error, StopIteration):
                ext_names = next(
                    csv.reader([stripped_ext], quotechar="'", skipinitialspace=True, strict=True)
                )
        if not ext_names:
            with suppress(csv.Error, StopIteration):
                ext_names = next(csv.reader([stripped_ext], skipinitialspace=True))
    elif isinstance(ext, list):
        ext_names = [str(x) if isinstance(x, str) else "" for x in ext]

    attachments: list[dict[str, object]] = []
    for idx, item in enumerate(raw_items[:20]):
        candidate = ext_names[idx] if idx < len(ext_names) and ext_names[idx].strip() else None
        if not candidate and isinstance(item, dict):
            for key in ("name", "file_name", "filename", "title"):
                val = item.get(key)
                if isinstance(val, str) and val.strip():
                    candidate = val
                    break
            if not candidate and isinstance(item.get("url"), str):
                candidate = item["url"]
        elif not candidate and isinstance(item, str):
            candidate = item
        attachments.append({"index": idx, "name": _sanitize_attachment_name(candidate, idx)})
    return attachments


def _clean_duration(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite() or number < 0 or number > 100000:
        return None
    return format(number.normalize(), "f")


def _index_controls(controls):
    """平铺顶层控件和一层容器/明细组子控件，按 widget id 建索引。"""
    by_id = {}
    for control in controls:
        if not isinstance(control, dict):
            continue
        cid = control.get("id")
        if isinstance(cid, str) and cid:
            by_id[cid] = control
        val = control.get("value")
        if isinstance(val, list):
            for entry in val:
                if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                    by_id.setdefault(entry["id"], entry)
                elif isinstance(entry, list):
                    for nested in entry:
                        if isinstance(nested, dict) and isinstance(nested.get("id"), str):
                            by_id.setdefault(nested["id"], nested)
    return by_id


def _field_value(by_id, mapping, name):
    widget_id = mapping.fields.get(name)
    if not widget_id:
        return None
    control = by_id.get(widget_id)
    if not isinstance(control, dict):
        return None
    return control.get("value")


def _join_location(by_id, mapping, keys):
    parts = []
    for key in keys:
        text = _clean_text(_field_value(by_id, mapping, key), limit=100)
        if text and text not in parts:
            parts.append(text)
    return " / ".join(parts) if parts else None


def _extract_remote_work(by_id, controls, mapping):
    result = {}
    # 兼容飞书 outGroup 紧凑对象与平铺子控件两种返回格式
    for control in controls:
        if isinstance(control, dict) and control.get("type") == "outGroup":
            val = control.get("value")
            if isinstance(val, dict):
                mapping_keys = (
                    ("name", "outing_type", _clean_text),
                    ("start", "start_at", _clean_date),
                    ("end", "end_at", _clean_date),
                    ("interval", "duration", _clean_duration),
                    ("unit", "duration_unit", _clean_text),
                    ("reason", "reason", _clean_text),
                )
                for src, dst, fn in mapping_keys:
                    parsed = fn(val.get(src))
                    if parsed:
                        result[dst] = parsed
                image_count = _attachment_count(val.get("image"))
                if image_count:
                    result["attachment_count"] = image_count
    field_specs = (
        ("outing_type", "outing_type", _clean_text),
        ("start_at", "start_at", _clean_date),
        ("end_at", "end_at", _clean_date),
        ("duration", "duration", _clean_duration),
        ("unit", "duration_unit", _clean_text),
        ("reason", "reason", _clean_text),
        ("image", "attachment_count", _attachment_count),
    )
    for src, dst, fn in field_specs:
        if dst in result:
            continue
        parsed = fn(_field_value(by_id, mapping, src))
        if parsed:
            result[dst] = parsed
    return result or None


def _infer_trip_unit(start_at, end_at, duration_text):
    if not start_at or not end_at or not duration_text:
        return "DAY"
    try:
        span = datetime.fromisoformat(end_at) - datetime.fromisoformat(start_at)
        hours = span.total_seconds() / 3600
        value = float(duration_text)
    except (ValueError, TypeError):
        return "DAY"
    if 0 < hours <= 24 and abs(value - hours) <= 1.0:
        return "HOUR"
    return "DAY"


def _extract_trip_field_list(controls, mapping):
    rows = []
    for control in controls:
        if isinstance(control, dict) and control.get("type") == "fieldList":
            val = control.get("value")
            if isinstance(val, list):
                rows.extend(r for r in val if isinstance(r, list))
    if not rows:
        return {}
    result = {}
    starts, ends, durations = [], [], []
    trip_types, departures, destinations, bookings = [], [], [], []
    for row in rows:
        row_map = {c.get("id"): c.get("value") for c in row if isinstance(c, dict) and c.get("id")}
        interval = row_map.get(mapping.fields.get("date_interval"))
        if isinstance(interval, dict):
            s = _clean_date(interval.get("start"))
            e = _clean_date(interval.get("end"))
            d = _clean_duration(interval.get("interval"))
            if s:
                starts.append(s)
            if e:
                ends.append(e)
            if d:
                durations.append(Decimal(d))
        tt = _clean_text(row_map.get(mapping.fields.get("trip_type")), limit=120)
        if tt and tt not in trip_types:
            trip_types.append(tt)
        dep = " / ".join(
            p
            for p in (
                _clean_text(row_map.get(mapping.fields.get(k)), limit=100)
                for k in ("departure_country", "departure_province", "departure_city")
            )
            if p
        )
        if dep and dep not in departures:
            departures.append(dep)
        dst = " / ".join(
            p
            for p in (
                _clean_text(row_map.get(mapping.fields.get(k)), limit=100)
                for k in ("destination_country", "destination_province", "destination_city")
            )
            if p
        )
        if dst and dst not in destinations:
            destinations.append(dst)
        bk = _clean_text(row_map.get(mapping.fields.get("booking_line")), limit=200)
        if bk and bk not in bookings:
            bookings.append(bk)
    if starts:
        result["start_at"] = min(starts)
    if ends:
        result["end_at"] = max(ends)
    if durations:
        total_dur = format(sum(durations).normalize(), "f")
        result["duration"] = total_dur
        result["duration_unit"] = _infer_trip_unit(
            result.get("start_at"), result.get("end_at"), total_dur
        )
    if trip_types:
        result["trip_type"] = "；".join(trip_types)[:MAX_TEXT]
    if departures:
        result["departure"] = "；".join(departures)[:MAX_TEXT]
    if destinations:
        result["destination"] = "；".join(destinations)[:MAX_TEXT]
    if bookings:
        result["booking_line"] = "；".join(bookings)[:MAX_TEXT]
    if len(rows) > 1:
        result["detail_count"] = str(len(rows))
    return result


def _extract_business_trip(by_id, controls, mapping):
    result = {}
    for control in controls:
        if not isinstance(control, dict) or control.get("type") != "tripGroup":
            continue
        val = control.get("value")
        if not isinstance(val, dict):
            continue
        reason = _clean_text(val.get("reason") or val.get("remark"), limit=500)
        if reason:
            result["reason"] = reason
        schedules = val.get("schedule") or val.get("tripList") or val.get("trips")
        first = (
            schedules[0]
            if isinstance(schedules, list) and schedules and isinstance(schedules[0], dict)
            else val
        )
        start_at = _clean_date(first.get("trip_start_time") or first.get("start"))
        end_at = _clean_date(first.get("trip_end_time") or first.get("end"))
        duration = _clean_duration(
            val.get("interval") or val.get("trip_interval") or first.get("interval")
        )
        if start_at:
            result["start_at"] = start_at
        if end_at:
            result["end_at"] = end_at
        if duration:
            result["duration"] = duration
            result["duration_unit"] = _infer_trip_unit(start_at, end_at, duration)
        departure = _clean_text(first.get("departure"), limit=200)
        destination = _clean_text(first.get("destination"), limit=200)
        if departure:
            result["departure"] = departure
        if destination:
            result["destination"] = destination
        if isinstance(schedules, list) and len(schedules) > 1:
            result["detail_count"] = str(len(schedules))
        if result:
            return result

    field_list_result = _extract_trip_field_list(controls, mapping)
    if field_list_result:
        result.update(field_list_result)
    else:
        trip_type = _clean_text(_field_value(by_id, mapping, "trip_type"), limit=120)
        if trip_type:
            result["trip_type"] = trip_type
        interval = _field_value(by_id, mapping, "date_interval")
        if isinstance(interval, dict):
            start_at = _clean_date(interval.get("start"))
            end_at = _clean_date(interval.get("end"))
            duration = _clean_duration(interval.get("interval"))
            if start_at:
                result["start_at"] = start_at
            if end_at:
                result["end_at"] = end_at
            if duration:
                result["duration"] = duration
                result["duration_unit"] = _infer_trip_unit(start_at, end_at, duration)
        elif interval is not None:
            text = _clean_text(interval, limit=200)
            if text:
                result["date_interval"] = text
        departure = _join_location(
            by_id, mapping, ("departure_country", "departure_province", "departure_city")
        )
        if departure:
            result["departure"] = departure
        destination = _join_location(
            by_id, mapping, ("destination_country", "destination_province", "destination_city")
        )
        if destination:
            result["destination"] = destination
        booking = _clean_text(_field_value(by_id, mapping, "booking_line"), limit=200)
        if booking:
            result["booking_line"] = booking
    reason = _clean_text(_field_value(by_id, mapping, "reason"), limit=500)
    if reason:
        result["reason"] = reason
    return result or None


def extract_hr_display_form(mapping, controls):
    """按审批类型提取安全的差异化表单字段；无有效字段时返回 None。"""
    if mapping is None or not isinstance(controls, (list, tuple)):
        return None
    by_id = _index_controls(controls)
    kind = mapping.approval_type

    if kind == "REMOTE_WORK":
        return _extract_remote_work(by_id, controls, mapping)
    if kind == "BUSINESS_TRIP":
        return _extract_business_trip(by_id, controls, mapping)

    result = {}
    if kind == "POSITION_TRANSFER":
        specs = (
            ("application_type", "application_type", _clean_text),
            ("location_change_mode", "location_change_mode", _clean_text),
            ("current_department", "current_department", _clean_text),
            ("current_position", "current_position", _clean_text),
            ("current_work_location", "current_work_location", _clean_text),
            ("department", "target_department_raw", _clean_text),
            ("position", "target_position_raw", _clean_text),
            ("work_location", "target_work_location", _clean_text),
            ("effective_date", "effective_date", _clean_date),
            ("work_location_effective_date", "work_location_effective_date", _clean_date),
            ("salary_effective_date", "salary_effective_date", _clean_date),
            ("grade_suggestion", "grade_suggestion", _clean_text),
            ("hr_grade_suggestion", "hr_grade_suggestion", _clean_text),
            ("job_level", "job_level", _clean_text),
            ("management_level", "management_level", _clean_text),
            ("capability_level", "capability_level", _clean_text),
            ("reason", "reason", _clean_text),
            ("hr_salary_note", "hr_salary_note", _clean_text),
        )
    elif kind == "PROBATION_CONVERSION":
        specs = (
            ("organization", "organization", _clean_text),
            ("position", "position", _clean_text),
            ("hire_date", "hire_date", _clean_date),
            ("expected_conversion_date", "expected_conversion_date", _clean_date),
            ("conversion_date", "conversion_date", _clean_date),
            ("probation_result", "probation_result", _clean_text),
            ("conversion_type", "conversion_type", _clean_text),
            ("total_score", "total_score", _clean_duration),
            ("summary", "summary", _clean_narrative),
            ("values_statement", "values_statement", _clean_narrative),
            ("career_plan", "career_plan", _clean_narrative),
        )
    elif kind == "RESIGNATION":
        specs = (
            ("last_workday", "last_workday", _clean_date),
            ("reason", "reason", _clean_narrative),
            ("handover_person", "handover_count", _attachment_count),
        )
    elif kind == "PERSONAL_INFO_CHANGE":
        # 仅展示变更项分类、银行名称/开户行及非高敏学历/关系/附件数量，
        # 不透出银行卡号/手机号/住址等高敏字段
        specs = (
            ("change_types", "change_types", _clean_text),
            ("school", "school", _clean_text),
            ("major", "major", _clean_text),
            ("education", "education", _clean_text),
            ("graduation_month", "graduation_month", _clean_date),
            ("enrollment_proof", "enrollment_proof_count", _attachment_count),
            ("emergency_relation", "emergency_relation", _clean_text),
            ("bank_name", "bank_name", _clean_text),
            ("bank_branch", "bank_branch", _clean_text),
            ("bank_card_pdf", "bank_card_pdf_count", _attachment_count),
        )
    elif kind == "SALARY_ADJUSTMENT":
        # 仅展示变动类型、岗位、地点、说明、依据附件数与生效日期，不透出具体薪资金额
        specs = (
            ("change_kind", "change_kind", _clean_text),
            ("position", "position", _clean_text),
            ("work_location", "work_location", _clean_text),
            ("effective_date", "effective_date", _clean_date),
            ("reason", "reason", _clean_text),
            ("hr_note", "hr_note", _clean_text),
            ("evidence", "attachment_count", _attachment_count),
        )
    else:
        return None

    for src, dst, fn in specs:
        parsed = fn(_field_value(by_id, mapping, src))
        if parsed:
            result[dst] = parsed
    if kind == "SALARY_ADJUSTMENT":
        evidence_widget_id = mapping.fields.get("evidence")
        if evidence_widget_id:
            attachments = _extract_attachment_names(by_id.get(evidence_widget_id))
            if attachments:
                result["evidence_attachments"] = attachments
    return result or None
