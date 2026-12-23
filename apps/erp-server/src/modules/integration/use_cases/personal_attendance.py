"""Read and project one employee's real Feishu attendance result."""

import re
from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from ..feishu.apps import business_app
from ..feishu.attendance_client import FeishuAttendanceClient
from ..feishu.oauth_client import FeishuError
from ..models import FeishuPersonalAttendanceRead, FeishuPersonMapping

BEIJING = ZoneInfo("Asia/Shanghai")
SOURCE = "FEISHU_PERSONAL_ATTENDANCE"
MAX_DAILY_HOURS = Decimal("8")
HOURS_PER_WORKDAY = Decimal("8")
_UNSIGNED_NUMBER = re.compile(r"^\d+(?:\.\d+)?$")
_HOURS_AND_MINUTES = re.compile(
    r"^(?:(?P<hours>\d+(?:\.\d+)?)\s*(?:小时|时|hours?|hrs?|h))?"
    r"(?:\s*(?P<minutes>\d+(?:\.\d+)?)\s*(?:分钟|分|minutes?|mins?|m))?$",
    re.IGNORECASE,
)


def enabled():
    config = settings.FEISHU_PERSONAL_ATTENDANCE
    return isinstance(config, dict) and config.get("enabled") is True


def _decimal(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() and number >= 0 else None


def _text(value):
    number = _decimal(value)
    if number is None:
        return None
    quantized = number.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    normalized = quantized.normalize()
    text = format(normalized, "f")
    return "0" if text in {"-0", "0.0", "-0.0"} else text


def _raw_text(value):
    number = _decimal(value)
    if number is None:
        return None
    normalized = number.normalize()
    text = format(normalized, "f")
    return "0" if text in {"-0", "0.0"} else text


def _clean_decimal_text(value, *, scale: str = "0.001") -> str:
    number = _decimal(value)
    if number is None:
        return "0"
    quantized = number.quantize(Decimal(scale), rounding=ROUND_HALF_UP)
    normalized = quantized.normalize()
    text = format(normalized, "f")
    return "0" if text in {"-0", "0.0", "-0.0"} else text


def _epoch(value):
    number = _decimal(value)
    if number is None:
        return None
    seconds = int(number)
    if seconds > 100_000_000_000:
        seconds //= 1000
    try:
        return datetime.fromtimestamp(seconds, tz=BEIJING)
    except (OverflowError, OSError, ValueError):
        return None


def _date(value):
    if isinstance(value, int):
        value = str(value)
    if not isinstance(value, str) or len(value) != 8 or not value.isdigit():
        return None
    try:
        return datetime.strptime(value, "%Y%m%d").date()
    except ValueError:
        return None


def _duration(value):
    if isinstance(value, str):
        cleaned = value.replace(",", "").strip()
        if not cleaned or cleaned.startswith("-"):
            return None
        match = _HOURS_AND_MINUTES.fullmatch(cleaned)
        if match and (match.group("hours") is not None or match.group("minutes") is not None):
            total = (
                _decimal(match.group("hours")) if match.group("hours") is not None else Decimal("0")
            )
            if total is None:
                return None
            if match.group("minutes") is not None:
                minutes = _decimal(match.group("minutes"))
                if minutes is None:
                    return None
                total += minutes / Decimal("60")
            return total
        if _UNSIGNED_NUMBER.fullmatch(cleaned):
            return _decimal(cleaned)
        return None
    return _decimal(value)


_DURATION_TITLE_ALIASES = frozenset(
    {
        "出勤时长",
        "实际出勤时长",
        "考勤时长",
        "工作时长",
        "实际工作时长",
        "计薪工作时长",
        "实际工作时间",
        "出勤时间",
        "实际出勤时间",
        "有效出勤时长",
        "工作总时长",
    }
)
_SUMMARY_CODE_FIELDS = {
    "52102": "actual_days",
    "52107": "overtime_hours",
}
_SUMMARY_TITLE_FIELDS = (
    (
        "actual_days",
        {
            "实际出勤天数",
            "出勤天数",
            "实际出勤",
            "计薪出勤天数",
            "打卡天数",
            "工作日出勤天数-旧",
            "工作日出勤天数",
        },
    ),
    ("required_days", {"应出勤天数", "排班天数", "计划出勤天数", "应出勤"}),
    ("leave_hours", {"请假时长", "请假总时长", "请假时间", "休假时长", "请假", "请假天数"}),
    (
        "overtime_hours",
        {"加班时长", "加班总时长", "加班时间", "有效加班时长", "加班工作时长", "加班"},
    ),
    ("late_count", {"迟到次数", "迟到"}),
    ("early_count", {"早退次数", "早退"}),
    ("lack_count", {"缺卡次数", "缺卡"}),
    ("absent_days", {"旷工天数", "旷工"}),
)
_STAT_UNIT_SUFFIX = re.compile(r"[（(][^）)]*[）)]\s*$")
_STAT_UNIT_TEXT = re.compile(r"\s*(?:天|次|days?|times?)\s*$", re.IGNORECASE)
_STATUS_PRIORITY = {
    "Absent": 100,
    "旷工": 100,
    "Lack": 90,
    "缺卡": 90,
    "SeriousLate": 80,
    "严重迟到": 80,
    "Late": 70,
    "迟到": 70,
    "Early": 60,
    "早退": 60,
    "Leave": 50,
    "请假": 50,
    "BusinessTrip": 45,
    "Trip": 45,
    "出差": 45,
    "Out": 40,
    "外出": 40,
    "Overtime": 35,
    "加班": 35,
    "Invalid": 30,
    "NotSigned": 25,
    "Todo": 20,
    "Normal": 10,
    "正常": 10,
    "OnDuty": 8,
    "OffDuty": 5,
    "NoNeedCheck": 3,
    "NO_RECORD": 0,
}


def _normalize_stat_title(title):
    if not isinstance(title, str):
        return ""
    cleaned = re.sub(r"\s+", "", title.strip())
    while True:
        stripped = _STAT_UNIT_SUFFIX.sub("", cleaned)
        if stripped == cleaned:
            break
        cleaned = stripped
    return cleaned.casefold()


def _stat_items(data):
    items = []
    for user_data in data.get("user_datas", []) if isinstance(data, dict) else []:
        for item in user_data.get("datas", []) if isinstance(user_data, dict) else []:
            if isinstance(item, dict):
                items.append(item)
    return items


def _stat_number(value):
    duration = _duration(value)
    if duration is not None:
        return duration
    if isinstance(value, str):
        stripped = _STAT_UNIT_TEXT.sub("", value.replace(",", "").strip())
        if _UNSIGNED_NUMBER.fullmatch(stripped):
            return _decimal(stripped)
    return None


def _stats_duration(data):
    config = settings.FEISHU_PERSONAL_ATTENDANCE
    codes = set(config.get("duration_codes", [])) if isinstance(config, dict) else set()
    custom_raw = set(config.get("duration_titles", [])) if isinstance(config, dict) else set()
    custom_normalized = {norm for title in custom_raw if (norm := _normalize_stat_title(title))}
    builtin_normalized = {_normalize_stat_title(title) for title in _DURATION_TITLE_ALIASES}
    items = _stat_items(data)

    # 自定义 duration_codes / duration_titles 优先于内置标题别名。
    for item in items:
        raw_title = item.get("title")
        normalized_title = _normalize_stat_title(raw_title)
        if (
            item.get("code") in codes
            or raw_title in custom_raw
            or (normalized_title and normalized_title in custom_normalized)
        ):
            duration = _duration(item.get("value"))
            if duration is not None:
                return duration, raw_title or item.get("code") or ""

    for item in items:
        raw_title = item.get("title")
        if _normalize_stat_title(raw_title) in builtin_normalized:
            duration = _duration(item.get("value"))
            if duration is not None:
                return duration, raw_title or item.get("code") or ""
    return None, ""


def _stats_summary(data):
    normalized_map = {
        field: {_normalize_stat_title(alias) for alias in aliases}
        for field, aliases in _SUMMARY_TITLE_FIELDS
    }
    summary = {}
    items = _stat_items(data)
    for item in items:
        code = str(item.get("code") or "").strip()
        field_by_code = _SUMMARY_CODE_FIELDS.get(code)
        if field_by_code and field_by_code not in summary:
            parsed = _stat_number(item.get("value"))
            if parsed is not None:
                summary[field_by_code] = _clean_decimal_text(parsed)
    for item in items:
        normalized_title = _normalize_stat_title(item.get("title"))
        if not normalized_title:
            continue
        for field, aliases in normalized_map.items():
            if field in summary or normalized_title not in aliases:
                continue
            parsed = _stat_number(item.get("value"))
            if parsed is not None:
                summary[field] = _clean_decimal_text(parsed)
    return summary


def _pick_status(statuses):
    candidates = [
        str(status).strip()
        for status in statuses
        if isinstance(status, str) and str(status).strip()
    ]
    if not candidates:
        return "NO_RECORD"
    return max(candidates, key=lambda status: _STATUS_PRIORITY.get(status, 15))


def _record_location(punch):
    if not isinstance(punch, dict):
        return ""
    for key in ("location_name", "address", "check_location", "wifi_name"):
        value = punch.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _record_note(record, check_in=None, check_out=None):
    notes = []
    for source in (record, check_in, check_out):
        if not isinstance(source, dict):
            continue
        for key in ("comment", "reason", "exception_reason", "outside_remark", "remark"):
            value = source.get(key)
            if isinstance(value, str) and value.strip() and value.strip() not in notes:
                notes.append(value.strip())
    return "；".join(notes)


def _record(record):
    if not isinstance(record, dict):
        return None, None, {}, "NO_RECORD"
    check_in = record.get("check_in_record")
    check_out = record.get("check_out_record")
    check_in_at = _epoch(check_in.get("check_time")) if isinstance(check_in, dict) else None
    check_out_at = _epoch(check_out.get("check_time")) if isinstance(check_out, dict) else None
    hours = None
    if check_in_at and check_out_at and check_out_at >= check_in_at:
        hours = min(
            Decimal(str((check_out_at - check_in_at).total_seconds())) / Decimal("3600"),
            MAX_DAILY_HOURS,
        )
    check_in_result = record.get("check_in_result") or None
    check_out_result = record.get("check_out_result") or None
    check_in_location = _record_location(check_in)
    check_out_location = _record_location(check_out)
    note = _record_note(record, check_in, check_out)
    values = {
        "check_in_at": check_in_at.isoformat() if check_in_at else None,
        "check_out_at": check_out_at.isoformat() if check_out_at else None,
        "check_in_result": check_in_result,
        "check_out_result": check_out_result,
        "check_in_location": check_in_location or None,
        "check_out_location": check_out_location or None,
        "hours": _text(hours),
        "note": note or None,
    }
    status = _pick_status([check_in_result, check_out_result, record.get("result")])
    return (
        check_in_at,
        check_out_at,
        {key: value for key, value in values.items() if value is not None},
        status,
    )


def _normalize_tasks(data, month):
    daily = {}
    safe_results = []
    for result in data.get("user_task_results", []) if isinstance(data, dict) else []:
        day = _date(result.get("day")) if isinstance(result, dict) else None
        if not day or day.month != month.month or day.year != month.year:
            continue
        segments = []
        segment_statuses = []
        raw_records = result.get("records", []) if isinstance(result, dict) else []
        for record in raw_records if isinstance(raw_records, list) else []:
            check_in_at, check_out_at, values, status = _record(record)
            segment_statuses.append(status)
            if values:
                segments.append((check_in_at, check_out_at, values))

        day_level_statuses = [
            result.get(key)
            for key in ("result", "status", "day_status", "check_result")
            if isinstance(result.get(key), str)
        ]
        all_statuses = [*segment_statuses, *day_level_statuses]
        day_note = _record_note(result)

        if segments:
            if len(segments) == 1:
                aggregated_values = dict(segments[0][2])
            else:
                in_times = [seg[0] for seg in segments if seg[0] is not None]
                out_times = [seg[1] for seg in segments if seg[1] is not None]
                seg_hours = [
                    value
                    for _, _, seg_vals in segments
                    if (value := _decimal(seg_vals.get("hours"))) is not None
                ]
                seg_in_results = [
                    seg_vals["check_in_result"]
                    for _, _, seg_vals in segments
                    if seg_vals.get("check_in_result")
                ]
                seg_out_results = [
                    seg_vals["check_out_result"]
                    for _, _, seg_vals in segments
                    if seg_vals.get("check_out_result")
                ]
                seg_notes = []
                for _, _, seg_vals in segments:
                    seg_note = seg_vals.get("note")
                    if seg_note and seg_note not in seg_notes:
                        seg_notes.append(seg_note)
                aggregated_values = {
                    **({"check_in_at": min(in_times).isoformat()} if in_times else {}),
                    **({"check_out_at": max(out_times).isoformat()} if out_times else {}),
                    **({"check_in_result": _pick_status(seg_in_results)} if seg_in_results else {}),
                    **(
                        {"check_out_result": _pick_status(seg_out_results)}
                        if seg_out_results
                        else {}
                    ),
                    **(
                        {"hours": _text(min(sum(seg_hours, Decimal("0")), MAX_DAILY_HOURS))}
                        if seg_hours
                        else {}
                    ),
                    **({"note": "；".join(seg_notes)} if seg_notes else {}),
                    "segments": [seg[2] for seg in segments],
                }
            if day_note and "note" not in aggregated_values:
                aggregated_values["note"] = day_note
            daily[day.isoformat()] = {
                "date": day.isoformat(),
                "status": _pick_status(all_statuses),
                "values": aggregated_values,
            }
        else:
            fallback_status = _pick_status(all_statuses)
            fallback_values = {"note": day_note} if day_note else {}
            daily[day.isoformat()] = {
                "date": day.isoformat(),
                "status": fallback_status,
                "values": fallback_values,
            }

        safe_results.append(
            {
                "day": day.isoformat(),
                "group_id": result.get("group_id", ""),
                "shift_id": result.get("shift_id", ""),
                "record_count": len(raw_records) if isinstance(raw_records, list) else 0,
            }
        )
    return [daily[key] for key in sorted(daily)], safe_results


def _person(actor, person_id):
    from modules.hr.models import Person
    from modules.iam.services import business_read_scope

    scope = business_read_scope(actor, "hr.view_people")
    return get_object_or_404(Person.objects.filter(scope.people_filter()), pk=person_id)


def _mapping(person):
    app = business_app("hr").require_credentials()
    rows = list(
        FeishuPersonMapping.objects.filter(
            app_id=app.app_id,
            tenant__tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
            person=person,
            employee_no_snapshot=person.employee_no,
            person__person_type="INTERNAL",
        ).exclude(user_id__isnull=True)
    )
    if len(rows) != 1 or not rows[0].user_id:
        raise ValueError("attendance_person_mapping_incomplete")
    return rows[0]


def read_personal_attendance(person, month, *, read_mode="MANUAL", transport=None):
    month = month.replace(day=1)
    config = settings.FEISHU_PERSONAL_ATTENDANCE
    employee_type = (
        config.get("employee_type", "employee_id") if isinstance(config, dict) else "employee_id"
    )
    if employee_type not in {"employee_id", "employee_no"}:
        raise ValueError("attendance_employee_type_invalid")
    mapping = _mapping(person)
    user_id = mapping.user_id if employee_type == "employee_id" else mapping.employee_no_snapshot
    start = month.replace(day=1)
    end = month.replace(day=monthrange(month.year, month.month)[1])
    client = FeishuAttendanceClient(transport=transport)
    tasks = client.query_user_tasks(user_id, start, end, employee_type=employee_type)
    for key in ("invalid_user_ids", "unauthorized_user_ids"):
        if isinstance(tasks, dict) and user_id in tasks.get(key, []):
            raise ValueError("attendance_user_not_authorized")
    daily, safe_tasks = _normalize_tasks(tasks, start)
    stats = {}
    stats_error = ""
    try:
        stats = client.query_user_stats(user_id, start, end, employee_type=employee_type)
    except FeishuError as exc:
        stats_error = str(exc)
    total_hours, duration_field = _stats_duration(stats)
    summary = _stats_summary(stats)
    actual_days = _decimal(summary.get("actual_days")) if summary else None
    if total_hours is None:
        valid_hours = [
            value
            for day in daily
            if (value := _decimal(day.get("values", {}).get("hours"))) is not None
        ]
        if valid_hours:
            total_hours = sum(valid_hours, Decimal("0"))
            duration_mode = "TASK_SPAN"
        elif actual_days is not None:
            duration_mode = "STATS_DAYS"
        elif stats_error:
            # 统计接口异常且无法从打卡任务推导工时时，
            # 交由外层按可重试读取失败处理，不误判为字段未映射。
            raise FeishuError(stats_error)
        elif not any(_is_clocked_in_entry(day)[0] is not None for day in daily) and not _stat_items(
            stats
        ):
            # 尚无打卡与统计数据（如月初 1 日 00:05 尚无打卡）正常落为 0 出勤，不误报字段未映射。
            total_hours = Decimal("0")
            actual_days = Decimal("0")
            duration_mode = "NO_RECORDS"
        else:
            duration_mode = "UNMAPPED"
    else:
        duration_mode = "STATS"
    raw_days = (
        actual_days
        if actual_days is not None
        else ((total_hours / Decimal("8")) if total_hours is not None else None)
    )
    return {
        "source_user_id": user_id,
        "source_employee_type": employee_type,
        "daily": daily,
        "total_hours": _text(total_hours),
        "total_days": _text(raw_days),
        "source_snapshot": {
            "tasks": safe_tasks,
            "stats": stats if isinstance(stats, dict) else {},
        },
        "mapping": {
            "duration_mode": duration_mode,
            "duration_field": duration_field,
            "stats_error": stats_error,
            "timezone": "Asia/Shanghai",
            "raw_total_hours": _raw_text(total_hours),
            "raw_total_days": _raw_text(raw_days),
            **({"summary": summary} if summary else {}),
        },
    }


def _mapping_summary(mapping):
    if not isinstance(mapping, dict):
        return None
    summary = mapping.get("summary")
    return summary if isinstance(summary, dict) and summary else None


def _cap_daily_entry(entry):
    if not isinstance(entry, dict):
        return entry, False
    values = entry.get("values")
    if not isinstance(values, dict):
        return entry, False
    hours = _decimal(values.get("hours"))
    if hours is None:
        return entry, False
    was_capped = hours > MAX_DAILY_HOURS
    capped = MAX_DAILY_HOURS if was_capped else hours
    formatted = _text(capped)
    if not was_capped and values.get("hours") == formatted:
        return entry, False
    return {**entry, "values": {**values, "hours": formatted}}, was_capped


def _cap_daily_list_with_flag(daily):
    if not isinstance(daily, list):
        return [], False
    capped_items = []
    any_capped = False
    for item in daily:
        capped_item, was_capped = _cap_daily_entry(item)
        capped_items.append(capped_item)
        any_capped = any_capped or was_capped
    return capped_items, any_capped


def _cap_daily_list(daily):
    capped_items, _ = _cap_daily_list_with_flag(daily)
    return capped_items


def _resolved_row_summary_and_days(row):
    mapping = row.mapping if isinstance(row.mapping, dict) else {}
    base_summary = dict(_mapping_summary(mapping) or {})
    had_actual_days = "actual_days" in base_summary
    snap = row.source_snapshot if isinstance(row.source_snapshot, dict) else {}
    stats = snap.get("stats") if isinstance(snap.get("stats"), dict) else None
    if stats and ("actual_days" not in base_summary or "overtime_hours" not in base_summary):
        recovered = _stats_summary(stats)
        for key, value in recovered.items():
            if key not in base_summary:
                base_summary[key] = value
    total_days = _text(row.total_days) if row.total_days else None
    raw_total_days = (
        _raw_text(mapping.get("raw_total_days"))
        if mapping.get("raw_total_days") is not None
        else None
    )
    if not had_actual_days and "actual_days" in base_summary:
        actual_dec = _decimal(base_summary["actual_days"])
        if actual_dec is not None:
            total_days = _text(actual_dec)
            raw_total_days = _raw_text(actual_dec)
    return (base_summary or None), total_days, raw_total_days


def resolve_feishu_attendance_snapshot(row) -> dict:
    """Resolve authoritative summary (52102/52107), 8h-capped daily list, and clean totals."""
    if row is None:
        return {
            "summary": None,
            "total_hours": None,
            "total_days": None,
            "raw_total_hours": None,
            "raw_total_days": None,
            "daily": [],
        }
    mapping = row.mapping if isinstance(row.mapping, dict) else {}
    summary, total_days, raw_total_days = _resolved_row_summary_and_days(row)
    capped_daily, had_capped_hours = _cap_daily_list_with_flag(row.daily)
    raw_hours_val = mapping.get("raw_total_hours")
    raw_total_hours = _raw_text(raw_hours_val) if raw_hours_val is not None else None
    if had_capped_hours and mapping.get("duration_mode") == "TASK_SPAN":
        capped_sum = Decimal("0")
        has_any_hours = False
        for entry in capped_daily:
            if not isinstance(entry, dict):
                continue
            vals = entry.get("values")
            if not isinstance(vals, dict):
                continue
            h = _decimal(vals.get("hours"))
            if h is not None:
                capped_sum += h
                has_any_hours = True
        total_hours = (
            _text(capped_sum)
            if has_any_hours
            else (_text(row.total_hours) if row.total_hours else None)
        )
        if raw_total_hours is None and row.total_hours:
            raw_total_hours = _raw_text(row.total_hours)
        has_valid_actual_days = bool(summary and _decimal(summary.get("actual_days")) is not None)
        if has_any_hours and not has_valid_actual_days:
            total_days = _text(capped_sum / HOURS_PER_WORKDAY)
            if raw_total_days is None and row.total_days:
                raw_total_days = _raw_text(row.total_days)
    else:
        total_hours = _text(row.total_hours) if row.total_hours else None
    return {
        "summary": summary,
        "total_hours": total_hours,
        "total_days": total_days,
        "raw_total_hours": raw_total_hours,
        "raw_total_days": raw_total_days,
        "daily": capped_daily,
    }


def _parse_approval_date(value) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return (
            timezone.localtime(value, BEIJING).date() if timezone.is_aware(value) else value.date()
        )
    text = str(value or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return timezone.localtime(dt, BEIJING).date() if timezone.is_aware(dt) else dt.date()
    except ValueError:
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d"):
            try:
                return datetime.strptime(text[:10], fmt).date()
            except ValueError:
                continue
        return None


def _approval_duration_to_hours(duration_val, unit_val: str) -> Decimal:
    num = _decimal(duration_val)
    if num is None or num <= 0:
        return Decimal("0")
    unit = str(unit_val or "").strip().upper()
    if "HALF_DAY" in unit or "半天" in unit:
        return num * Decimal("4")
    if "DAY" in unit or "天" in unit:
        return num * HOURS_PER_WORKDAY
    if "MIN" in unit or "分" in unit:
        return num / Decimal("60")
    return num


def _approval_duration_to_days(duration_val, unit_val: str) -> Decimal:
    num = _decimal(duration_val)
    if num is None or num <= 0:
        return Decimal("0")
    unit = str(unit_val or "").strip().upper()
    if "HALF_DAY" in unit or "半天" in unit:
        return num * Decimal("0.5")
    if "HOUR" in unit or "时" in unit or unit == "H":
        return num / HOURS_PER_WORKDAY
    if "MIN" in unit or "分" in unit:
        return num / (HOURS_PER_WORKDAY * Decimal("60"))
    return num


def _clip_hours_by_timestamps(
    fields: dict, hours: Decimal, month_start: date, month_end: date
) -> Decimal | None:
    unit = str(fields.get("duration_unit") or "").strip().upper()
    if unit not in {"HOUR", "HOURS", "H", "小时", "MINUTE", "MINUTES", "MIN", "分钟"}:
        return None
    try:
        start = datetime.fromisoformat(str(fields["start_at"]).replace("Z", "+00:00"))
        end = datetime.fromisoformat(str(fields["end_at"]).replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError):
        return None
    if timezone.is_naive(start) or timezone.is_naive(end):
        return None
    start, end = start.astimezone(BEIJING), end.astimezone(BEIJING)

    def elapsed_hours(until: datetime) -> Decimal:
        return Decimal((until - start) // timedelta(microseconds=1)) / Decimal("3600000000")

    if elapsed_hours(end) != hours:
        return None
    total = Decimal("0")
    day = max(start.date(), month_start)
    while day <= min(end.date(), month_end):
        midnight = datetime.combine(day, time.min, BEIJING)
        before = elapsed_hours(max(midnight, start))
        after = elapsed_hours(min(midnight + timedelta(days=1), end))
        portion = after.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP) - before.quantize(
            Decimal("0.001"), rounding=ROUND_HALF_UP
        )
        if portion > 0:
            total += portion
        day += timedelta(days=1)
    return total


def _clip_cross_month_leave_days(
    fields: dict,
    start_day: date,
    end_day: date,
    days: Decimal,
    month_start: date,
    month_end: date,
    calendars: dict,
) -> Decimal:
    if start_day >= month_start and end_day <= month_end:
        return days
    hours = _approval_duration_to_hours(fields.get("duration"), fields.get("duration_unit") or "")
    clipped_hours = _clip_hours_by_timestamps(fields, hours, month_start, month_end)
    if clipped_hours is not None:
        return clipped_hours / HOURS_PER_WORKDAY
    unit = str(fields.get("duration_unit") or "").strip().upper()
    if (
        unit in {"DAY", "DAYS", "D", "天", "工作日", ""}
        and days == days.to_integral_value()
        and 0 < (end_day - start_day).days <= 366
    ):
        key = (start_day, end_day)
        if key not in calendars:
            from modules.organization.services import (
                company_calendar_projection,
                sole_calendar_company_id,
            )

            company = sole_calendar_company_id()
            projection = (
                company_calendar_projection(company, start_day, end_day) if company else None
            )
            if projection and not projection["missing_days"]:
                calendars[key] = [d for d, is_work in projection["days"].items() if is_work]
            else:
                calendars[key] = None
        workdays = calendars[key]
        if workdays and days == Decimal(len(workdays)):
            return Decimal(sum(1 for d in workdays if month_start <= d <= month_end))
    total_span = (end_day - start_day).days + 1
    overlap_start = max(start_day, month_start)
    overlap_end = min(end_day, month_end)
    overlap_days = max(0, (overlap_end - overlap_start).days + 1)
    if total_span <= 0 or overlap_days <= 0:
        return Decimal("0")
    return (days * Decimal(overlap_days)) / Decimal(total_span)


def _clip_cross_month_overtime_hours(
    fields: dict,
    start_day: date,
    end_day: date,
    hours: Decimal,
    month_start: date,
    month_end: date,
) -> Decimal:
    if start_day >= month_start and end_day <= month_end:
        return hours
    clipped = _clip_hours_by_timestamps(fields, hours, month_start, month_end)
    if clipped is not None:
        return clipped
    total_span = (end_day - start_day).days + 1
    overlap_start = max(start_day, month_start)
    overlap_end = min(end_day, month_end)
    overlap_days = max(0, (overlap_end - overlap_start).days + 1)
    if total_span <= 0 or overlap_days <= 0:
        return Decimal("0")
    return (hours * Decimal(overlap_days)) / Decimal(total_span)


def monthly_attendance_approval_summary(person_id: int, month: date) -> dict[str, str | None]:
    """只读汇总单人单月已通过飞书请假审批（天）与加班审批（小时）。"""
    from ..feishu.approval_field_mapping import DISPLAY_MAPPINGS
    from .approval_display import approved_attendance_display_records

    month_start = month.replace(day=1)
    month_end = month.replace(day=monthrange(month.year, month.month)[1])
    codes = {key: mapping.approval_code for key, mapping in DISPLAY_MAPPINGS.items()}
    leave_code = codes.get("LEAVE", "")
    ot_code = codes.get("OVERTIME", "")
    target_codes = [code for code in (leave_code, ot_code) if code]
    if not target_codes:
        return {"leave_days": "0", "overtime_hours": None}

    metas = approved_attendance_display_records(
        person_ids=[person_id],
        approval_codes=target_codes,
    )
    total_leave_days = Decimal("0")
    total_ot_hours = Decimal("0")
    has_ot_approval = False
    calendars: dict = {}

    for meta in metas:
        ev = meta.source_event
        if ev is None or (ev.approval_status or "").upper() != "APPROVED":
            continue
        fields = meta.outing_fields if isinstance(meta.outing_fields, dict) else {}
        if str(fields.get("feishu_status") or "").strip().upper() == "REVERTED":
            continue
        start_day = _parse_approval_date(fields.get("start_at")) or (
            timezone.localtime(meta.effective_at, BEIJING).date()
            if meta.effective_at
            else (timezone.localtime(ev.occurred_at, BEIJING).date() if ev.occurred_at else None)
        )
        end_day = _parse_approval_date(fields.get("end_at")) or start_day
        if start_day is None:
            continue
        if end_day < start_day:
            end_day = start_day
        if end_day < month_start or start_day > month_end:
            continue

        if meta.approval_code == leave_code:
            days = _approval_duration_to_days(
                fields.get("duration"), fields.get("duration_unit") or ""
            )
            if days > 0:
                total_leave_days += _clip_cross_month_leave_days(
                    fields, start_day, end_day, days, month_start, month_end, calendars
                )
        elif meta.approval_code == ot_code:
            hours = _approval_duration_to_hours(
                fields.get("duration"), fields.get("duration_unit") or ""
            )
            if hours > 0:
                clipped = _clip_cross_month_overtime_hours(
                    fields, start_day, end_day, hours, month_start, month_end
                )
                if clipped > 0:
                    has_ot_approval = True
                    total_ot_hours += clipped

    return {
        "leave_days": _clean_decimal_text(total_leave_days),
        "overtime_hours": _clean_decimal_text(total_ot_hours) if has_ot_approval else None,
    }


def _projection(person_id, month):
    rows = list(
        FeishuPersonalAttendanceRead.objects.filter(person_id=person_id, month=month).order_by(
            "-attempted_at", "-pk"
        )
    )
    if not rows:
        return None
    success = next(
        (row for row in rows if row.state == FeishuPersonalAttendanceRead.State.SUCCESS), None
    )
    latest = rows[0]
    original = next(
        (
            row.pk
            for row in reversed(rows)
            if row.state == FeishuPersonalAttendanceRead.State.SUCCESS
            and row.read_mode == FeishuPersonalAttendanceRead.ReadMode.PREVIOUS_MONTH
        ),
        None,
    )
    history = []
    for row in rows:
        resolved = resolve_feishu_attendance_snapshot(row)
        history.append(
            {
                "read_at": row.read_at or row.attempted_at,
                "total_hours": resolved["total_hours"],
                "total_days": resolved["total_days"],
                "raw_total_hours": resolved["raw_total_hours"],
                "raw_total_days": resolved["raw_total_days"],
                "summary": resolved["summary"],
                "source": SOURCE,
                "read_mode": row.read_mode,
                "version": row.version,
                "state": row.state,
                "is_original_snapshot": row.pk == original,
                "failure_reason": row.failure_reason or None,
                "daily": resolved["daily"],
            }
        )
    if not success:
        return {
            "state": "FAILED",
            "month": month.strftime("%Y-%m"),
            "total_hours": None,
            "total_days": None,
            "raw_total_hours": None,
            "raw_total_days": None,
            "summary": None,
            "read_at": None,
            "daily": [],
            "history": history,
            "source": SOURCE,
            "failure_reason": latest.failure_reason or "attendance_source_unavailable",
            "last_attempt_at": latest.attempted_at,
            "last_success_at": None,
        }
    resolved_success = resolve_feishu_attendance_snapshot(success)
    return {
        "state": "AVAILABLE",
        "month": month.strftime("%Y-%m"),
        "total_hours": resolved_success["total_hours"],
        "total_days": resolved_success["total_days"],
        "raw_total_hours": resolved_success["raw_total_hours"],
        "raw_total_days": resolved_success["raw_total_days"],
        "summary": resolved_success["summary"],
        "read_at": success.read_at,
        "daily": resolved_success["daily"],
        "history": history,
        "source": SOURCE,
        "failure_reason": (
            latest.failure_reason
            if latest.state == FeishuPersonalAttendanceRead.State.FAILED
            else None
        ),
        "last_attempt_at": latest.attempted_at,
        "last_success_at": success.read_at,
    }


def personal_attendance(actor, person_id, month):
    month = month.replace(day=1)
    _person(actor, person_id)
    return _projection(person_id, month)


def can_refresh_personal_attendance(actor):
    from modules.iam import services as iam

    if (
        not actor
        or not actor.is_active
        or not actor.is_authenticated
        or iam.interactive_login_forbidden(actor.pk)
        or iam.person_access_ended(actor.pk)
    ):
        return False
    if iam.business_permissions_enabled():
        return iam.business_permission_scope(actor, "hr.sync_person_attendance") == "all"
    return actor.has_perm("hr.sync_person_attendance")


def fetch_attendance_result(person, month, *, transport=None):
    try:
        return read_personal_attendance(person, month, transport=transport), ""
    except (FeishuError, ValueError) as exc:
        code = str(exc)
        if not code.startswith("attendance_") or not code.replace("_", "").isalnum():
            code = "attendance_source_unavailable"
        return None, code[:128]


def _trigger_output_attendance_reconciliation(person_id: int) -> None:
    from modules.annotation.services import reconcile_person_attendance_anomalies

    reconcile_person_attendance_anomalies(person_id)


def _parse_daily_date(value) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str):
        stripped = value.strip()
        try:
            return date.fromisoformat(stripped[:10])
        except ValueError:
            pass
    return _date(value)


def _is_clocked_in_entry(entry: dict) -> tuple[date | None, str | None, str]:
    day = _parse_daily_date(entry.get("date") or entry.get("day"))
    if day is None:
        return None, None, ""
    status = str(entry.get("status") or "").strip()
    if status in {"NO_RECORD", "Lack", "Absent", "缺卡", "旷工", "未打卡"}:
        return None, None, ""
    values = entry.get("values") if isinstance(entry.get("values"), dict) else {}
    hours_dec = _decimal(values.get("hours"))
    has_punch = (
        bool(values.get("check_in_at") or values.get("check_out_at"))
        or (hours_dec is not None and hours_dec > 0)
        or (not values and status in {"Normal", "正常", "Early", "Late", "早退", "迟到"})
    )
    if not has_punch:
        return None, None, ""
    return day, _text(hours_dec), status


def _clocked_days(daily):
    return {
        day
        for item in (daily if isinstance(daily, list) else [])
        if isinstance(item, dict) and (day := _is_clocked_in_entry(item)[0]) is not None
    }


def clocked_person_days(person_days: set[tuple[int, date]]) -> set[tuple[int, date]]:
    """Return only requested days present in each person's latest successful monthly read."""
    people_by_month = defaultdict(set)
    for person_id, day in person_days:
        people_by_month[day.replace(day=1)].add(person_id)
    scope = Q(pk__in=[])
    for month, people in people_by_month.items():
        scope |= Q(month=month, person_id__in=people)
    rows = (
        FeishuPersonalAttendanceRead.objects.filter(
            scope, state=FeishuPersonalAttendanceRead.State.SUCCESS
        )
        .order_by("person_id", "month", "-attempted_at", "-pk")
        .distinct("person_id", "month")
        .values_list("person_id", "month", "daily")
    )
    return {
        (person_id, day)
        for person_id, month, daily in rows
        for day in _clocked_days(daily)
        if day.replace(day=1) == month and (person_id, day) in person_days
    }


def person_month_clocked_days(person_id: int, month: date) -> set[date] | None:
    """读取指定人员某月最新成功打卡快照的有效打卡日期集合；该月未成功读取时返回 None。"""
    month_start = month.replace(day=1)
    row = (
        FeishuPersonalAttendanceRead.objects.filter(
            person_id=person_id,
            month=month_start,
            state=FeishuPersonalAttendanceRead.State.SUCCESS,
        )
        .order_by("-attempted_at", "-pk")
        .first()
    )
    if row is None:
        return None
    return _clocked_days(row.daily)


def person_all_clocked_days(person_id: int) -> dict[date, dict]:
    """汇总人员各月最新成功飞书打卡快照中的全部有效打卡日明细。"""
    rows = list(
        FeishuPersonalAttendanceRead.objects.filter(
            person_id=person_id,
            state=FeishuPersonalAttendanceRead.State.SUCCESS,
        ).order_by("month", "-attempted_at", "-pk")
    )
    if not rows:
        return {}
    seen_months: set[date] = set()
    clocked: dict[date, dict] = {}
    for row in rows:
        if row.month in seen_months:
            continue
        seen_months.add(row.month)
        daily = row.daily if isinstance(row.daily, list) else []
        for item in daily:
            if not isinstance(item, dict):
                continue
            day, hours, status = _is_clocked_in_entry(item)
            if day is not None:
                clocked[day] = {"hours": hours, "status": status, "read_id": row.pk}
    return clocked


@transaction.atomic
def save_attendance_result(
    person, month, *, result, failure_reason, read_mode, attempted_at, actor=None, request_key=""
):
    from modules.audit.services import record_business_operation

    # Lock the allocation even when the person has no previous read rows. Network
    # I/O has already finished, so unrelated HR writes do not wait for the source.
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            [f"personal-attendance:{person.pk}:{month.isoformat()}"],
        )
    if request_key:
        previous_result = FeishuPersonalAttendanceRead.objects.filter(
            request_key=request_key
        ).first()
        if previous_result:
            return previous_result
    previous = (
        FeishuPersonalAttendanceRead.objects.filter(person=person, month=month)
        .order_by("-version", "-pk")
        .first()
    )
    version = previous.version + 1 if previous else 1
    mapping = result.get("mapping") if isinstance(result, dict) else {}
    unmapped_empty = (
        result is not None
        and isinstance(mapping, dict)
        and mapping.get("duration_mode") == "UNMAPPED"
        and not result.get("total_hours")
        and not result.get("total_days")
    )
    effective_failure = failure_reason or ("attendance_duration_unmapped" if unmapped_empty else "")
    state = (
        FeishuPersonalAttendanceRead.State.SUCCESS
        if result is not None and not unmapped_empty
        else FeishuPersonalAttendanceRead.State.FAILED
    )
    row = FeishuPersonalAttendanceRead.objects.create(
        person=person,
        month=month,
        request_key=request_key,
        source_user_id=result["source_user_id"] if result else "",
        source_employee_type=result["source_employee_type"] if result else "",
        read_mode=read_mode,
        state=state,
        daily=result["daily"] if result else [],
        total_hours=result["total_hours"] or "" if result else "",
        total_days=result["total_days"] or "" if result else "",
        source_snapshot=result["source_snapshot"] if result else {},
        mapping=result["mapping"] if result else {},
        failure_reason=effective_failure,
        attempted_at=attempted_at,
        read_at=timezone.now() if state == FeishuPersonalAttendanceRead.State.SUCCESS else None,
        version=version,
    )
    record_business_operation(
        actor=actor,
        action="feishu_personal_attendance.refreshed",
        object_type="feishu_personal_attendance_read",
        object_id=row.pk,
        after={
            "person_id": person.pk,
            "month": month.isoformat(),
            "state": state,
            "version": version,
            "read_mode": read_mode,
            "failure_reason": row.failure_reason,
        },
    )
    if state == FeishuPersonalAttendanceRead.State.SUCCESS and person.pk:
        transaction.on_commit(lambda pid=person.pk: _trigger_output_attendance_reconciliation(pid))
    return row


