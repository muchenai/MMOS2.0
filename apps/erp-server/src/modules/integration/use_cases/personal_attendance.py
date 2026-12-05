"""Read and project one employee's real Feishu attendance result."""

import re
from calendar import monthrange
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from ..feishu.apps import business_app
from ..feishu.attendance_client import FeishuAttendanceClient
from ..feishu.oauth_client import FeishuError
from ..models import FeishuPersonalAttendanceRead, FeishuPersonMapping

BEIJING = ZoneInfo("Asia/Shanghai")
SOURCE = "FEISHU_PERSONAL_ATTENDANCE"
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
    return format(number.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP), "f")


def _raw_text(value):
    number = _decimal(value)
    if number is None:
        return None
    normalized = number.normalize()
    text = format(normalized, "f")
    return "0" if text in {"-0", "0.0"} else text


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


def _stats_duration(data):
    config = settings.FEISHU_PERSONAL_ATTENDANCE
    codes = set(config.get("duration_codes", [])) if isinstance(config, dict) else set()
    titles = set(config.get("duration_titles", [])) if isinstance(config, dict) else set()
    titles |= {"出勤时长", "实际出勤时长", "考勤时长", "工作时长"}
    found = []
    for user_data in data.get("user_datas", []) if isinstance(data, dict) else []:
        for item in user_data.get("datas", []) if isinstance(user_data, dict) else []:
            if not isinstance(item, dict):
                continue
            if item.get("code") in codes or item.get("title") in titles:
                duration = _duration(item.get("value"))
                if duration is not None:
                    found.append((duration, item.get("title") or item.get("code") or ""))
    if not found:
        return None, ""
    return found[0]


def _record(record):
    if not isinstance(record, dict):
        return None, None, {}, "NO_RECORD"
    check_in = record.get("check_in_record")
    check_out = record.get("check_out_record")
    check_in_at = _epoch(check_in.get("check_time")) if isinstance(check_in, dict) else None
    check_out_at = _epoch(check_out.get("check_time")) if isinstance(check_out, dict) else None
    hours = None
    if check_in_at and check_out_at and check_out_at >= check_in_at:
        hours = Decimal(str((check_out_at - check_in_at).total_seconds())) / Decimal("3600")
    values = {
        "check_in_at": check_in_at.isoformat() if check_in_at else None,
        "check_out_at": check_out_at.isoformat() if check_out_at else None,
        "check_in_result": record.get("check_in_result") or None,
        "check_out_result": record.get("check_out_result") or None,
        "hours": _text(hours),
    }
    status = record.get("check_in_result") or record.get("check_out_result") or "NO_RECORD"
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
        day_values = []
        for record in result.get("records", []) if isinstance(result, dict) else []:
            _, _, values, status = _record(record)
            if values:
                day_values.append((values, status))
        if day_values:
            chosen = day_values[-1]
            daily[day.isoformat()] = {
                "date": day.isoformat(),
                "status": chosen[1],
                "values": chosen[0],
            }
        safe_results.append(
            {
                "day": day.isoformat(),
                "group_id": result.get("group_id", ""),
                "shift_id": result.get("shift_id", ""),
                "record_count": len(result.get("records", []))
                if isinstance(result.get("records", []), list)
                else 0,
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
    if total_hours is None:
        values_hours = [_decimal(day.get("values", {}).get("hours")) for day in daily]
        if values_hours and all(value is not None for value in values_hours):
            total_hours = sum(values_hours, Decimal("0"))
            duration_mode = "TASK_SPAN"
        else:
            duration_mode = "UNMAPPED"
    else:
        duration_mode = "STATS"
    raw_days = (total_hours / Decimal("8")) if total_hours is not None else None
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
        },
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
    history = [
        {
            "read_at": row.read_at or row.attempted_at,
            "total_hours": row.total_hours or None,
            "total_days": row.total_days or None,
            "raw_total_hours": (
                row.mapping.get("raw_total_hours") if isinstance(row.mapping, dict) else None
            ),
            "raw_total_days": (
                row.mapping.get("raw_total_days") if isinstance(row.mapping, dict) else None
            ),
            "source": SOURCE,
            "read_mode": row.read_mode,
            "version": row.version,
            "state": row.state,
            "is_original_snapshot": row.pk == original,
            "failure_reason": row.failure_reason or None,
            "daily": row.daily if isinstance(row.daily, list) else [],
        }
        for row in rows
    ]
    if not success:
        return {
            "state": "FAILED",
            "month": month.strftime("%Y-%m"),
            "total_hours": None,
            "total_days": None,
            "raw_total_hours": None,
            "raw_total_days": None,
            "read_at": None,
            "daily": [],
            "history": history,
            "source": SOURCE,
            "failure_reason": latest.failure_reason or "attendance_source_unavailable",
            "last_attempt_at": latest.attempted_at,
            "last_success_at": None,
        }
    return {
        "state": "AVAILABLE",
        "month": month.strftime("%Y-%m"),
        "total_hours": success.total_hours or None,
        "total_days": success.total_days or None,
        "raw_total_hours": (
            success.mapping.get("raw_total_hours") if isinstance(success.mapping, dict) else None
        ),
        "raw_total_days": (
            success.mapping.get("raw_total_days") if isinstance(success.mapping, dict) else None
        ),
        "read_at": success.read_at,
        "daily": success.daily if isinstance(success.daily, list) else [],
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
    daily = row.daily if isinstance(row.daily, list) else []
    return {
        day
        for item in daily
        if isinstance(item, dict) and (day := _is_clocked_in_entry(item)[0]) is not None
    }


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
