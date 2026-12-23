"""MMOS 2.16.0 闭环三：4–8 日基线差异高亮、职能线考勤快照/离职补导/加班折算与双线自动融合。

核心业务约束（对齐交付文档 §6.3 / §6.4 / §6.5）：
- 严格 fail-closed 读取企业工作日历 `CompanyCalendarDay`，缺失日历显式报错并阻断封口；
- 职能线工作日出勤取飞书原值（迟到/早退/缺卡不二次扣减）；
  加班折算天数 = 飞书加班总时长(小时) ÷ 8（Decimal 高精度）；
- **加班先补缺勤**：`有效加班天数 = MAX(当月总出勤天数 - 应出勤天数, 0)`；
- 分类保留年假、调休、病假、事假、婚产丧假原始天数，绝不做带薪工资换算；
- **双线自动融合防错（只取金额、不取考勤）**：职能线人员若出现在 PM 出勤绩效表，
  强制剔除项目表出勤天数（唯一以飞书考勤为准），同时保留并合并项目表提成/绩效
  与额外发放金额，打标「跨线保留奖励」；
- 月中跨线人员依据闭环一 `PayrollLineSegment` 起止日分别保留项目线与职能线明细；
- 历史离职补导 Excel/CSV 解析严格按文本读取工号与身份证号，严禁科学计数法或浮点截断；
- 导出均记录不可变 `PayrollSensitiveAuditLog`（含 SHA256），公共日志仅记非敏元数据。
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from calendar import monthrange
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from zipfile import BadZipFile
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from modules.annotation.models import (
    AttendanceDuplicateReview,
    AttendanceMonthChange,
    AttendanceMonthEffective,
)
from modules.hr.models import Person
from modules.iam.services import attach_user_names
from modules.integration.models import (
    FeishuPersonalAttendanceRead,
)
from modules.integration.services import (
    approved_attendance_display_records,
    hr_approval_codes_snapshot,
    refresh_personal_attendance_for_payroll,
)
from modules.organization.services import (
    company_calendar_projection,
    sole_calendar_company_id,
)

from ..models import (
    PayrollAttendanceCycle,
    PayrollAttendanceFusionRow,
    PayrollAttendancePrecheckIssue,
    PayrollFunctionalAttendanceImport,
    PayrollFunctionalAttendanceOverride,
    PayrollLineSegment,
    PayrollPersonIdentity,
    PayrollPersonProfile,
)
from .attendance_precheck import (
    _active_assignments_map,
    _clean_text,
    _dept_pos_from_assignment,
    checked_pm_rows_for_seal,
    parse_month_start,
)
from .close_crypto import fingerprint
from .payroll_access import (
    PERM_MANAGE_ATTENDANCE_FUSION,
    PERM_VIEW_ATTENDANCE_FUSION,
    has_payroll_permission,
    require_payroll_permission,
)
from .payroll_audit import record_payroll_sensitive_audit
from .payroll_identity import id_number_digest_for_lookup

SHANGHAI = ZoneInfo("Asia/Shanghai")
HOURS_PER_WORKDAY = Decimal("8")
ZERO = Decimal("0")

_DIFF_FIELDS = (
    ("attendance_days", "出勤总天数", True),
    ("performance_amount", "提成/绩效金额", True),
    ("extra_amount", "其他额外发放金额", True),
    ("employee_type", "员工类型", False),
    ("remarks", "备注", False),
)

_LEAVE_CATEGORIES = (
    ("annual", ("年假", "带薪年假")),
    ("comp_off", ("调休", "补休")),
    ("sick", ("病假", "医疗期")),
    ("personal", ("事假",)),
    ("statutory", ("婚假", "产假", "陪产假", "丧假", "育儿假", "产检假", "哺乳假", "计划生育")),
)


def _month_bounds(month_start: date) -> tuple[date, date]:
    last_day = monthrange(month_start.year, month_start.month)[1]
    return month_start, date(month_start.year, month_start.month, last_day)


def _dec(value, default: Decimal = ZERO) -> Decimal:
    if value is None or value == "" or isinstance(value, bool):
        return default
    try:
        d = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError):
        return default
    return d if d.is_finite() else default


def _q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _q3(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def _q4(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _fmt(value: Decimal, places: int = 2) -> str:
    q = Decimal("10") ** (-places)
    return format(value.quantize(q, rounding=ROUND_HALF_UP), "f")


def _csv_safe(value: str) -> str:
    text = value or ""
    if text and text[0] in ("=", "+", "-", "@"):
        return "\t" + text
    return text


def _csv_excel_text(value: str) -> str:
    text = value or ""
    return ("\t" + text) if text else ""


def _cell_as_strict_text(value) -> str:
    """严格按文本读取 Excel 单元格，严禁科学计数法或浮点尾数截断。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return format(Decimal(str(value)), "f").rstrip("0").rstrip(".")
    return str(value).strip()


def _resolve_required_work_days(month_start: date) -> tuple[Decimal | None, list[str]]:
    """严格 fail-closed 读取企业工作日历当月应出勤天数。"""
    company_id = sole_calendar_company_id()
    m_start, m_end = _month_bounds(month_start)
    if company_id is None:
        all_days = [
            date(month_start.year, month_start.month, d).isoformat()
            for d in range(1, m_end.day + 1)
        ]
        return None, all_days
    proj = company_calendar_projection(company_id, m_start, m_end)
    missing = [d.isoformat() for d in proj["missing_days"]]
    if missing:
        return None, missing
    work_days = sum(1 for is_work in proj["days"].values() if is_work)
    return Decimal(work_days), []


def _snapshot_pm_effective_rows(
    month_start: date, rows: Iterable[AttendanceMonthEffective] | None = None
) -> dict[str, dict]:
    """构建当月有效 PM 出勤快照字典（只取 attendance_days，严禁读取 wage_days）。"""
    if rows is None:
        rows = (
            AttendanceMonthEffective.objects.filter(month__month=month_start, is_removed=False)
            .select_related("month__owner_pm", "project", "department", "person", "row")
            .order_by("month_id", "project_id", "department_id", "person_id")
        )
    snapshot: dict[str, dict] = {}
    for eff in rows:
        vals = eff.values if isinstance(eff.values, dict) else {}
        key = (
            f"{eff.month.owner_pm_id}:{eff.project_id or 0}"
            f":{eff.department_id or 0}:{eff.person_id}"
        )
        att = _dec(vals.get("attendance_days"), ZERO)
        perf = _dec(vals.get("performance_amount"), ZERO)
        extra = _dec(vals.get("extra_amount"), ZERO)
        snapshot[key] = {
            "key": key,
            "owner_pm_id": eff.month.owner_pm_id,
            "owner_pm_name": (eff.month.owner_pm.name or "") if eff.month.owner_pm_id else "",
            "project_id": eff.project_id,
            "department_id": eff.department_id,
            "project_code": (eff.project.project_code or "")
            if eff.project_id and eff.project
            else "",
            "project_name": (
                (eff.project.project_name or "")
                if eff.project_id and eff.project
                else (
                    (eff.department.organization_name or "")
                    if eff.department_id and eff.department
                    else ""
                )
            ),
            "person_id": eff.person_id,
            "employee_no": (eff.person.employee_no or "") if eff.person_id else "",
            "person_name": (eff.person.name or "") if eff.person_id else "",
            "employment_status": (eff.person.employment_status or "") if eff.person_id else "",
            "employee_type": _clean_text(vals.get("employee_type")),
            "attendance_days": format(_q3(att), "f"),
            "performance_amount": format(_q2(perf), "f"),
            "extra_amount": format(_q2(extra), "f"),
            "remarks": _clean_text(vals.get("remarks")),
            "effective_id": eff.pk,
            "effective_version": eff.version,
        }
    return snapshot


def _compute_baseline_diff(baseline: dict[str, dict], current: dict[str, dict]) -> dict:
    """将当前有效 PM 出勤与 4 日初检基线逐行逐格比对，输出新增/删除/变动单元格明细。"""
    base_map = baseline if isinstance(baseline, dict) else {}
    all_keys = sorted(set(base_map.keys()) | set(current.keys()))
    rows: list[dict] = []
    added = removed = modified = unchanged = 0

    for key in all_keys:
        b = base_map.get(key)
        c = current.get(key)
        if b is None and c is not None:
            added += 1
            rows.append(
                {
                    "key": key,
                    "diff_status": "ADDED",
                    "owner_pm_name": c.get("owner_pm_name") or "",
                    "project_code": c.get("project_code") or "",
                    "project_name": c.get("project_name") or "",
                    "person_id": c["person_id"],
                    "employee_no": c.get("employee_no") or "",
                    "person_name": c.get("person_name") or "",
                    "baseline": None,
                    "current": c,
                    "changed_fields": [
                        {
                            "field": field,
                            "label": label,
                            "before": None,
                            "after": c.get(field) or "",
                        }
                        for field, label, _ in _DIFF_FIELDS
                        if c.get(field) not in (None, "", "0.00", "0.000")
                    ],
                }
            )
        elif b is not None and c is None:
            removed += 1
            rows.append(
                {
                    "key": key,
                    "diff_status": "REMOVED",
                    "owner_pm_name": b.get("owner_pm_name") or "",
                    "project_code": b.get("project_code") or "",
                    "project_name": b.get("project_name") or "",
                    "person_id": b["person_id"],
                    "employee_no": b.get("employee_no") or "",
                    "person_name": b.get("person_name") or "",
                    "baseline": b,
                    "current": None,
                    "changed_fields": [
                        {
                            "field": field,
                            "label": label,
                            "before": b.get(field) or "",
                            "after": None,
                        }
                        for field, label, _ in _DIFF_FIELDS
                        if b.get(field) not in (None, "", "0.00", "0.000")
                    ],
                }
            )
        elif b is not None and c is not None:
            changed_fields = []
            for field, label, is_numeric in _DIFF_FIELDS:
                bv = b.get(field)
                cv = c.get(field)
                if is_numeric:
                    same = _dec(bv, ZERO) == _dec(cv, ZERO)
                else:
                    same = _clean_text(bv) == _clean_text(cv)
                if not same:
                    changed_fields.append(
                        {
                            "field": field,
                            "label": label,
                            "before": str(bv or ""),
                            "after": str(cv or ""),
                        }
                    )
            if changed_fields:
                modified += 1
                diff_status = "MODIFIED"
            else:
                unchanged += 1
                diff_status = "UNCHANGED"
            rows.append(
                {
                    "key": key,
                    "diff_status": diff_status,
                    "owner_pm_name": c.get("owner_pm_name") or "",
                    "project_code": c.get("project_code") or "",
                    "project_name": c.get("project_name") or "",
                    "person_id": c["person_id"],
                    "employee_no": c.get("employee_no") or "",
                    "person_name": c.get("person_name") or "",
                    "baseline": b,
                    "current": c,
                    "changed_fields": changed_fields,
                }
            )

    # 变动行（ADDED / REMOVED / MODIFIED）排在前面便于人事核对台直接聚焦
    priority = {"ADDED": 0, "MODIFIED": 1, "REMOVED": 2, "UNCHANGED": 3}
    rows.sort(
        key=lambda item: (priority.get(item["diff_status"], 9), item["employee_no"], item["key"])
    )
    return {
        "added_count": added,
        "removed_count": removed,
        "modified_count": modified,
        "unchanged_count": unchanged,
        "total_count": len(rows),
        "items": rows,
    }


def _parse_iso_date(value) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return (
            timezone.localtime(value, SHANGHAI).date() if timezone.is_aware(value) else value.date()
        )
    text = _clean_text(value)
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return timezone.localtime(dt, SHANGHAI).date() if timezone.is_aware(dt) else dt.date()
    except ValueError:
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d"):
            try:
                return datetime.strptime(text[:10], fmt).date()
            except ValueError:
                continue
        return None


