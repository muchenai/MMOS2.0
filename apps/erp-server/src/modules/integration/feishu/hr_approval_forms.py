"""只读提取各类型飞书人事审批的差异化表单展示字段。

严格遵循最小可见原则：
- 不提取离职原因、转正自评叙述文本、银行卡号/手机号/详细住址/薪资金额等高敏信息；
- 仅提取各类型审批区别于其他审批的核心业务展示字段，供列表与详情差异化呈现；
- 解析失败或字段为空时安全跳过，不影响审批记录本体读取。
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

BEIJING = ZoneInfo("Asia/Shanghai")
MAX_TEXT = 1000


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
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.utcoffset() is not None:
            return parsed.astimezone(BEIJING).isoformat()
        return parsed.isoformat()
    except (ValueError, OverflowError):
        return text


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
    field_specs = (
        ("outing_type", "outing_type", _clean_text),
        ("start_at", "start_at", _clean_date),
        ("end_at", "end_at", _clean_date),
        ("duration", "duration", _clean_duration),
        ("unit", "duration_unit", _clean_text),
        ("reason", "reason", _clean_text),
    )
    for src, dst, fn in field_specs:
        if dst in result:
            continue
        parsed = fn(_field_value(by_id, mapping, src))
        if parsed:
            result[dst] = parsed
    return result or None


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
            result["duration_unit"] = "DAY"
        departure = _clean_text(first.get("departure"), limit=200)
        destination = _clean_text(first.get("destination"), limit=200)
        if departure:
            result["departure"] = departure
        if destination:
            result["destination"] = destination
        if result:
            return result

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
            result["duration_unit"] = "DAY"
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
            ("department", "target_department_raw", _clean_text),
            ("position", "target_position_raw", _clean_text),
            ("work_location", "target_work_location", _clean_text),
            ("effective_date", "effective_date", _clean_date),
            ("work_location_effective_date", "work_location_effective_date", _clean_date),
        )
    elif kind == "PROBATION_CONVERSION":
        specs = (
            ("organization", "organization", _clean_text),
            ("position", "position", _clean_text),
            ("hire_date", "hire_date", _clean_date),
            ("expected_conversion_date", "expected_conversion_date", _clean_date),
            ("conversion_date", "conversion_date", _clean_date),
        )
    elif kind == "RESIGNATION":
        specs = (("last_workday", "last_workday", _clean_date),)
    elif kind == "PERSONAL_INFO_CHANGE":
        # 仅展示变更项分类及非敏感学历信息，不透出银行卡/手机号/住址等高敏字段
        specs = (
            ("change_types", "change_types", _clean_text),
            ("school", "school", _clean_text),
            ("major", "major", _clean_text),
            ("education", "education", _clean_text),
            ("graduation_month", "graduation_month", _clean_text),
        )
    elif kind == "SALARY_ADJUSTMENT":
        # 仅展示变动类型、岗位、地点、试用期结果与生效日期，不透出具体薪资金额
        specs = (
            ("change_kind", "change_kind", _clean_text),
            ("position", "position", _clean_text),
            ("work_location", "work_location", _clean_text),
            ("probation_result", "probation_result", _clean_text),
            ("conversion_type", "conversion_type", _clean_text),
            ("effective_date", "effective_date", _clean_date),
        )
    else:
        return None

    for src, dst, fn in specs:
        parsed = fn(_field_value(by_id, mapping, src))
        if parsed:
            result[dst] = parsed
    return result or None