def refresh_personal_attendance(actor, person_id, month, *, transport=None):
    if not can_refresh_personal_attendance(actor):
        raise PermissionDenied
    person = _person(actor, person_id)
    month = month.replace(day=1)
    current_month = timezone.localdate(timezone=BEIJING).replace(day=1)
    if month > current_month:
        raise HttpError(422, "只能同步本月或重读历史月份")
    if not enabled():
        raise HttpError(503, "飞书个人考勤来源尚未启用")
    attempted_at = timezone.now()
    result, error = fetch_attendance_result(person, month, transport=transport)
    # Permissions can change while the bounded source request is in flight.
    if not can_refresh_personal_attendance(actor):
        raise PermissionDenied
    _person(actor, person_id)
    save_attendance_result(
        person,
        month,
        result=result,
        failure_reason=error,
        read_mode="REREAD" if month < current_month else "MANUAL",
        attempted_at=attempted_at,
        actor=actor,
    )
    return {**_projection(person.pk, month), "can_refresh": True}


def refresh_personal_attendance_for_payroll(actor, person_id, month, *, transport=None):
    """供薪资双线考勤融合模块授权调用的职能线飞书考勤按月重读入口。"""
    from modules.hr.models import Person
    from modules.payroll.services import can_manage_attendance_fusion

    if not can_refresh_personal_attendance(actor) and not can_manage_attendance_fusion(actor):
        raise PermissionDenied
    person = get_object_or_404(Person, pk=person_id, person_type="INTERNAL")
    month = month.replace(day=1)
    current_month = timezone.localdate(timezone=BEIJING).replace(day=1)
    if month > current_month:
        raise HttpError(422, "只能同步本月或重读历史月份")
    if not enabled():
        raise HttpError(503, "飞书个人考勤来源尚未启用")
    attempted_at = timezone.now()
    result, error = fetch_attendance_result(person, month, transport=transport)
    if not can_refresh_personal_attendance(actor) and not can_manage_attendance_fusion(actor):
        raise PermissionDenied
    save_attendance_result(
        person,
        month,
        result=result,
        failure_reason=error,
        read_mode="REREAD" if month < current_month else "MANUAL",
        attempted_at=attempted_at,
        actor=actor,
    )
    return {**_projection(person.pk, month), "can_refresh": True}