def _approved_overtime_by_day(
    fields: dict, hours: Decimal, month_start: date, month_end: date
) -> dict[str, str] | None:
    """只有核准起止时刻完整、整段时长与审批值相等，才可按北京时间精确截取。"""
    if _clean_text(fields.get("duration_unit")).upper() not in {
        "HOUR",
        "HOURS",
        "H",
        "小时",
        "MINUTE",
        "MINUTES",
        "MIN",
        "分钟",
    }:
        return None
    try:
        start = datetime.fromisoformat(fields["start_at"])
        end = datetime.fromisoformat(fields["end_at"])
    except (KeyError, TypeError, ValueError):
        return None
    if timezone.is_naive(start) or timezone.is_naive(end):
        return None
    start, end = start.astimezone(SHANGHAI), end.astimezone(SHANGHAI)

    def elapsed_hours(until: datetime) -> Decimal:
        return Decimal((until - start) // timedelta(microseconds=1)) / Decimal("3600000000")

    if elapsed_hours(end) != hours:
        # 只有日期、扣过休息时间或只有明细条数时，无法判定时长落在哪一天。
        return None

    # 用累计时长的差分配三位小数的尾差，逐日和跨月汇总都与原单一致。
    daily = {}
    day = max(start.date(), month_start)
    while day <= min(end.date(), month_end):
        midnight = datetime.combine(day, time.min, SHANGHAI)
        before = elapsed_hours(max(midnight, start))
        after = elapsed_hours(min(midnight + timedelta(days=1), end))
        portion = _q3(after) - _q3(before)
        if portion > ZERO:
            daily[day.isoformat()] = format(portion, "f")
        day += timedelta(days=1)
    return daily


def _classify_leave_category(leave_type: str) -> str:
    text = _clean_text(leave_type)
    for cat, keywords in _LEAVE_CATEGORIES:
        if any(kw in text for kw in keywords):
            return cat
    return "other"


def _duration_to_hours(duration_val, unit_val: str) -> Decimal:
    num = _dec(duration_val, ZERO)
    if num <= ZERO:
        return ZERO
    unit = _clean_text(unit_val).upper()
    if "DAY" in unit or "天" in unit:
        return num * HOURS_PER_WORKDAY
    if "MIN" in unit or "分" in unit:
        return num / Decimal("60")
    return num


def _duration_to_days(duration_val, unit_val: str) -> Decimal:
    num = _dec(duration_val, ZERO)
    if num <= ZERO:
        return ZERO
    unit = _clean_text(unit_val).upper()
    if "HOUR" in unit or "时" in unit or unit == "H":
        return num / HOURS_PER_WORKDAY
    if "MIN" in unit or "分" in unit:
        return num / (HOURS_PER_WORKDAY * Decimal("60"))
    return num


def _cross_month_annual_evidence(first, last, days, unit, calendars):
    """仅当整日审批恰好覆盖区间全部企业工作日时，分月才无需猜测半天归属。"""
    if first.strftime("%Y-%m") == last.strftime("%Y-%m") or not 0 < (last - first).days <= 366:
        return {}
    if (
        str(unit).strip().upper() not in {"DAY", "DAYS", "D", "天", "工作日"}
        or days != days.to_integral_value()
    ):
        return {}
    key = (first, last)
    if key not in calendars:
        company = sole_calendar_company_id()
        projection = company_calendar_projection(company, first, last) if company else None
        if projection and not projection["missing_days"]:
            work = [d.isoformat() for d, w in projection["days"].items() if w]
            digest = hashlib.sha256(
                json.dumps(projection["versions"], separators=(",", ":")).encode()
            ).hexdigest()
            calendars[key] = (work, digest)
        else:
            calendars[key] = ([], "")
    work, digest = calendars[key]
    if not digest or not work or days != len(work):
        return {}
    return {"paid_workdates": work, "work_calendar_digest": digest}


def leave_coverage_digest(month, approval_code, person_id, leaves):
    """经办从完整对账清单独立计算同一摘要。仅绑定计薪所需的审批事实。"""
    fields = ("instance_code", "category", "start_date", "end_date", "days")
    facts = sorted(tuple(item[k] for k in fields) for item in leaves)
    return fingerprint(
        ["feishu-leave-v1", month.strftime("%Y-%m"), approval_code, person_id, facts]
    )


def _leave_coverage(month, approval_code):
    period = month.strftime("%Y-%m")
    config = getattr(settings, "PAYROLL_CLOSE_CONFIG", {})
    periods = config.get("periods") if isinstance(config, dict) else None
    policy = periods.get(period) if isinstance(periods, dict) else None
    proof = policy.get("feishu_leave_coverage") if isinstance(policy, dict) else None
    if (
        approval_code
        and isinstance(proof, dict)
        and proof.get("state") == "CONFIRMED"
        and proof.get("salary_month") == period
        and proof.get("approval_code") == approval_code
        and type(proof.get("version")) is int
        and 0 < proof["version"] < 2**31
        and isinstance(proof.get("source_ref"), str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", proof["source_ref"])
        and isinstance(proof.get("people"), dict)
    ):
        return proof
    return {}


def leave_coverage_for_month(month):
    code = hr_approval_codes_snapshot().get("LEAVE", "")
    return _leave_coverage(month, code)


def verified_leave_coverage(month, proof, pid, leaves):
    expected = proof.get("people", {}).get(str(pid))
    if not expected or not isinstance(leaves, list):
        return None
    try:
        digest = leave_coverage_digest(month, proof["approval_code"], pid, leaves)
    except (KeyError, TypeError, ValueError):
        return None
    if digest != expected:
        return None
    return {k: proof[k] for k in ("salary_month", "approval_code", "source_ref", "version")} | {
        "digest": digest
    }


def _valid_supplemented_leaves(month, raw_records, prior_records):
    if not isinstance(raw_records, list) or len(raw_records) > 256:
        return None
    prior_facts = {}
    for item in prior_records or ():
        if not isinstance(item, dict) or not item.get("instance_code"):
            return None
        prior_facts[item["instance_code"]] = tuple(
            item.get(k) for k in ("instance_code", "category", "start_date", "end_date", "days")
        )
    calendars = {}
    seen = set()
    normalized = []
    annual_total = ZERO
    for item in raw_records:
        if not isinstance(item, dict):
            return None
        code = item.get("instance_code")
        cat = item.get("category")
        if (
            not isinstance(code, str)
            or not code.strip()
            or code in seen
            or cat not in {"annual", "comp_off", "sick", "personal", "statutory", "other"}
        ):
            return None
        try:
            first = date.fromisoformat(item["start_date"])
            last = date.fromisoformat(item["end_date"])
            if isinstance(item.get("days"), bool) or not isinstance(
                item.get("days"), (str, int, Decimal)
            ):
                return None
            days = Decimal(str(item["days"]))
        except (KeyError, TypeError, ValueError, ArithmeticError):
            return None
        if not days.is_finite() or days <= 0 or first > last or days > (last - first).days + 1:
            return None
        m_end = _month_bounds(month)[1]
        if last < month or first > m_end:
            return None
        entry = {
            "instance_code": code,
            "category": cat,
            "start_date": first.isoformat(),
            "end_date": last.isoformat(),
            "days": format(_q3(days), "f"),
        }
        if cat == "annual":
            annual_total += _q3(days)
            if first < month or last > m_end:
                cross = _cross_month_annual_evidence(first, last, _q3(days), "DAY", calendars)
                if not cross:
                    return None
                if "paid_workdates" in item and (
                    item.get("paid_workdates") != cross["paid_workdates"]
                    or item.get("work_calendar_digest") != cross["work_calendar_digest"]
                ):
                    return None
                entry.update(cross)
        seen.add(code)
        normalized.append(entry)
    fact_keys = ("instance_code", "category", "start_date", "end_date", "days")
    present_facts = {x["instance_code"]: tuple(x[k] for k in fact_keys) for x in normalized}
    for code, fact in prior_facts.items():
        if present_facts.get(code) != fact:
            return None
    return normalized, annual_total


def sealed_leave_coverage(row, month, supplement, *, cycle_version=None):
    details = row.feishu_details_json
    if row.functional_source == "RESIGNED_EXCEL_IMPORT" or not isinstance(details, dict):
        return None
    records = details.get("leaves")
    saved = details.get("leave_coverage")
    if (
        details.get("annual_leave_observed") is True
        and isinstance(saved, dict)
        and saved.get("salary_month") == month.strftime("%Y-%m")
        and isinstance(saved.get("approval_code"), str)
        and saved["approval_code"]
        and isinstance(saved.get("source_ref"), str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", saved["source_ref"])
        and type(saved.get("version")) is int
        and 0 < saved["version"] < 2**31
    ):
        result = verified_leave_coverage(
            month,
            {**saved, "people": {str(row.person_id): saved.get("digest")}},
            row.person_id,
            records,
        )
        if result:
            return result
    direct = verified_leave_coverage(month, supplement, row.person_id, records)
    if direct:
        return direct
    if (
        details.get("annual_leave_observed") is True
        or not isinstance(supplement, dict)
        or str(row.person_id) not in (supplement.get("people") or {})
    ):
        return None
    c_ver = cycle_version
    if c_ver is None:
        if "cycle" in row._state.fields_cache:
            c_ver = row.cycle.version
        elif row.cycle_id:
            c_ver = (
                PayrollAttendanceCycle.objects.filter(pk=row.cycle_id)
                .values_list("version", flat=True)
                .first()
            )
    if (
        type(supplement.get("cycle_id")) is not int
        or supplement.get("cycle_id") != row.cycle_id
        or type(supplement.get("cycle_version")) is not int
        or supplement.get("cycle_version") != c_ver
    ):
        return None
    raw_map = supplement.get("records")
    if isinstance(raw_map, dict) and str(row.person_id) in raw_map:
        candidate_records = raw_map[str(row.person_id)]
    else:
        _, by_pid = _collect_approved_overtime_and_leaves(
            month, [row.person_id], codes={"LEAVE": supplement.get("approval_code", "")}
        )
        candidate_records = by_pid.get(row.person_id, [])
    checked = _valid_supplemented_leaves(month, candidate_records, records)
    if not checked:
        return None
    supp_leaves, annual_total = checked
    verified = verified_leave_coverage(month, supplement, row.person_id, supp_leaves)
    if not verified:
        return None
    return {**verified, "leaves": supp_leaves, "annual_total": annual_total}


def verified_leaves_before_seal(month, pids):
    codes = hr_approval_codes_snapshot()
    proof = _leave_coverage(month, codes.get("LEAVE", ""))
    selected = [pid for pid in pids if str(pid) in proof.get("people", {})]
    _, leaves = _collect_approved_overtime_and_leaves(month, selected, codes=codes)
    result = {}
    for pid in selected:
        records = leaves.get(pid, [])
        coverage = verified_leave_coverage(month, proof, pid, records)
        if coverage:
            result[pid] = records, coverage
    return result


def observed_import_annual(days, raw_snapshot):
    """早期补导把缺列落为零，只有正数或明确核过的零才可供薪资使用。"""
    value = _dec(days, None)
    if value is not None and (
        value > 0
        or value == 0
        and isinstance(raw_snapshot, dict)
        and raw_snapshot.get("annual_leave_observed") is True
    ):
        return value
    return None


def _collect_approved_overtime_and_leaves(
    month_start: date, person_ids: list[int], *, codes=None
) -> tuple[dict[int, list[dict]], dict[int, list[dict]]]:
    """按月汇总飞书已审批通过的加班审批（小时）与请假审批（原始天数分类）。"""
    if not person_ids:
        return {}, {}
    m_start, m_end = _month_bounds(month_start)
    codes = hr_approval_codes_snapshot() if codes is None else codes
    ot_code = codes.get("OVERTIME", "")
    leave_code = codes.get("LEAVE", "")
    target_codes = [c for c in (ot_code, leave_code) if c]
    if not target_codes:
        return {}, {}

    metas = approved_attendance_display_records(
        person_ids=person_ids,
        approval_codes=target_codes,
    )

    overtimes: dict[int, list[dict]] = defaultdict(list)
    leaves: dict[int, list[dict]] = defaultdict(list)
    calendars = {}

    for meta in metas:
        ev = meta.source_event
        if ev is None or (ev.approval_status or "").upper() != "APPROVED":
            continue
        pid = meta.person_mapping.person_id if meta.person_mapping_id else None
        if not pid:
            continue
        fields = meta.outing_fields if isinstance(meta.outing_fields, dict) else {}
        if _clean_text(fields.get("feishu_status")).upper() == "REVERTED":
            continue
        start_day = _parse_iso_date(fields.get("start_at")) or (
            timezone.localtime(meta.effective_at, SHANGHAI).date()
            if meta.effective_at
            else (timezone.localtime(ev.occurred_at, SHANGHAI).date() if ev.occurred_at else None)
        )
        end_day = _parse_iso_date(fields.get("end_at")) or start_day
        if start_day is None:
            continue
        if end_day < m_start or start_day > m_end:
            continue

        if meta.approval_code == ot_code:
            hours = _duration_to_hours(
                fields.get("duration"), _clean_text(fields.get("duration_unit"))
            )
            if hours > ZERO or start_day != end_day:
                allocation = {}
                if start_day != end_day:
                    cross_month = start_day < m_start or end_day > m_end
                    daily = (
                        _approved_overtime_by_day(fields, hours, m_start, m_end)
                        if hours > ZERO
                        else None
                    )
                    allocation = {
                        "approved_hours": format(_q3(hours), "f"),
                        "allocation_pending": cross_month and daily is None,
                    }
                    if daily is not None or cross_month:
                        allocation["hours_by_date"] = daily or {}
                        hours = sum((Decimal(value) for value in (daily or {}).values()), ZERO)
                overtimes[pid].append(
                    {
                        "instance_code": meta.instance_code,
                        "serial_number": meta.serial_number or "",
                        "start_date": start_day.isoformat(),
                        "end_date": end_day.isoformat(),
                        "hours": format(_q3(hours), "f"),
                        **allocation,
                        "overtime_type": _clean_text(fields.get("overtime_type")),
                        "reason": _clean_text(fields.get("reason"))[:200],
                    }
                )
        elif meta.approval_code == leave_code:
            ltype = _clean_text(fields.get("leave_type"))
            days = _duration_to_days(
                fields.get("duration"), _clean_text(fields.get("duration_unit"))
            )
            if days > ZERO:
                leaves[pid].append(
                    {
                        "instance_code": meta.instance_code,
                        "serial_number": meta.serial_number or "",
                        "leave_type": ltype,
                        "category": _classify_leave_category(ltype),
                        "start_date": start_day.isoformat(),
                        "end_date": end_day.isoformat(),
                        "days": format(_q3(days), "f"),
                        **(
                            _cross_month_annual_evidence(
                                start_day, end_day, days, fields.get("duration_unit"), calendars
                            )
                            if _classify_leave_category(ltype) == "annual"
                            and _parse_iso_date(fields.get("start_at")) == start_day
                            and _parse_iso_date(fields.get("end_at")) == end_day
                            else {}
                        ),
                    }
                )

    return overtimes, leaves


def _latest_feishu_attendance_reads(
    month_start: date, person_ids: list[int]
) -> dict[int, FeishuPersonalAttendanceRead]:
    if not person_ids:
        return {}
    reads = FeishuPersonalAttendanceRead.objects.filter(
        person_id__in=person_ids,
        month=month_start,
        state=FeishuPersonalAttendanceRead.State.SUCCESS,
    ).order_by("person_id", "-read_at", "-attempted_at", "-pk")
    latest: dict[int, FeishuPersonalAttendanceRead] = {}
    for row in reads:
        latest.setdefault(row.person_id, row)
    return latest


_NON_ATTENDANCE_STATUSES = frozenset(
    {
        "",
        "no_record",
        "absent",
        "旷工",
        "offduty",
        "off_duty",
        "noneedcheck",
        "no_need_check",
        "免打卡",
        "rest",
        "休息",
        "holiday",
        "节假日",
        "off",
        "offday",
    }
)
_MID_MONTH_NON_WORKDAY_STATUSES = _NON_ATTENDANCE_STATUSES | frozenset({"leave", "请假"})


def _extract_feishu_workday_and_daily(
    read_obj: FeishuPersonalAttendanceRead | None,
    *,
    date_from: date | None = None,
    date_to: date | None = None,
) -> tuple[Decimal, Decimal, list[dict]]:
    """提取飞书原值工作日出勤天数与打卡明细。

    统一 52102/52107 与每日 8h 封顶，迟到/早退/缺卡不二次扣减。
    """
    if read_obj is None:
        return ZERO, ZERO, []
    from modules.integration import services as integration_services

    resolved = integration_services.resolve_feishu_attendance_snapshot(read_obj)
    snap = read_obj.source_snapshot if isinstance(read_obj.source_snapshot, dict) else {}
    resolved_summary = resolved.get("summary")
    summary = (
        resolved_summary
        if isinstance(resolved_summary, dict) and resolved_summary
        else (snap.get("summary") if isinstance(snap.get("summary"), dict) else {})
    )
    daily_list = resolved.get("daily") if isinstance(resolved.get("daily"), list) else []

    # 整月口径优先取飞书统计汇总原值 actual_days（含 52102 恢复）/ total_days（迟到早退缺卡不扣减）
    if date_from is None and date_to is None:
        actual = _dec(summary.get("actual_days"), None)
        if actual is None:
            actual = _dec(resolved.get("total_days"), None)
        if actual is None:
            actual = _dec(read_obj.total_days, None)
        if actual is None and daily_list:
            # 兜底按每日存在有效考勤记录计 1 天（排除免打卡/休息日/旷工，迟到早退缺卡不扣减）
            actual = Decimal(
                sum(
                    1
                    for d in daily_list
                    if isinstance(d, dict)
                    and _clean_text(d.get("status")).casefold() not in _NON_ATTENDANCE_STATUSES
                )
            )
        ot_summary_hours = _dec(summary.get("overtime_hours"), ZERO)
        return actual or ZERO, ot_summary_hours, daily_list

    # 月中跨线分段口径：按日期区间精确截取飞书每日打卡明细（已统一 8h 封顶，严格排除免打卡休息日）
    filtered_daily = []
    work_days = ZERO
    for d in daily_list:
        if not isinstance(d, dict):
            continue
        day_val = _parse_iso_date(d.get("date") or d.get("day"))
        if day_val is None:
            continue
        if (date_from and day_val < date_from) or (date_to and day_val > date_to):
            continue
        filtered_daily.append(d)
        status_norm = _clean_text(d.get("status")).casefold()
        if status_norm not in _MID_MONTH_NON_WORKDAY_STATUSES:
            work_days += Decimal("1")
    return work_days, ZERO, filtered_daily


def _segments_for_month(
    profile: PayrollPersonProfile | None,
    month_start: date,
    month_end: date,
    segments: list[PayrollLineSegment],
) -> list[dict]:
    """解析员工当月的薪资线路分段（支持月中跨线按生效起止日切分）。"""
    clipped: list[dict] = []
    for seg in segments:
        s_from = max(seg.effective_from, month_start)
        s_to = min(seg.effective_to or month_end, month_end)
        if s_to < s_from:
            continue
        if clipped and clipped[-1]["salary_line"] == seg.salary_line:
            clipped[-1]["effective_to"] = s_to.isoformat()
        else:
            clipped.append(
                {
                    "salary_line": seg.salary_line,
                    "effective_from": s_from.isoformat(),
                    "effective_to": s_to.isoformat(),
                }
            )
    return clipped or [
        {
            "salary_line": profile.salary_line
            if profile
            else PayrollPersonProfile.SalaryLine.PROJECT,
            "effective_from": month_start.isoformat(),
            "effective_to": month_end.isoformat(),
        }
    ]


def _serialize_cycle_summary(
    cycle: PayrollAttendanceCycle | None,
    month_start: date,
    required_days: Decimal | None,
    missing_days: list[str],
    actor,
) -> dict:
    pending_late_count = AttendanceMonthChange.objects.filter(
        month__month=month_start,
        late=True,
        status="PENDING_REVIEW",
    ).count()
    latest_push = (
        cycle.push_logs.order_by("-created_at", "-pk").first() if cycle is not None else None
    )
    latest_import = (
        cycle.functional_imports.order_by("-created_at", "-pk").first()
        if cycle is not None
        else None
    )
    return {
        "month": month_start.strftime("%Y-%m"),
        "cycle_id": cycle.pk if cycle else None,
        "status": cycle.status if cycle else PayrollAttendanceCycle.Status.COLLECTING,
        "version": cycle.version if cycle else 0,
        "required_work_days": _fmt(required_days, 2) if required_days is not None else None,
        "calendar_ready": len(missing_days) == 0 and required_days is not None,
        "calendar_missing_days": missing_days,
        "last_precheck_at": (
            cycle.last_precheck_at.isoformat() if cycle and cycle.last_precheck_at else None
        ),
        "blocking_issue_count": cycle.blocking_issue_count if cycle else 0,
        "warning_issue_count": cycle.warning_issue_count if cycle else 0,
        "baseline_frozen_at": (
            cycle.baseline_frozen_at.isoformat() if cycle and cycle.baseline_frozen_at else None
        ),
        "baseline_mode": (cycle.baseline_mode or "") if cycle else "",
        "pending_late_review_count": pending_late_count,
        "sealed_at": cycle.sealed_at.isoformat() if cycle and cycle.sealed_at else None,
        "fusion_generated_at": (
            cycle.fusion_generated_at.isoformat() if cycle and cycle.fusion_generated_at else None
        ),
        "fusion_row_count": cycle.fusion_row_count if cycle else 0,
        "latest_push": (
            {
                "id": latest_push.pk,
                "push_kind": latest_push.push_kind,
                "target_role_name": latest_push.target_role_name,
                "recipient_count": latest_push.recipient_count,
                "issue_count": latest_push.issue_count,
                "status": latest_push.status,
                "failure_reason": latest_push.failure_reason or "",
                "created_at": latest_push.created_at.isoformat(),
            }
            if latest_push
            else None
        ),
        "latest_functional_import": (
            {
                "id": latest_import.pk,
                "source_kind": latest_import.source_kind,
                "filename": latest_import.filename or "",
                "row_count": latest_import.row_count,
                "matched_count": latest_import.matched_count,
                "error_count": latest_import.error_count,
                "version": latest_import.version,
                "created_at": latest_import.created_at.isoformat(),
            }
            if latest_import
            else None
        ),
        "can_manage": has_payroll_permission(actor, PERM_MANAGE_ATTENDANCE_FUSION),
    }


def attendance_fusion_overview(actor, *, month: str | date) -> dict:
    """双线考勤预检与融合工作台总览。"""
    require_payroll_permission(actor, PERM_VIEW_ATTENDANCE_FUSION)
    month_start = parse_month_start(month)
    cycle = PayrollAttendanceCycle.objects.filter(month=month_start).first()
    required_days, missing_days = _resolve_required_work_days(month_start)
    return _serialize_cycle_summary(cycle, month_start, required_days, missing_days, actor)


@transaction.atomic
def freeze_attendance_baseline(
    actor,
    *,
    month: str | date,
    mode: str = "MANUAL",
    note: str = "",
) -> dict:
    """冻结 4 日初检基线快照，供 4–8 日 PM 在线更正与核对台变动行/单元格对比高亮。"""
    user = require_payroll_permission(actor, PERM_MANAGE_ATTENDANCE_FUSION)
    month_start = parse_month_start(month)
    cycle, _ = PayrollAttendanceCycle.objects.select_for_update().get_or_create(month=month_start)
    if cycle.status == PayrollAttendanceCycle.Status.SEALED:
        raise HttpError(409, "当月双线考勤已封口，不可重新冻结初检基线")

    snapshot = _snapshot_pm_effective_rows(month_start)
    cycle.baseline_snapshot = snapshot
    cycle.baseline_frozen_at = timezone.now()
    cycle.baseline_frozen_by = user
    cycle.baseline_mode = "AUTO" if (mode or "").upper() == "AUTO" else "MANUAL"
    if cycle.blocking_issue_count == 0:
        cycle.status = PayrollAttendanceCycle.Status.CONFIRMING
    cycle.version += 1
    cycle.save()

    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_attendance_cycle.baseline_frozen",
        object_type="payroll_attendance_cycle",
        object_id=cycle.pk,
        reason=(note or f"冻结 {month_start.strftime('%Y-%m')} 4 日初检基线快照")[:500],
        detail={
            "month": month_start.strftime("%Y-%m"),
            "baseline_mode": cycle.baseline_mode,
            "row_count": len(snapshot),
        },
        public_action="payroll_attendance_cycle.baseline_frozen",
        public_object_type="payroll_attendance_cycle",
        public_after={
            "month": month_start.strftime("%Y-%m"),
            "status": cycle.status,
            "version": cycle.version,
            "row_count": len(snapshot),
        },
    )
    return attendance_baseline_diff(user, month=month_start)


def attendance_baseline_diff(actor, *, month: str | date, only_changed: bool = False) -> dict:
    """4–8 日人事核对台：基于初检基线快照高亮新增、删除与数值变动单元格，并附逾期审批待办。"""
    require_payroll_permission(actor, PERM_VIEW_ATTENDANCE_FUSION)
    month_start = parse_month_start(month)
    cycle = PayrollAttendanceCycle.objects.filter(month=month_start).first()
    current = _snapshot_pm_effective_rows(month_start)
    baseline = (
        cycle.baseline_snapshot if cycle and isinstance(cycle.baseline_snapshot, dict) else {}
    )
    diff = (
        _compute_baseline_diff(baseline, current)
        if cycle and cycle.baseline_frozen_at
        else {
            "added_count": 0,
            "removed_count": 0,
            "modified_count": 0,
            "unchanged_count": len(current),
            "total_count": len(current),
            "items": [
                {
                    "key": key,
                    "diff_status": "UNCHANGED",
                    "owner_pm_name": row.get("owner_pm_name") or "",
                    "project_code": row.get("project_code") or "",
                    "project_name": row.get("project_name") or "",
                    "person_id": row["person_id"],
                    "employee_no": row.get("employee_no") or "",
                    "person_name": row.get("person_name") or "",
                    "baseline": None,
                    "current": row,
                    "changed_fields": [],
                }
                for key, row in sorted(current.items())
            ],
        }
    )
    items = (
        [item for item in diff["items"] if item["diff_status"] != "UNCHANGED"]
        if only_changed
        else diff["items"]
    )
    pending_changes = list(
        AttendanceMonthChange.objects.filter(
            month__month=month_start,
            late=True,
            status="PENDING_REVIEW",
        )
        .select_related("month__owner_pm", "actor")
        .order_by("-submitted_at", "-pk")
    )
    return {
        "month": month_start.strftime("%Y-%m"),
        "baseline_frozen": bool(cycle and cycle.baseline_frozen_at),
        "baseline_frozen_at": (
            cycle.baseline_frozen_at.isoformat() if cycle and cycle.baseline_frozen_at else None
        ),
        "added_count": diff["added_count"],
        "removed_count": diff["removed_count"],
        "modified_count": diff["modified_count"],
        "unchanged_count": diff["unchanged_count"],
        "total_count": len(items),
        "pending_late_changes": [
            {
                "change_id": ch.pk,
                "owner_pm_id": ch.month.owner_pm_id,
                "owner_pm_name": (ch.month.owner_pm.name or "") if ch.month.owner_pm_id else "",
                "kind": ch.kind,
                "status": ch.status,
                "submitted_at": ch.submitted_at.isoformat(),
                "valid_count": ch.valid_count,
                "error_count": ch.error_count,
            }
            for ch in pending_changes
        ],
        "items": items,
    }


def reread_functional_attendance(
    actor,
    *,
    month: str | date,
    person_ids: list[int] | None = None,
    note: str = "",
    transport=None,
) -> dict:
    """按月手动触发职能线飞书考勤重读并保留版本记录。

    严格在数据库事务锁外执行飞书 HTTP 重读，避免持锁长事务阻塞并发操作；
    完成后在短事务内记录重读批次版本与审计。
    """
    user = require_payroll_permission(actor, PERM_MANAGE_ATTENDANCE_FUSION)
    month_start = parse_month_start(month)
    month_text = month_start.strftime("%Y-%m")

    if PayrollAttendanceCycle.objects.filter(
        month=month_start, status=PayrollAttendanceCycle.Status.SEALED
    ).exists():
        raise HttpError(409, "当月双线考勤已封口，不可重读职能线考勤")

    if person_ids:
        target_ids = sorted(set(person_ids))
    else:
        target_ids = list(
            PayrollPersonProfile.objects.filter(
                Q(salary_line=PayrollPersonProfile.SalaryLine.FUNCTIONAL)
                | Q(line_segments__salary_line=PayrollPersonProfile.SalaryLine.FUNCTIONAL)
            )
            .distinct()
            .values_list("person_id", flat=True)
        )

    matched = 0
    errors: list[dict] = []
    for pid in target_ids:
        try:
            proj = refresh_personal_attendance_for_payroll(
                user, pid, month_start, transport=transport
            )
            if isinstance(proj, dict) and proj.get("state") == "FAILED":
                errors.append(
                    {
                        "person_id": pid,
                        "reason": str(proj.get("failure_reason") or "feishu_read_failed")[:200],
                    }
                )
            else:
                matched += 1
        except HttpError as exc:
            if exc.status_code in (422, 503):
                raise
            errors.append({"person_id": pid, "reason": str(exc.message)[:200]})
        except Exception as exc:
            errors.append({"person_id": pid, "reason": str(exc)[:200]})

    with transaction.atomic():
        cycle, _ = PayrollAttendanceCycle.objects.select_for_update().get_or_create(
            month=month_start
        )
        if cycle.status == PayrollAttendanceCycle.Status.SEALED:
            raise HttpError(409, "当月双线考勤已封口，不可重读职能线考勤")

        prev_ver = cycle.functional_imports.filter(
            source_kind=PayrollFunctionalAttendanceImport.SourceKind.FEISHU_MANUAL_REREAD
        ).count()
        if matched > 0:
            cycle.version += 1
            cycle.fusion_generated_at = None
            cycle.fusion_row_count = 0
            cycle.save(
                update_fields=["version", "fusion_generated_at", "fusion_row_count", "updated_at"]
            )
        batch = PayrollFunctionalAttendanceImport.objects.create(
            cycle=cycle,
            source_kind=PayrollFunctionalAttendanceImport.SourceKind.FEISHU_MANUAL_REREAD,
            filename=f"feishu-reread-{month_text}",
            row_count=len(target_ids),
            matched_count=matched,
            error_count=len(errors),
            errors_json=errors,
            version=prev_ver + 1,
            note=(note or f"手动重读 {month_text} 职能线飞书考勤")[:500],
            actor=user,
        )
        record_payroll_sensitive_audit(
            actor=user,
            action="payroll_attendance_cycle.functional_reread",
            object_type="payroll_attendance_cycle",
            object_id=cycle.pk,
            reason=batch.note,
            detail={
                "month": month_text,
                "import_id": batch.pk,
                "row_count": batch.row_count,
                "matched_count": batch.matched_count,
                "error_count": batch.error_count,
                "version": batch.version,
            },
            public_action="payroll_attendance_cycle.functional_reread",
            public_object_type="payroll_attendance_cycle",
            public_after={
                "month": month_text,
                "status": cycle.status,
                "version": cycle.version,
                "import_id": batch.pk,
                "row_count": batch.row_count,
                "matched_count": batch.matched_count,
                "error_count": batch.error_count,
            },
        )
    attach_user_names([batch], id_field="actor_id", name_field="actor_name")
    return {
        "id": batch.pk,
        "month": month_text,
        "source_kind": batch.source_kind,
        "filename": batch.filename,
        "file_sha256": batch.file_sha256,
        "row_count": batch.row_count,
        "matched_count": batch.matched_count,
        "error_count": batch.error_count,
        "errors": errors,
        "version": batch.version,
        "note": batch.note,
        "actor_name": getattr(batch, "actor_name", None),
        "created_at": batch.created_at.isoformat(),
    }


def _parse_resigned_attendance_rows(filename: str, raw_bytes: bytes) -> list[dict]:
    """解析历史离职飞书考勤 Excel (.xlsx) 或 CSV；工号/身份证严格按文本读取防截断。"""
    lower = (filename or "").lower()
    if lower.endswith(".xlsx"):
        try:
            wb = load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
        except (BadZipFile, InvalidFileException, KeyError, ValueError, OSError, EOFError):
            raise HttpError(
                422, "无法解析上传的 Excel 文件，请确认文件未损坏且为标准 .xlsx 格式"
            ) from None
        try:
            ws = wb.active
            if ws is None:
                raise HttpError(422, "上传的 Excel 文件不包含有效工作表")
            all_rows = [
                [_cell_as_strict_text(cell) for cell in row]
                for row in ws.iter_rows(values_only=True)
            ]
        except HttpError:
            raise
        except Exception:
            raise HttpError(422, "读取 Excel 工作表内容失败，请重新导出标准 .xlsx 后上传") from None
        finally:
            wb.close()
    elif lower.endswith(".csv"):
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        all_rows = [
            [_cell_as_strict_text(cell) for cell in row] for row in csv.reader(io.StringIO(text))
        ]
    else:
        raise HttpError(422, "仅支持上传 .xlsx 或 .csv 格式的离职人员考勤补导文件")

    header_idx = None
    for idx, row in enumerate(all_rows[:10]):
        joined = "".join(row)
        if ("工号" in joined or "员工编号" in joined or "姓名" in joined) and (
            "出勤" in joined or "工作日" in joined
        ):
            header_idx = idx
            break
    if header_idx is None:
        raise HttpError(422, "未识别到标准考勤表头（需包含员工编号/姓名及工作日出勤天数）")

    headers = [h.replace(" ", "").replace("\n", "") for h in all_rows[header_idx]]

    def _find_col(keywords: tuple[str, ...], *, exclude: tuple[str, ...] = ()) -> int | None:
        # 严格按关键词优先级在外层遍历，并排除歧义列（如防止「应出勤天数」被误读成「工作日出勤」）
        for kw in keywords:
            for i, h in enumerate(headers):
                if kw in h and not any(ex in h for ex in exclude):
                    return i
        return None

    col_emp = _find_col(("员工编号", "工号"))
    col_name = _find_col(("姓名", "成员"))
    col_id = _find_col(("身份证号", "身份证号码", "证件号码", "身份证"))
    col_work = _find_col(
        ("工作日出勤天数", "实际出勤天数", "工作日出勤", "实际出勤", "出勤天数", "出勤"),
        exclude=("应出勤", "总出勤", "有效加班", "加班"),
    )
    col_ot = _find_col(
        ("加班总时长", "加班时长", "加班小时", "加班"),
        exclude=("次数", "补贴", "金额", "折算", "有效加班"),
    )
    col_annual = _find_col(("年假",))
    col_comp = _find_col(("调休", "补休"))
    col_sick = _find_col(("病假",))
    col_personal = _find_col(("事假",))
    col_statutory = _find_col(("婚产丧", "婚假", "产假", "丧假"))
    col_other = _find_col(("其他假", "其他请假"))

    if col_work is None or (col_emp is None and col_name is None):
        raise HttpError(422, "补导文件缺少必填列：员工编号/姓名 与 工作日出勤天数")

    def _val(row: list[str], col: int | None) -> str:
        if col is None or col >= len(row):
            return ""
        return row[col].strip()

    parsed: list[dict] = []
    for row_num, row in enumerate(all_rows[header_idx + 1 :], start=header_idx + 2):
        if not any(cell.strip() for cell in row):
            continue
        parsed.append(
            {
                "row_number": row_num,
                "employee_no": _val(row, col_emp),
                "name": _val(row, col_name),
                "id_number_text": _val(row, col_id),
                "workday_attendance_days": _val(row, col_work),
                "overtime_hours": _val(row, col_ot),
                "leave_annual": _val(row, col_annual),
                "leave_comp_off": _val(row, col_comp),
                "leave_sick": _val(row, col_sick),
                "leave_personal": _val(row, col_personal),
                "leave_statutory": _val(row, col_statutory),
                "leave_other": _val(row, col_other),
            }
        )
    if not parsed:
        raise HttpError(422, "补导文件中没有可导入的数据行")
    return parsed


@transaction.atomic
def import_resigned_functional_attendance(
    actor,
    *,
    month: str | date,
    filename: str,
    raw_bytes: bytes,
    note: str = "",
) -> dict:
    """导入历史离职人员飞书考勤 Excel/CSV，按工号/姓名+离职档案+身份证摘要校验。

    - 严禁覆盖在职/非离职员工飞书考勤（强制校验 employment_status in {LEFT, LEAVING}）；
    - 若文件存在任何错误行或重复员工行，按 §11 阻断整批落库（仅记失败批次与逐行错误明细）。
    """
    user = require_payroll_permission(actor, PERM_MANAGE_ATTENDANCE_FUSION)
    month_start = parse_month_start(month)
    cycle, _ = PayrollAttendanceCycle.objects.select_for_update().get_or_create(month=month_start)
    if cycle.status == PayrollAttendanceCycle.Status.SEALED:
        raise HttpError(409, "当月双线考勤已封口，不可补导历史离职考勤")

    file_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    parsed_rows = _parse_resigned_attendance_rows(filename, raw_bytes)

    all_people = list(Person.objects.only("person_id", "employee_no", "name", "employment_status"))
    by_emp = {_clean_text(p.employee_no): p for p in all_people if _clean_text(p.employee_no)}
    resigned_by_name: dict[str, list[Person]] = defaultdict(list)
    for p in all_people:
        if (p.employment_status or "") in {"LEFT", "LEAVING"} and _clean_text(p.name):
            resigned_by_name[_clean_text(p.name)].append(p)

    # 若上传文件提供身份证号，按加密摘要比对核验（严禁将明文写入日志或快照）
    ident_by_pid = {
        row.person_id: (row.id_number_digest, row.id_number_masked)
        for row in PayrollPersonIdentity.objects.only(
            "person_id", "id_number_digest", "id_number_masked"
        )
    }

    errors: list[dict] = []
    valid_payloads: list[tuple[Person, dict]] = []
    seen_person_ids: set[int] = set()
    for item in parsed_rows:
        rnum = item["row_number"]
        emp_no = item["employee_no"]
        name = item["name"]
        person: Person | None = None
        if emp_no:
            person = by_emp.get(emp_no)
            if person is None:
                errors.append(
                    {
                        "row_number": rnum,
                        "employee_no": emp_no,
                        "name": name,
                        "reason": "人员主库不存在该员工编号",
                    }
                )
                continue
            if name and (person.name or "").strip() != name:
                errors.append(
                    {
                        "row_number": rnum,
                        "employee_no": emp_no,
                        "name": name,
                        "reason": f"姓名与主库不一致（主库：{person.name or ''}）",
                    }
                )
                continue
        elif name:
            matches = resigned_by_name.get(name, [])
            if len(matches) == 1:
                person = matches[0]
            elif len(matches) > 1:
                errors.append(
                    {
                        "row_number": rnum,
                        "employee_no": "",
                        "name": name,
                        "reason": "存在多名同名离职人员，请补全员工编号",
                    }
                )
                continue
            else:
                errors.append(
                    {
                        "row_number": rnum,
                        "employee_no": "",
                        "name": name,
                        "reason": "未在离职档案中找到该姓名人员",
                    }
                )
                continue
        else:
            errors.append(
                {
                    "row_number": rnum,
                    "employee_no": "",
                    "name": "",
                    "reason": "员工编号与姓名不能同时为空",
                }
            )
            continue

        # 无论按工号还是按姓名匹配，均强制校验必须为离职/离职中员工，严禁覆盖在职人员考勤
        if (person.employment_status or "") not in {"LEFT", "LEAVING"}:
            errors.append(
                {
                    "row_number": rnum,
                    "employee_no": person.employee_no or emp_no,
                    "name": person.name or name,
                    "reason": "该员工为在职或非离职状态，禁止通过历史离职补导覆盖飞书考勤",
                }
            )
            continue

        if person.pk in seen_person_ids:
            errors.append(
                {
                    "row_number": rnum,
                    "employee_no": person.employee_no or emp_no,
                    "name": person.name or name,
                    "reason": "同一补导文件内该员工重复出现，请去重后重新上传",
                }
            )
            continue
        seen_person_ids.add(person.pk)

        stored_ident = ident_by_pid.get(person.pk)
        if item["id_number_text"] and stored_ident and stored_ident[0]:
            uploaded_digest = id_number_digest_for_lookup(item["id_number_text"])
            if uploaded_digest is not None and uploaded_digest != stored_ident[0]:
                errors.append(
                    {
                        "row_number": rnum,
                        "employee_no": person.employee_no or emp_no,
                        "name": person.name or name,
                        "reason": "上传身份证号与员工主库密文档案不一致",
                    }
                )
                continue

        work_days = _dec(item["workday_attendance_days"], None)
        if work_days is None:
            errors.append(
                {
                    "row_number": rnum,
                    "employee_no": person.employee_no or "",
                    "name": person.name or "",
                    "reason": "工作日出勤天数格式不合法",
                }
            )
            continue
        if work_days < ZERO or work_days > Decimal("31"):
            raise HttpError(
                400,
                f"第 {rnum} 行工作日出勤天数超限（当前值：{work_days}），"
                "月度出勤天数须在 0 至 31 天之间",
            )

        ot_hours = _dec(item["overtime_hours"] or "0", None)
        if ot_hours is None:
            errors.append(
                {
                    "row_number": rnum,
                    "employee_no": person.employee_no or "",
                    "name": person.name or "",
                    "reason": "加班时长须为有效非负小时数",
                }
            )
            continue
        if ot_hours < ZERO or ot_hours > Decimal("744"):
            raise HttpError(
                400,
                f"第 {rnum} 行加班时长超限（当前值：{ot_hours}），"
                "月度加班时长须在 0 至 744 小时之间",
            )

        # 仅补来源证明，不改变一期对原文件的接受口径。缺列、空值或无效值不能在工资里冒充零。
        annual_known = _dec(item["leave_annual"], Decimal(-1)) >= 0
        leave_breakdown = {
            "annual": format(_q3(_dec(item["leave_annual"], ZERO)), "f"),
            "comp_off": format(_q3(_dec(item["leave_comp_off"], ZERO)), "f"),
            "sick": format(_q3(_dec(item["leave_sick"], ZERO)), "f"),
            "personal": format(_q3(_dec(item["leave_personal"], ZERO)), "f"),
            "statutory": format(_q3(_dec(item["leave_statutory"], ZERO)), "f"),
            "other": format(_q3(_dec(item["leave_other"], ZERO)), "f"),
        }
        valid_payloads.append(
            (
                person,
                {
                    "workday_attendance_days": _q3(work_days),
                    "overtime_hours": _q3(ot_hours),
                    "leave_breakdown": leave_breakdown,
                    "raw_snapshot": {
                        "row_number": rnum,
                        "employee_no": emp_no or (person.employee_no or ""),
                        "name": name or (person.name or ""),
                        "annual_leave_observed": annual_known,
                        "has_id_column": bool(item["id_number_text"]),
                        "id_masked": stored_ident[1] if stored_ident else "",
                    },
                },
            )
        )

    prev_ver = cycle.functional_imports.filter(
        source_kind=PayrollFunctionalAttendanceImport.SourceKind.RESIGNED_EXCEL_IMPORT
    ).count()
    # 存在任意错误行时按 §11 阻断整批落库，不得部分覆盖提交
    applied_count = 0 if errors else len(valid_payloads)
    batch = PayrollFunctionalAttendanceImport.objects.create(
        cycle=cycle,
        source_kind=PayrollFunctionalAttendanceImport.SourceKind.RESIGNED_EXCEL_IMPORT,
        filename=(filename or "")[:255],
        file_sha256=file_sha256,
        row_count=len(parsed_rows),
        matched_count=applied_count,
        error_count=len(errors),
        errors_json=errors,
        version=prev_ver + 1,
        note=(
            (note or f"导入 {month_start.strftime('%Y-%m')} 历史离职人员考勤补导")
            if not errors
            else f"整批校验未通过（{len(errors)} 处异常已阻断写入，请修正后重传）"
        )[:500],
        actor=user,
    )

    if not errors:
        for person, data in valid_payloads:
            PayrollFunctionalAttendanceOverride.objects.update_or_create(
                cycle=cycle,
                person=person,
                defaults={
                    "import_batch": batch,
                    "employee_no": person.employee_no or "",
                    "person_name": person.name or "",
                    "workday_attendance_days": data["workday_attendance_days"],
                    "overtime_hours": data["overtime_hours"],
                    "leave_breakdown": data["leave_breakdown"],
                    "raw_snapshot": data["raw_snapshot"],
                },
            )
        if valid_payloads:
            cycle.version += 1
            cycle.fusion_generated_at = None
            cycle.fusion_row_count = 0
            cycle.save(
                update_fields=["version", "fusion_generated_at", "fusion_row_count", "updated_at"]
            )

        # 补导改变封口依据。保留上次计算的行供重新生成时替换，不再作为有效预览。
        cycle.fusion_generated_at = None
        cycle.fusion_row_count = 0
        cycle.version += 1
        cycle.save(
            update_fields=["fusion_generated_at", "fusion_row_count", "version", "updated_at"]
        )

    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_attendance_cycle.resigned_imported",
        object_type="payroll_attendance_cycle",
        object_id=cycle.pk,
        reason=batch.note,
        export_sha256=file_sha256,
        detail={
            "month": month_start.strftime("%Y-%m"),
            "import_id": batch.pk,
            "filename": batch.filename,
            "row_count": batch.row_count,
            "matched_count": batch.matched_count,
            "error_count": batch.error_count,
            "version": batch.version,
        },
        public_action="payroll_attendance_cycle.resigned_imported",
        public_object_type="payroll_attendance_cycle",
        public_after={
            "month": month_start.strftime("%Y-%m"),
            "status": cycle.status,
            "version": cycle.version,
            "import_id": batch.pk,
            "row_count": batch.row_count,
            "matched_count": batch.matched_count,
            "error_count": batch.error_count,
            "export_sha256": file_sha256,
        },
    )
    attach_user_names([batch], id_field="actor_id", name_field="actor_name")
    return {
        "id": batch.pk,
        "month": month_start.strftime("%Y-%m"),
        "source_kind": batch.source_kind,
        "filename": batch.filename,
        "file_sha256": batch.file_sha256,
        "row_count": batch.row_count,
        "matched_count": batch.matched_count,
        "error_count": batch.error_count,
        "errors": errors,
        "version": batch.version,
        "note": batch.note,
        "actor_name": getattr(batch, "actor_name", None),
        "created_at": batch.created_at.isoformat(),
    }


def _materialize_fusion_rows(
    cycle: PayrollAttendanceCycle,
    *,
    checked_rows: list[AttendanceMonthEffective] | None = None,
) -> tuple[int, Decimal | None, list[str]]:
    """核心双线自动融合引擎（§6.4 + §6.5）：防错剔除职能线项目考勤并保留奖励、月中跨线分段。"""
    month_start = cycle.month
    m_start, m_end = _month_bounds(month_start)
    required_days, missing_days = _resolve_required_work_days(month_start)
    cycle.required_work_days = required_days
    cycle.calendar_missing_days = missing_days

    # 1. 项目线有效 PM 出勤（只读，严格用 attendance_days，跨 PM/项目累加，排除已移除行）
    if checked_rows is not None:
        pm_effs = sorted(checked_rows, key=lambda eff: (eff.person_id, eff.month_id, eff.pk))
    else:
        pm_effs = list(
            AttendanceMonthEffective.objects.filter(month__month=month_start, is_removed=False)
            .select_related("month__owner_pm", "project", "department", "person")
            .order_by("person_id", "month_id", "pk")
        )
    pm_by_person: dict[int, dict] = defaultdict(
        lambda: {
            "attendance_days": ZERO,
            "performance_amount": ZERO,
            "extra_amount": ZERO,
            "details": [],
        }
    )
    for eff in pm_effs:
        vals = eff.values if isinstance(eff.values, dict) else {}
        att = _dec(vals.get("attendance_days"), ZERO)
        perf = _dec(vals.get("performance_amount"), ZERO)
        extra = _dec(vals.get("extra_amount"), ZERO)
        bucket = pm_by_person[eff.person_id]
        bucket["attendance_days"] += att
        bucket["performance_amount"] += perf
        bucket["extra_amount"] += extra
        bucket["details"].append(
            {
                "owner_pm_name": (eff.month.owner_pm.name or "") if eff.month.owner_pm_id else "",
                "project_id": eff.project_id,
                "project_code": (eff.project.project_code or "")
                if eff.project_id and eff.project
                else "",
                "project_name": (
                    (eff.project.project_name or "")
                    if eff.project_id and eff.project
                    else (
                        (eff.department.organization_name or "")
                        if eff.department_id and eff.department
                        else ""
                    )
                ),
                "attendance_days": format(_q3(att), "f"),
                "performance_amount": format(_q2(perf), "f"),
                "extra_amount": format(_q2(extra), "f"),
                "remarks": _clean_text(vals.get("remarks")),
            }
        )

    # 2. 闭环一个人薪资档案与线路分段
    profiles = list(PayrollPersonProfile.objects.only("person_id", "salary_line"))
    profile_by_pid = {p.person_id: p for p in profiles}
    segments_by_profile: dict[int, list[PayrollLineSegment]] = defaultdict(list)
    for segment in (
        PayrollLineSegment.objects.filter(effective_from__lte=m_end)
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=m_start))
        .only("profile_id", "salary_line", "effective_from", "effective_to")
        .order_by("profile_id", "effective_from", "pk")
    ):
        segments_by_profile[segment.profile_id].append(segment)

    # 3. 历史离职考勤补导与飞书个人考勤快照
    overrides = {
        ov.person_id: ov
        for ov in PayrollFunctionalAttendanceOverride.objects.filter(cycle=cycle).select_related(
            "person"
        )
    }

    # 汇总所有应入融合底表的人员 ID（有薪资档案 / 有项目有效出勤 / 有当月飞书考勤 / 有离职补导）
    feishu_person_ids = set(
        FeishuPersonalAttendanceRead.objects.filter(
            month=month_start, state=FeishuPersonalAttendanceRead.State.SUCCESS
        ).values_list("person_id", flat=True)
    )
    all_pids = sorted(
        set(profile_by_pid.keys())
        | set(pm_by_person.keys())
        | set(overrides.keys())
        | feishu_person_ids
    )
    if not all_pids:
        cycle.fusion_rows.all().delete()
        cycle.fusion_row_count = 0
        cycle.fusion_generated_at = timezone.now()
        return 0, required_days, missing_days

    people = {
        p.pk: p
        for p in Person.objects.filter(pk__in=all_pids).only(
            "person_id", "employee_no", "name", "employment_status"
        )
    }
    assignments = _active_assignments_map(all_pids)
    feishu_reads = _latest_feishu_attendance_reads(month_start, all_pids)
    approval_codes = hr_approval_codes_snapshot()
    leave_code = approval_codes.get("LEAVE", "")
    leave_coverage = _leave_coverage(month_start, leave_code)
    overtimes_by_pid, leaves_by_pid = _collect_approved_overtime_and_leaves(
        month_start, all_pids, codes=approval_codes
    )

    # 基线 diff 状态映射（按人标记是否存在新增/修改）
    diff_by_pid: dict[int, str] = {}
    if cycle.baseline_frozen_at and isinstance(cycle.baseline_snapshot, dict):
        current_snap = _snapshot_pm_effective_rows(month_start, pm_effs)
        diff_info = _compute_baseline_diff(cycle.baseline_snapshot, current_snap)
        for item in diff_info["items"]:
            pid = item.get("person_id")
            st = item.get("diff_status")
            if pid and st in {"ADDED", "MODIFIED", "REMOVED"}:
                diff_by_pid[pid] = st

    # 预检异常标签映射
    flags_by_pid: dict[int, list[str]] = defaultdict(list)
    for iss in cycle.precheck_issues.exclude(
        severity=PayrollAttendancePrecheckIssue.Severity.NORMAL
    ).only("person_id", "rule_code", "summary"):
        if iss.person_id:
            flags_by_pid[iss.person_id].append(f"{iss.rule_code}:{iss.summary[:80]}")

    req_days = required_days if required_days is not None else ZERO
    fusion_objs: list[PayrollAttendanceFusionRow] = []

    for pid in all_pids:
        person = people.get(pid)
        if person is None:
            continue
        prof = profile_by_pid.get(pid)
        dept_name, pos_name = _dept_pos_from_assignment(assignments.get(pid))
        segments = _segments_for_month(
            prof, m_start, m_end, segments_by_profile[prof.pk] if prof else []
        )
        distinct_lines = {seg["salary_line"] for seg in segments}
        if len(distinct_lines) > 1:
            line_mode = PayrollAttendanceFusionRow.SalaryLineMode.MIXED_MID_MONTH
        elif PayrollPersonProfile.SalaryLine.FUNCTIONAL in distinct_lines:
            line_mode = PayrollAttendanceFusionRow.SalaryLineMode.FUNCTIONAL
        else:
            line_mode = PayrollAttendanceFusionRow.SalaryLineMode.PROJECT

        pm_data = pm_by_person.get(pid)
        pm_att_raw = pm_data["attendance_days"] if pm_data else ZERO
        pm_perf = pm_data["performance_amount"] if pm_data else ZERO
        pm_extra = pm_data["extra_amount"] if pm_data else ZERO
        pm_details = pm_data["details"] if pm_data else []

        # 职能线考勤源：优先离职补导，否则飞书考勤快照
        override = overrides.get(pid)
        feishu_read = feishu_reads.get(pid)
        ot_records = overtimes_by_pid.get(pid, [])
        leave_records = leaves_by_pid.get(pid, [])
        pending_line_split = False
        if line_mode == PayrollAttendanceFusionRow.SalaryLineMode.MIXED_MID_MONTH:
            # 无打卡快照时同样按职能段筛选。同一天落入多个分段时也只能计一次。
            functional = [
                seg
                for seg in segments
                if seg["salary_line"] == PayrollPersonProfile.SalaryLine.FUNCTIONAL
            ]
            approved_ot_hours = ZERO
            for ot in ot_records:
                if "hours_by_date" not in ot and ot["start_date"] != ot["end_date"]:
                    crossed = {
                        seg["salary_line"]
                        for seg in segments
                        if seg["effective_from"] <= ot["end_date"]
                        and seg["effective_to"] >= ot["start_date"]
                    }
                    if len(crossed) > 1:
                        ot["allocation_pending"] = pending_line_split = True
                        continue
                daily = ot.get("hours_by_date", {ot["start_date"]: ot["hours"]})
                for day, hours in daily.items():
                    if any(
                        seg["effective_from"] <= day <= seg["effective_to"] for seg in functional
                    ):
                        approved_ot_hours += Decimal(hours)
        else:
            approved_ot_hours = sum((Decimal(ot["hours"]) for ot in ot_records), ZERO)

        leave_totals = {
            "annual": ZERO,
            "comp_off": ZERO,
            "sick": ZERO,
            "personal": ZERO,
            "statutory": ZERO,
            "other": ZERO,
        }
        if override is not None:
            func_source = PayrollAttendanceFusionRow.FunctionalSource.RESIGNED_EXCEL_IMPORT
            feishu_work_days = override.workday_attendance_days
            feishu_ot_hours = override.overtime_hours
            ov_leaves = (
                override.leave_breakdown if isinstance(override.leave_breakdown, dict) else {}
            )
            for k in leave_totals:
                leave_totals[k] = _dec(ov_leaves.get(k), ZERO)
            feishu_details = {
                "source": "RESIGNED_EXCEL_IMPORT",
                "import_batch_id": override.import_batch_id,
                "annual_leave_observed": (override.raw_snapshot or {}).get("annual_leave_observed")
                is True,
                "daily": [],
                "overtimes": ot_records,
                "leaves": leave_records,
            }
        elif feishu_read is not None:
            func_source = PayrollAttendanceFusionRow.FunctionalSource.FEISHU_API
            if line_mode == PayrollAttendanceFusionRow.SalaryLineMode.MIXED_MID_MONTH:
                # 月中跨线：仅截取职能线分段日期区间内的飞书打卡明细
                feishu_work_days = ZERO
                seg_daily: list[dict] = []
                for seg in functional:
                    s_from = date.fromisoformat(seg["effective_from"])
                    s_to = date.fromisoformat(seg["effective_to"])
                    w_days, _, d_list = _extract_feishu_workday_and_daily(
                        feishu_read, date_from=s_from, date_to=s_to
                    )
                    feishu_work_days += w_days
                    seg_daily.extend(d_list)
                    seg["functional_workday_days"] = format(_q3(w_days), "f")
                feishu_ot_hours = approved_ot_hours
                feishu_details = {
                    "source": "FEISHU_API",
                    "read_id": feishu_read.pk,
                    "read_at": feishu_read.read_at.isoformat() if feishu_read.read_at else None,
                    "daily": seg_daily,
                    "overtimes": ot_records,
                    "leaves": leave_records,
                }
            else:
                feishu_work_days, summary_ot_hours, daily_all = _extract_feishu_workday_and_daily(
                    feishu_read
                )
                feishu_ot_hours = approved_ot_hours if ot_records else summary_ot_hours
                feishu_details = {
                    "source": "FEISHU_API",
                    "read_id": feishu_read.pk,
                    "read_at": feishu_read.read_at.isoformat() if feishu_read.read_at else None,
                    "daily": daily_all,
                    "overtimes": ot_records,
                    "leaves": leave_records,
                }
            for lr in leave_records:
                cat = lr.get("category") or "other"
                if cat in leave_totals:
                    leave_totals[cat] += _dec(lr.get("days"), ZERO)
        else:
            func_source = PayrollAttendanceFusionRow.FunctionalSource.NONE
            feishu_work_days = ZERO
            feishu_ot_hours = approved_ot_hours
            for lr in leave_records:
                cat = lr.get("category") or "other"
                if cat in leave_totals:
                    leave_totals[cat] += _dec(lr.get("days"), ZERO)
            feishu_details = {
                "source": "NONE",
                "daily": [],
                "overtimes": ot_records,
                "leaves": leave_records,
            }

        if override is None:
            coverage = verified_leave_coverage(month_start, leave_coverage, pid, leave_records)
            feishu_details["annual_leave_observed"] = coverage is not None
            if coverage:
                feishu_details["leave_coverage"] = coverage

        converted_ot_days = _q4(feishu_ot_hours / HOURS_PER_WORKDAY)
        discarded_pm_days = ZERO
        retained_pm_days = ZERO
        cross_line_reward = False

        if line_mode == PayrollAttendanceFusionRow.SalaryLineMode.FUNCTIONAL:
            # 核心防错规则（只取金额、不取考勤）：
            # 职能线人员出现在 PM 出勤表时，强制剔除项目表出勤天数，唯一以飞书考勤为准，
            # 同时自动保留并合并项目表提成/绩效与额外发放金额，标记「跨线保留奖励」。
            if pm_att_raw > ZERO:
                discarded_pm_days = pm_att_raw
            if pm_perf > ZERO or pm_extra > ZERO:
                cross_line_reward = True
            retained_pm_days = ZERO
            total_att = _q4(feishu_work_days + converted_ot_days)
            effective_ot = (
                _q4(max(total_att - req_days, ZERO)) if required_days is not None else ZERO
            )
        elif line_mode == PayrollAttendanceFusionRow.SalaryLineMode.MIXED_MID_MONTH:
            retained_pm_days = pm_att_raw
            for seg in segments:
                if seg["salary_line"] == PayrollPersonProfile.SalaryLine.PROJECT:
                    seg["project_attendance_days"] = format(_q3(pm_att_raw), "f")
            total_att = _q4(retained_pm_days + feishu_work_days + converted_ot_days)
            effective_ot = (
                _q4(max(total_att - req_days, ZERO)) if required_days is not None else ZERO
            )
            cross_line_reward = pm_perf > ZERO or pm_extra > ZERO
        else:
            retained_pm_days = pm_att_raw
            total_att = _q4(retained_pm_days)
            effective_ot = ZERO

        row_flags = list(flags_by_pid.get(pid, []))
        if override is None and any(ot.get("allocation_pending") for ot in ot_records):
            kind = "跨线路加班" if pending_line_split else "跨月加班"
            message = f"{kind}缺少核准分日依据，请更正飞书审批并重新生成融合底表"
            if (
                checked_rows is not None
                and line_mode != PayrollAttendanceFusionRow.SalaryLineMode.PROJECT
            ):
                raise HttpError(409, f"{person.employee_no} {message}，无法封口")
            row_flags.append(message)
        if prof is None:
            row_flags.append("尚未建立个人薪资档案，暂按项目线归集")
        if missing_days:
            row_flags.append(f"企业工作日历缺少 {len(missing_days)} 天配置")

        fusion_objs.append(
            PayrollAttendanceFusionRow(
                cycle=cycle,
                person_id=pid,
                employee_no=(person.employee_no or "")[:64],
                person_name=(person.name or "")[:128],
                employment_status=(person.employment_status or "")[:32],
                department_name=dept_name[:128],
                position_name=pos_name[:128],
                salary_line=line_mode,
                line_segments_json=segments,
                required_work_days=_q3(req_days),
                project_attendance_days=_q3(retained_pm_days),
                discarded_project_attendance_days=_q3(discarded_pm_days),
                feishu_workday_days=_q3(feishu_work_days),
                feishu_overtime_hours=_q3(feishu_ot_hours),
                converted_overtime_days=converted_ot_days,
                total_attendance_days=total_att,
                effective_overtime_days=effective_ot,
                leave_annual_days=_q3(leave_totals["annual"]),
                leave_comp_off_days=_q3(leave_totals["comp_off"]),
                leave_sick_days=_q3(leave_totals["sick"]),
                leave_personal_days=_q3(leave_totals["personal"]),
                leave_statutory_days=_q3(leave_totals["statutory"]),
                leave_other_days=_q3(leave_totals["other"]),
                project_performance_amount=_q2(pm_perf),
                project_extra_amount=_q2(pm_extra),
                cross_line_reward_retained=cross_line_reward,
                functional_source=func_source,
                project_details_json=pm_details,
                feishu_details_json=feishu_details,
                anomaly_flags_json=row_flags,
                diff_status=diff_by_pid.get(pid, "UNCHANGED"),
            )
        )

    cycle.fusion_rows.all().delete()
    if fusion_objs:
        PayrollAttendanceFusionRow.objects.bulk_create(fusion_objs)
    cycle.fusion_row_count = len(fusion_objs)
    cycle.fusion_generated_at = timezone.now()
    return len(fusion_objs), required_days, missing_days


@transaction.atomic
def build_attendance_fusion(actor, *, month: str | date) -> dict:
    """触发生成/刷新当月双线自动融合预览底表。"""
    user = require_payroll_permission(actor, PERM_MANAGE_ATTENDANCE_FUSION)
    month_start = parse_month_start(month)
    cycle, _ = PayrollAttendanceCycle.objects.select_for_update().get_or_create(month=month_start)
    if cycle.status == PayrollAttendanceCycle.Status.SEALED:
        raise HttpError(409, "当月双线考勤已封口，不可覆盖融合底表")

    count, required_days, missing_days = _materialize_fusion_rows(cycle)
    if missing_days:
        raise HttpError(
            422,
            f"企业工作日历缺少 {len(missing_days)} 天配置（示例：{', '.join(missing_days[:5])}），"
            "请先在组织管理补齐当月企业工作日历后再执行双线融合",
        )
    cycle.version += 1
    cycle.save()

    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_attendance_cycle.fused",
        object_type="payroll_attendance_cycle",
        object_id=cycle.pk,
        reason=f"生成 {month_start.strftime('%Y-%m')} 双线考勤融合底表",
        detail={
            "month": month_start.strftime("%Y-%m"),
            "fusion_row_count": count,
            "required_work_days": _fmt(required_days, 2) if required_days is not None else None,
        },
        public_action="payroll_attendance_cycle.fused",
        public_object_type="payroll_attendance_cycle",
        public_after={
            "month": month_start.strftime("%Y-%m"),
            "status": cycle.status,
            "version": cycle.version,
            "fusion_row_count": count,
        },
    )
    return _serialize_cycle_summary(cycle, month_start, required_days, missing_days, user)


@transaction.atomic
def seal_attendance_cycle(
    actor, *, month: str | date, expected_version: int | None = None, note: str = ""
) -> dict:
    """8 日考勤封口确认：严格阻断未解异常、缺失日历、待审逾期单与未核重复，生成不可变融合底表。"""
    user = require_payroll_permission(actor, PERM_MANAGE_ATTENDANCE_FUSION)
    month_start = parse_month_start(month)
    cycle, _ = PayrollAttendanceCycle.objects.select_for_update().get_or_create(month=month_start)
    if cycle.status == PayrollAttendanceCycle.Status.SEALED:
        raise HttpError(409, "当月双线考勤已封口，请勿重复操作")
    if expected_version is not None and cycle.version != expected_version:
        raise HttpError(409, "当前考勤周期版本已更新，请刷新后重试")

    required_days, missing_days = _resolve_required_work_days(month_start)
    if missing_days or required_days is None:
        raise HttpError(
            422,
            f"企业工作日历尚未配置完整（缺失 {len(missing_days)} 天），无法封口",
        )

    unresolved_blocking = cycle.precheck_issues.filter(
        severity=PayrollAttendancePrecheckIssue.Severity.BLOCKING,
        is_resolved=False,
    ).count()
    if unresolved_blocking > 0:
        raise HttpError(
            409,
            f"存在 {unresolved_blocking} 条未处理阻断级预检异常"
            "（含新版 8 条规则或培训补贴错报拦截），请全部修正并重新预检通过后再封口",
        )

    checked_rows = checked_pm_rows_for_seal(cycle)
    pending_late = AttendanceMonthChange.objects.filter(
        month__month=month_start,
        late=True,
        status="PENDING_REVIEW",
    ).count()
    if pending_late > 0:
        raise HttpError(
            409,
            f"尚有 {pending_late} 条 4–8 日 PM 逾期修改待人事审批，请全部审结后再封口",
        )

    # 检查是否存在跨 PM 同人同项目未核对的重复出勤（同步校验有效行指纹，防 4–8 日修改后旧复核失效）
    dup_groups: dict[tuple[int, int], list[tuple[int, int, int]]] = defaultdict(list)
    for eff in checked_rows:
        if eff.project_id:
            dup_groups[(eff.person_id, eff.project_id)].append((eff.pk, eff.version, eff.month_id))
    duplicates = set()
    for (pid, proj_id), entries in dup_groups.items():
        if len({mid for _, _, mid in entries}) > 1:
            digest = hashlib.sha256(
                json.dumps(
                    sorted((eff_pk, eff_ver) for eff_pk, eff_ver, _ in entries),
                    separators=(",", ":"),
                ).encode()
            ).hexdigest()
            duplicates.add((pid, proj_id, digest))
    reviewed = AttendanceDuplicateReview.objects.filter(
        month=month_start, outcome="NORMAL_SEGMENT", fingerprint__in=[d[2] for d in duplicates]
    ).values_list("person_id", "project_id", "fingerprint")
    unreviewed_dups = len(duplicates.difference(reviewed))
    if unreviewed_dups > 0:
        raise HttpError(
            409,
            f"存在 {unreviewed_dups} 组跨 PM 同人同项目疑似重复出勤尚未完成人工核对，无法封口",
        )

    if cycle.fusion_generated_at is None or cycle.fusion_row_count <= 0:
        raise HttpError(
            409,
            "当前月份尚未生成双线融合底表（融合人数为 0），请先点击「生成融合底表」核对后再封口",
        )

    count, required_days, missing_days = _materialize_fusion_rows(cycle, checked_rows=checked_rows)
    if count <= 0:
        raise HttpError(
            409,
            "当前月份双线融合底表人数为 0，无法执行封口；请先确认当月考勤数据并重新生成融合底表",
        )
    cycle.status = PayrollAttendanceCycle.Status.SEALED
    cycle.sealed_at = timezone.now()
    cycle.sealed_by = user
    cycle.version += 1
    cycle.save()

    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_attendance_cycle.sealed",
        object_type="payroll_attendance_cycle",
        object_id=cycle.pk,
        reason=(note or f"封口 {month_start.strftime('%Y-%m')} 双线考勤融合底表")[:500],
        detail={
            "month": month_start.strftime("%Y-%m"),
            "fusion_row_count": count,
            "required_work_days": _fmt(required_days, 2),
        },
        public_action="payroll_attendance_cycle.sealed",
        public_object_type="payroll_attendance_cycle",
        public_after={
            "month": month_start.strftime("%Y-%m"),
            "status": cycle.status,
            "version": cycle.version,
            "fusion_row_count": count,
        },
    )
    return _serialize_cycle_summary(cycle, month_start, required_days, missing_days, user)


def _serialize_fusion_row(row: PayrollAttendanceFusionRow) -> dict:
    return {
        "id": row.pk,
        "person_id": row.person_id,
        "employee_no": row.employee_no or "",
        "person_name": row.person_name or "",
        "employment_status": row.employment_status or "",
        "department_name": row.department_name or "",
        "position_name": row.position_name or "",
        "salary_line": row.salary_line,
        "line_segments": row.line_segments_json if isinstance(row.line_segments_json, list) else [],
        "required_work_days": format(_q2(row.required_work_days), "f"),
        "project_attendance_days": format(_q3(row.project_attendance_days), "f"),
        "discarded_project_attendance_days": format(
            _q3(row.discarded_project_attendance_days), "f"
        ),
        "feishu_workday_days": format(_q3(row.feishu_workday_days), "f"),
        "feishu_overtime_hours": format(_q3(row.feishu_overtime_hours), "f"),
        "converted_overtime_days": format(_q4(row.converted_overtime_days), "f"),
        "total_attendance_days": format(_q4(row.total_attendance_days), "f"),
        "effective_overtime_days": format(_q4(row.effective_overtime_days), "f"),
        "leave_annual_days": format(_q3(row.leave_annual_days), "f"),
        "leave_comp_off_days": format(_q3(row.leave_comp_off_days), "f"),
        "leave_sick_days": format(_q3(row.leave_sick_days), "f"),
        "leave_personal_days": format(_q3(row.leave_personal_days), "f"),
        "leave_statutory_days": format(_q3(row.leave_statutory_days), "f"),
        "leave_other_days": format(_q3(row.leave_other_days), "f"),
        "project_performance_amount": format(_q2(row.project_performance_amount), "f"),
        "project_extra_amount": format(_q2(row.project_extra_amount), "f"),
        "cross_line_reward_retained": bool(row.cross_line_reward_retained),
        "functional_source": row.functional_source,
        "project_details": (
            row.project_details_json if isinstance(row.project_details_json, list) else []
        ),
        "feishu_details": (
            row.feishu_details_json if isinstance(row.feishu_details_json, dict) else {}
        ),
        "anomaly_flags": (
            row.anomaly_flags_json if isinstance(row.anomaly_flags_json, list) else []
        ),
        "diff_status": row.diff_status or "UNCHANGED",
        "updated_at": row.updated_at.isoformat(),
    }


def list_attendance_fusion_rows(
    actor,
    *,
    month: str | date,
    search: str = "",
    salary_line: str = "",
    cross_line_only: bool = False,
    offset: int = 0,
    limit: int = 20,
) -> dict:
    """分页查询双线考勤融合底表。"""
    require_payroll_permission(actor, PERM_VIEW_ATTENDANCE_FUSION)
    month_start = parse_month_start(month)
    cycle = PayrollAttendanceCycle.objects.filter(month=month_start).first()
    if cycle is None:
        return {
            "month": month_start.strftime("%Y-%m"),
            "cycle_status": PayrollAttendanceCycle.Status.COLLECTING,
            "items": [],
            "total": 0,
            "offset": offset,
            "limit": limit,
        }

    qs = cycle.fusion_rows.all().order_by("employee_no", "person_id")
    if cycle.fusion_generated_at is None and cycle.status != PayrollAttendanceCycle.Status.SEALED:
        qs = qs.none()
    term = (search or "").strip()
    if term:
        qs = qs.filter(
            Q(person_name__icontains=term)
            | Q(employee_no__icontains=term)
            | Q(department_name__icontains=term)
        )
    if salary_line:
        qs = qs.filter(salary_line=salary_line)
    if cross_line_only:
        qs = qs.filter(cross_line_reward_retained=True)
    total = qs.count()
    rows = list(qs[offset : offset + limit])
    return {
        "month": month_start.strftime("%Y-%m"),
        "cycle_status": cycle.status,
        "items": [_serialize_fusion_row(r) for r in rows],
        "total": total,
        "offset": offset,
        "limit": limit,
    }


def attendance_fusion_row_detail(actor, *, month: str | date, person_id: int) -> dict:
    """单人双线考勤融合与飞书打卡/加班/请假下钻明细。"""
    require_payroll_permission(actor, PERM_VIEW_ATTENDANCE_FUSION)
    month_start = parse_month_start(month)
    cycle = get_object_or_404(PayrollAttendanceCycle, month=month_start)
    row = get_object_or_404(PayrollAttendanceFusionRow, cycle=cycle, person_id=person_id)
    return _serialize_fusion_row(row)


def list_functional_attendance_imports(actor, *, month: str | date) -> list[dict]:
    """查询当月职能线考勤重读版本与历史离职补导历史。"""
    require_payroll_permission(actor, PERM_VIEW_ATTENDANCE_FUSION)
    month_start = parse_month_start(month)
    cycle = PayrollAttendanceCycle.objects.filter(month=month_start).first()
    if cycle is None:
        return []
    rows = list(cycle.functional_imports.order_by("-created_at", "-pk")[:50])
    attach_user_names(rows, id_field="actor_id", name_field="actor_name")
    return [
        {
            "id": row.pk,
            "month": month_start.strftime("%Y-%m"),
            "source_kind": row.source_kind,
            "filename": row.filename or "",
            "file_sha256": row.file_sha256 or "",
            "row_count": row.row_count,
            "matched_count": row.matched_count,
            "error_count": row.error_count,
            "errors": row.errors_json if isinstance(row.errors_json, list) else [],
            "version": row.version,
            "note": row.note or "",
            "actor_name": getattr(row, "actor_name", None),
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


@transaction.atomic
def export_attendance_verification_sheet(actor, *, month: str | date, reason: str = "") -> dict:
    """§6.3 方案 B：一键导出「月度考勤核对表」CSV 供人事 4–8 日线下分发核对并记审计。"""
    user = require_payroll_permission(actor, PERM_MANAGE_ATTENDANCE_FUSION)
    month_start = parse_month_start(month)
    cycle, _ = PayrollAttendanceCycle.objects.get_or_create(month=month_start)
    diff = attendance_baseline_diff(user, month=month_start)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "归属月",
            "变动状态",
            "员工编号",
            "姓名",
            "项目负责人",
            "项目编号",
            "项目名称",
            "初版出勤总天数",
            "当前出勤总天数",
            "初版提成/绩效",
            "当前提成/绩效",
            "初版额外发放",
            "当前额外发放",
            "变动单元格明细",
        ]
    )
    status_zh = {
        "ADDED": "新增行",
        "REMOVED": "删除行",
        "MODIFIED": "数值变动",
        "UNCHANGED": "未变动",
    }
    for item in diff["items"]:
        b = item.get("baseline") or {}
        c = item.get("current") or {}
        changes_desc = "；".join(
            f"{cf['label']}：{cf['before'] or '空'} → {cf['after'] or '空'}"
            for cf in item.get("changed_fields") or []
        )
        writer.writerow(
            [
                month_start.strftime("%Y-%m"),
                status_zh.get(item["diff_status"], item["diff_status"]),
                _csv_excel_text(item.get("employee_no") or ""),
                _csv_safe(item.get("person_name") or ""),
                _csv_safe(item.get("owner_pm_name") or ""),
                _csv_safe(item.get("project_code") or ""),
                _csv_safe(item.get("project_name") or ""),
                b.get("attendance_days") or "",
                c.get("attendance_days") or "",
                b.get("performance_amount") or "",
                c.get("performance_amount") or "",
                b.get("extra_amount") or "",
                c.get("extra_amount") or "",
                _csv_safe(changes_desc),
            ]
        )

    raw_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
    digest = hashlib.sha256(raw_bytes).hexdigest()
    stamp = timezone.localtime(timezone.now(), SHANGHAI).strftime("%Y%m%d-%H%M%S")
    filename = f"attendance-verification-{month_start.strftime('%Y-%m')}-{stamp}.csv"
    log = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_attendance_cycle.verification_exported",
        object_type="payroll_attendance_cycle",
        object_id=cycle.pk,
        reason=(reason or f"导出 {month_start.strftime('%Y-%m')} 线下月度考勤核对表")[:500],
        export_sha256=digest,
        detail={
            "month": month_start.strftime("%Y-%m"),
            "filename": filename,
            "row_count": len(diff["items"]),
        },
        public_action="payroll_attendance_cycle.verification_exported",
        public_object_type="payroll_attendance_cycle",
        public_after={
            "month": month_start.strftime("%Y-%m"),
            "status": cycle.status,
            "version": cycle.version,
            "row_count": len(diff["items"]),
            "export_sha256": digest,
        },
    )
    return {
        "filename": filename,
        "content_csv": raw_bytes.decode("utf-8"),
        "row_count": len(diff["items"]),
        "export_sha256": digest,
        "audit_log_id": log.pk,
    }


@transaction.atomic
def export_attendance_fusion_csv(actor, *, month: str | date, reason: str = "") -> dict:
    """§6.5 一键导出「双线融合标准考勤底表」CSV（含 SHA256 审计，财务与人事均可只读导出）。"""
    user = require_payroll_permission(actor, PERM_VIEW_ATTENDANCE_FUSION)
    month_start = parse_month_start(month)
    cycle = PayrollAttendanceCycle.objects.filter(month=month_start).first()
    rows = list(cycle.fusion_rows.all().order_by("employee_no", "person_id")) if cycle else []
    if not rows or (
        not cycle.fusion_generated_at and cycle.status != PayrollAttendanceCycle.Status.SEALED
    ):
        raise HttpError(409, "当前月份尚未生成双线融合底表，请先执行双线融合或封口")

    line_zh = {
        "PROJECT": "项目线",
        "FUNCTIONAL": "职能线",
        "MIXED_MID_MONTH": "月中跨线分段",
    }
    cycle_status_zh = dict(PayrollAttendanceCycle.Status.choices)
    emp_status_zh = {
        "EMPLOYED": "在职",
        "LEFT": "已离职",
        "LEAVING": "离职中",
        "PENDING_ONBOARDING": "待入职",
        "ONBOARDING": "入职中",
        "RESIGNED": "已离职",
        "": "未知",
    }
    diff_status_zh = {
        "ADDED": "新增行",
        "REMOVED": "删除行",
        "MODIFIED": "数值变动",
        "UNCHANGED": "未变动",
    }
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "归属月",
            "周期状态",
            "员工编号",
            "姓名",
            "在职状态",
            "部门",
            "岗位",
            "薪资线路",
            "分段明细",
            "应出勤天数",
            "项目线有效出勤",
            "跨线剔除项目出勤",
            "飞书工作日出勤",
            "飞书加班小时",
            "折算加班天数",
            "当月总出勤天数",
            "有效加班天数",
            "年假(天)",
            "调休(天)",
            "病假(天)",
            "事假(天)",
            "婚产丧假(天)",
            "其他假(天)",
            "合并项目提成/绩效",
            "合并项目额外发放",
            "跨线保留奖励标记",
            "核对变动状态",
            "异常提醒",
        ]
    )
    for row in rows:
        seg_text = "；".join(
            f"{line_zh.get(s.get('salary_line', ''), s.get('salary_line', ''))}"
            f"({s.get('effective_from', '')}~{s.get('effective_to', '')})"
            for s in (row.line_segments_json or [])
        )
        clean_flags = [
            flag.split(":", 1)[1] if ":" in flag and flag.split(":", 1)[0].isupper() else flag
            for flag in (row.anomaly_flags_json or [])
        ]
        writer.writerow(
            [
                month_start.strftime("%Y-%m"),
                cycle_status_zh.get(cycle.status, cycle.status),
                _csv_excel_text(row.employee_no or ""),
                _csv_safe(row.person_name or ""),
                emp_status_zh.get(row.employment_status or "", row.employment_status or "未知"),
                _csv_safe(row.department_name or ""),
                _csv_safe(row.position_name or ""),
                line_zh.get(row.salary_line, row.salary_line),
                _csv_safe(seg_text),
                format(_q2(row.required_work_days), "f"),
                format(_q3(row.project_attendance_days), "f"),
                format(_q3(row.discarded_project_attendance_days), "f"),
                format(_q3(row.feishu_workday_days), "f"),
                format(_q3(row.feishu_overtime_hours), "f"),
                format(_q4(row.converted_overtime_days), "f"),
                format(_q4(row.total_attendance_days), "f"),
                format(_q4(row.effective_overtime_days), "f"),
                format(_q3(row.leave_annual_days), "f"),
                format(_q3(row.leave_comp_off_days), "f"),
                format(_q3(row.leave_sick_days), "f"),
                format(_q3(row.leave_personal_days), "f"),
                format(_q3(row.leave_statutory_days), "f"),
                format(_q3(row.leave_other_days), "f"),
                format(_q2(row.project_performance_amount), "f"),
                format(_q2(row.project_extra_amount), "f"),
                "跨线保留奖励" if row.cross_line_reward_retained else "",
                diff_status_zh.get(row.diff_status or "UNCHANGED", row.diff_status or "未变动"),
                _csv_safe("；".join(clean_flags)),
            ]
        )

    raw_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
    digest = hashlib.sha256(raw_bytes).hexdigest()
    stamp = timezone.localtime(timezone.now(), SHANGHAI).strftime("%Y%m%d-%H%M%S")
    filename = f"attendance-fusion-{month_start.strftime('%Y-%m')}-{stamp}.csv"
    log = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_attendance_cycle.fusion_exported",
        object_type="payroll_attendance_cycle",
        object_id=cycle.pk,
        reason=(reason or f"导出 {month_start.strftime('%Y-%m')} 双线融合标准考勤底表")[:500],
        export_sha256=digest,
        detail={
            "month": month_start.strftime("%Y-%m"),
            "filename": filename,
            "row_count": len(rows),
            "sealed": cycle.status == PayrollAttendanceCycle.Status.SEALED,
        },
        public_action="payroll_attendance_cycle.fusion_exported",
        public_object_type="payroll_attendance_cycle",
        public_after={
            "month": month_start.strftime("%Y-%m"),
            "status": cycle.status,
            "version": cycle.version,
            "row_count": len(rows),
            "export_sha256": digest,
        },
    )
    return {
        "filename": filename,
        "content_csv": raw_bytes.decode("utf-8"),
        "row_count": len(rows),
        "export_sha256": digest,
        "audit_log_id": log.pk,
    }


def attendance_export_audit_replay(actor, *, audit_log_id: int) -> dict:
    """CLI 写操作结果回放：严禁落库/重放导出 CSV 原文，仅返回审计元信息与 SHA256。"""
    from ..models import PayrollSensitiveAuditLog

    require_payroll_permission(actor, PERM_VIEW_ATTENDANCE_FUSION)
    log = get_object_or_404(
        PayrollSensitiveAuditLog,
        pk=audit_log_id,
        action__in=(
            "payroll_attendance_cycle.verification_exported",
            "payroll_attendance_cycle.fusion_exported",
        ),
    )
    detail = log.detail_json if isinstance(log.detail_json, dict) else {}
    return {
        "filename": str(detail.get("filename") or ""),
        "content_csv": "",
        "row_count": int(detail.get("row_count") or 0),
        "export_sha256": log.export_sha256 or "",
        "audit_log_id": log.pk,
    }


def get_functional_attendance_import(actor, import_id: int) -> dict:
    """按主键只读查询一次职能线重读或历史离职补导批次（供 CLI 幂等回放）。"""
    require_payroll_permission(actor, PERM_VIEW_ATTENDANCE_FUSION)
    row = get_object_or_404(
        PayrollFunctionalAttendanceImport.objects.select_related("cycle"), pk=import_id
    )
    attach_user_names([row], id_field="actor_id", name_field="actor_name")
    return {
        "id": row.pk,
        "month": row.cycle.month.strftime("%Y-%m"),
        "source_kind": row.source_kind,
        "filename": row.filename or "",
        "file_sha256": row.file_sha256 or "",
        "row_count": row.row_count,
        "matched_count": row.matched_count,
        "error_count": row.error_count,
        "errors": row.errors_json if isinstance(row.errors_json, list) else [],
        "version": row.version,
        "note": row.note or "",
        "actor_name": getattr(row, "actor_name", None),
        "created_at": row.created_at.isoformat(),
    }


def get_attendance_push_log(actor, push_log_id: int) -> dict:
    """按主键只读查询异常/转正预警推送记录（供 CLI 幂等回放）。"""
    from ..models import PayrollAttendancePushLog

    require_payroll_permission(actor, PERM_VIEW_ATTENDANCE_FUSION)
    log = get_object_or_404(
        PayrollAttendancePushLog.objects.select_related("cycle"), pk=push_log_id
    )
    attach_user_names([log], id_field="actor_id", name_field="actor_name")
    return {
        "id": log.pk,
        "month": log.cycle.month.strftime("%Y-%m"),
        "push_kind": log.push_kind,
        "target_role_name": log.target_role_name,
        "recipient_count": log.recipient_count,
        "issue_count": log.issue_count,
        "status": log.status,
        "recipients": log.recipients_snapshot if isinstance(log.recipients_snapshot, list) else [],
        "failure_reason": log.failure_reason or "",
        "actor_name": getattr(log, "actor_name", None),
        "created_at": log.created_at.isoformat(),
    }


# ---------------------------------------------------------------------------
# Internal read-only handoff for Phase 1 Loop 2 (稳岗累计) & Phase 2 Payroll
# ---------------------------------------------------------------------------


def sealed_pay_inputs(row, sealed_at):
    """已封口行的共同供数契约；调用方先验证周期状态，不重复融合或折算加班。"""
    return {
        "person_id": row.person_id,
        "employee_no": row.employee_no or "",
        "salary_line": row.salary_line,
        "required_work_days": row.required_work_days,
        "total_attendance_days": row.total_attendance_days,
        "effective_overtime_days": row.effective_overtime_days,
        "project_performance_amount": row.project_performance_amount,
        "project_extra_amount": row.project_extra_amount,
        "cross_line_reward_retained": row.cross_line_reward_retained,
        "sealed_at": sealed_at,
    }


def sealed_attendance_fusion_for_month(month: str | date) -> dict[int, dict]:
    """供闭环二稳岗 50 天累计与第二批算薪单向只读读取已封口月份的每人总出勤（含加班）与奖励底表。"""
    month_start = parse_month_start(month)
    cycle = PayrollAttendanceCycle.objects.filter(
        month=month_start, status=PayrollAttendanceCycle.Status.SEALED
    ).first()
    if cycle is None:
        return {}
    return {
        row.person_id: sealed_pay_inputs(row, cycle.sealed_at) for row in cycle.fusion_rows.all()
    }
