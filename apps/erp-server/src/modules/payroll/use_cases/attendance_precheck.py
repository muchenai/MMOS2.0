"""MMOS 2.16.0 闭环三：项目线 PM 出勤新版 8 条强校验、培训补贴防重发强拦截与到期转正卡滞预警。

核心业务约束（对齐交付文档 §6.1 / §6.2）：
- 严格只读读取既有 PM 月度出勤表、项目专项激励审批表、培训补贴应发表
  （绝不回写 downstream_locked_at）、人员主库与飞书转正审批；
- 彻底废弃历史「工资天数」，全流程唯一采用「出勤总天数」；
- 严禁按工号用主库姓名静默覆盖提报姓名；严禁自动回填工号；严禁自动合并或修改主库记录；
- 所有可空字段（employment_status / employee_no / name / 快照等）统一做 `or ""` 兜底；
- 规则 8 身份证比对采用 `PayrollPersonIdentity.id_number_digest` 零明文摘要比对，不落明文。
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.db.models.fields.json import KeyTextTransform
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.models import (
    AttendanceMonth,
    AttendanceMonthChange,
    AttendanceMonthEffective,
    AttendanceMonthRow,
    Project,
    ProjectIncentivePlan,
)
from modules.hr.models import (
    CandidateNumberReservation,
    EmploymentAssignment,
    PendingOnboarding,
    Person,
)
from modules.iam.models import AuthorizationBinding, RoleProfile, UserPersonLink
from modules.iam.services import attach_user_names, user_display_names
from modules.integration.models import ApprovalDisplayMetadata, IntegrationInboxEvent
from modules.integration.services import (
    ProjectTableLocator,
    attendance_source_columns,
    hr_approval_codes_snapshot,
    inspect_attendance_sheet_structure,
)
from modules.organization.models import Organization

from ..models import (
    PayrollAttendanceCycle,
    PayrollAttendanceNotice,
    PayrollAttendancePrecheckIssue,
    PayrollAttendancePushLog,
    PayrollPersonIdentity,
    PayrollPersonProfile,
    TrainingSubsidyPayable,
)
from .close_crypto import fingerprint
from .payroll_access import (
    PERM_MANAGE_ATTENDANCE_FUSION,
    PERM_VIEW_ATTENDANCE_FUSION,
    require_payroll_permission,
)
from .payroll_audit import record_payroll_sensitive_audit

SHANGHAI = ZoneInfo("Asia/Shanghai")
TARGET_HR_ROLE_NAME = "人事运营与薪酬部负责人"

_INVALID_EMP_NO_RE = re.compile(r"^[\s\-/*#?？_~—–·.,，、\\|+]+$")
_PLACEHOLDER_EMP_NOS = frozenset({"无", "暂无", "空", "N/A", "NA", "NONE", "NULL", "未知"})
_TRAINING_REMARKS_KEYWORD = "培训天数"


def parse_month_start(month_text: str | date) -> date:
    if isinstance(month_text, date):
        return date(month_text.year, month_text.month, 1)
    cleaned = (month_text or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}", cleaned):
        raise HttpError(422, "归属月份格式必须为 YYYY-MM（例如 2026-11）")
    year, month = int(cleaned[:4]), int(cleaned[5:7])
    if not 1 <= month <= 12:
        raise HttpError(422, "归属月份不合法")
    return date(year, month, 1)


def _today_beijing() -> date:
    return timezone.localdate(timezone=SHANGHAI)


def _col_letter(index_1_based: int) -> str:
    n = index_1_based
    out = []
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out.append(chr(65 + rem))
    return "".join(reversed(out)) or "A"


def _to_decimal(value) -> Decimal | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError):
        return None
    return dec if dec.is_finite() else None


def _clean_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def _is_blank_or_symbol_emp_no(raw_value: str) -> bool:
    if not raw_value:
        return True
    if raw_value.upper() in _PLACEHOLDER_EMP_NOS:
        return True
    return bool(_INVALID_EMP_NO_RE.fullmatch(raw_value))


def _active_assignments_map(person_ids: list[int]) -> dict[int, EmploymentAssignment]:
    if not person_ids:
        return {}
    rows = (
        EmploymentAssignment.objects.filter(person_id__in=person_ids, status="ACTIVE")
        .select_related("organization", "position")
        .order_by("person_id", "-effective_from", "-assignment_id")
    )
    result: dict[int, EmploymentAssignment] = {}
    for row in rows:
        result.setdefault(row.person_id, row)
    return result


def _dept_pos_from_assignment(assign: EmploymentAssignment | None) -> tuple[str, str]:
    if assign is None:
        return "", ""
    dept = (
        (assign.organization.organization_name or "")
        if assign.organization_id
        else (assign.department_name_snapshot or "")
    )
    pos = (
        (assign.position.position_name or "")
        if assign.position_id
        else (assign.position_name_snapshot or "")
    )
    return dept, pos


_INVALID_CHANGE_STATUSES = ("CANCELLED", "REJECTED", "FAILED")


def _collect_pm_attendance_rows(
    month_start: date, *, for_seal: bool = False
) -> tuple[
    list[dict],
    list[AttendanceMonthChange],
    list[AttendanceMonthChange],
    list[AttendanceMonthEffective],
]:
    """封口与 PM 提报锁同一月表，并把核验过的有效行直接交给融合。"""
    month_qs = AttendanceMonth.objects.filter(month=month_start).select_related("owner_pm")
    if for_seal:
        month_qs = month_qs.select_for_update(of=("self",))
    months = list(month_qs.order_by("pk"))
    month_ids = [m.pk for m in months]
    if not month_ids:
        return [], [], [], []

    month_by_id = {m.pk: m for m in months}
    effective_rows = (
        AttendanceMonthEffective.objects.filter(month_id__in=month_ids)
        .select_related("month__owner_pm", "project", "department", "person", "row")
        .order_by("month_id", "row__ordinal", "pk")
    )

    latest_changes: list[AttendanceMonthChange] = []
    latest_change_by_month: dict[int, AttendanceMonthChange] = {}
    online_changes: list[AttendanceMonthChange] = []
    online_change_by_month: dict[int, AttendanceMonthChange] = {}
    for ch in (
        AttendanceMonthChange.objects.filter(month_id__in=month_ids)
        .exclude(status__in=_INVALID_CHANGE_STATUSES)
        .select_related("month__owner_pm")
        .order_by("month_id", "-submitted_at", "-pk")
    ):
        if ch.month_id not in latest_change_by_month:
            latest_change_by_month[ch.month_id] = ch
            latest_changes.append(ch)
        if ch.kind == "ONLINE" and ch.month_id not in online_change_by_month:
            online_change_by_month[ch.month_id] = ch
            online_changes.append(ch)

    collected: list[dict] = []
    seen_row_ids: set[int] = set()
    effective_keys: set[tuple[int, int | None, int | None]] = set()

    def _pack_row(
        *,
        row_obj: AttendanceMonthRow,
        owner_pm: Person | None,
        project: Project | None,
        department_name: str,
        values_dict: dict,
        is_effective: bool,
    ) -> dict:
        raw = row_obj.raw_values if isinstance(row_obj.raw_values, dict) else {}
        vals = values_dict if isinstance(values_dict, dict) else {}
        # 严格保留原始提报工号与姓名，绝不采用被主库静默覆盖后的名称
        submitted_emp_no = _clean_text(
            raw.get("employee_no") if "employee_no" in raw else row_obj.employee_no
        )
        submitted_name = _clean_text(raw.get("name") if "name" in raw else row_obj.name)
        submitted_project_code = _clean_text(
            raw.get("project_code")
            if "project_code" in raw
            else (project.project_code if project else "")
        )
        submitted_project_name = _clean_text(
            raw.get("project_name")
            if "project_name" in raw
            else (project.project_name if project else department_name)
        )
        submitted_manager = _clean_text(
            raw.get("project_manager")
            if "project_manager" in raw
            else (owner_pm.name if owner_pm else "")
        )
        # 彻底废弃 wage_days，仅读取 attendance_days（出勤总天数）
        att_raw = (
            raw.get("attendance_days")
            if "attendance_days" in raw and raw.get("attendance_days") not in (None, "")
            else vals.get("attendance_days")
        )
        # 封口消费生效值。原表填写正确也不能掩盖生效值缺失或为负。
        att_days = _to_decimal(att_raw)
        if is_effective and att_days is not None and att_days >= 0:
            att_raw = vals.get("attendance_days")
            att_days = _to_decimal(att_raw)
        perf_raw = (
            vals.get("performance_amount")
            if vals.get("performance_amount") not in (None, "")
            else raw.get("performance_amount")
        )
        extra_raw = (
            vals.get("extra_amount")
            if vals.get("extra_amount") not in (None, "")
            else raw.get("extra_amount")
        )
        remarks = _clean_text(
            vals.get("remarks") if vals.get("remarks") not in (None, "") else raw.get("remarks")
        )
        return {
            "row_id": row_obj.pk,
            "ordinal": row_obj.ordinal,
            "row_location": f"第{row_obj.ordinal}行",
            "owner_pm_id": owner_pm.pk if owner_pm else None,
            "owner_pm_name": (owner_pm.name or "") if owner_pm else submitted_manager,
            "project_id": project.pk if project else row_obj.project_id,
            "department_id": row_obj.department_id,
            "person_id": row_obj.person_id,
            "submitted_emp_no": submitted_emp_no,
            "submitted_name": submitted_name,
            "submitted_manager": submitted_manager or ((owner_pm.name or "") if owner_pm else ""),
            "project_code": submitted_project_code,
            "project_name": submitted_project_name,
            "attendance_days_raw": att_raw,
            "attendance_days": att_days,
            "performance_amount": _to_decimal(perf_raw),
            "extra_amount": _to_decimal(extra_raw),
            "remarks": remarks,
            "is_effective": is_effective,
        }

    active_rows = []
    for eff in effective_rows:
        seen_row_ids.add(eff.row_id)
        if eff.is_removed:
            continue
        active_rows.append(eff)
        effective_keys.add((eff.month_id, eff.person_id, eff.project_id))
        dept_name = (
            (eff.department.organization_name or "") if eff.department_id and eff.department else ""
        )
        packed = _pack_row(
            row_obj=eff.row,
            owner_pm=eff.month.owner_pm,
            project=eff.project,
            department_name=dept_name,
            values_dict=eff.values,
            is_effective=True,
        )
        packed["person_id"] = eff.person_id
        collected.append(packed)

    # 扫描最新有效变更中未入有效表的提报行（跳过已由有效行覆盖的同一人+项目，避免重复报警）
    change_ids = [ch.pk for ch in latest_changes]
    if change_ids:
        for row_obj in (
            AttendanceMonthRow.objects.filter(change_id__in=change_ids)
            .exclude(pk__in=seen_row_ids)
            .select_related("change__month__owner_pm", "project", "department")
            .order_by("change_id", "ordinal", "pk")
        ):
            if row_obj.action == "REMOVE":
                continue
            key = (row_obj.change.month_id, row_obj.person_id, row_obj.project_id)
            if (
                row_obj.person_id is not None
                and key in effective_keys
                and not (isinstance(row_obj.errors, list) and row_obj.errors)
            ):
                continue
            owner_pm = month_by_id[row_obj.change.month_id].owner_pm
            dept_name = (
                (row_obj.department.organization_name or "")
                if row_obj.department_id and row_obj.department
                else ""
            )
            collected.append(
                _pack_row(
                    row_obj=row_obj,
                    owner_pm=owner_pm,
                    project=row_obj.project,
                    department_name=dept_name,
                    values_dict=row_obj.values,
                    is_effective=False,
                )
            )

    return collected, latest_changes, online_changes, active_rows


def _online_source_digest(changes):
    return fingerprint([(ch.pk, ch.source_snapshot) for ch in changes])


def _scan_live_sheets_outside_tx(
    online_changes: list[AttendanceMonthChange], *, transport=None
) -> list[dict]:
    """在数据库事务锁外执行飞书源表表头与隐藏行列在线扫描，绝不静默吞错。"""
    results: list[dict] = []
    seen_locators: set[tuple[str, str, int | None]] = set()
    for ch in online_changes:
        snap = ch.source_snapshot if isinstance(ch.source_snapshot, dict) else {}
        locator_data = snap.get("locator")
        if not isinstance(locator_data, dict):
            continue
        pm = ch.month.owner_pm
        pm_id = pm.pk if pm else None
        pm_name = (pm.name or "") if pm else ""
        doc_id = str(locator_data.get("document_id") or "")
        tbl_id = str(locator_data.get("table_id") or "")
        dedup_key = (doc_id, tbl_id, pm_id)
        if dedup_key in seen_locators:
            continue
        seen_locators.add(dedup_key)
        sheet_title = _clean_text(snap.get("sheet_title") or snap.get("title") or tbl_id)
        spreadsheet_title = _clean_text(
            snap.get("spreadsheet_title") or snap.get("document_title") or doc_id
        )
        try:
            live = inspect_attendance_sheet_structure(
                ProjectTableLocator(**locator_data), transport=transport
            )
            results.append({"owner_pm_id": pm_id, "owner_pm_name": pm_name, **live})
        except Exception as exc:
            err_code = str(exc) or type(exc).__name__
            results.append(
                {
                    "owner_pm_id": pm_id,
                    "owner_pm_name": pm_name,
                    "document_id": doc_id,
                    "table_id": tbl_id,
                    "spreadsheet_title": spreadsheet_title or f"PM月度出勤表({pm_name})",
                    "sheet_title": sheet_title or ch.month.month.strftime("%Y-%m"),
                    "header_row": None,
                    "header_scan_status": "FAILED",
                    "header_scan_error": err_code,
                    "hidden_rows": [],
                    "hidden_columns": [],
                    "hidden_scan_status": "FAILED",
                    "hidden_scan_error": err_code,
                }
            )
    return results


def _check_rule1_and_rule6(
    changes: list[AttendanceMonthChange],
    *,
    online_changes: list[AttendanceMonthChange] | None = None,
    live_inspections: list[dict] | None = None,
    sheet_inspections: list[dict] | None = None,
) -> list[dict]:
    """规则 1（A3–J3 10 列模板表头校验）与规则 6（飞书源表全部隐藏行/隐藏列扫描）。"""
    standard_headers = attendance_source_columns()
    issues: list[dict] = []
    inspections: list[dict] = []

    live_keys = {
        (item.get("owner_pm_id"), item.get("document_id"), item.get("table_id"))
        for item in (live_inspections or [])
        if isinstance(item, dict)
    }
    for live in live_inspections or []:
        if isinstance(live, dict):
            inspections.append(live)

    source_changes = list(online_changes or []) + [
        ch for ch in changes if ch not in (online_changes or [])
    ]
    seen_change_ids: set[int] = set()
    for ch in source_changes:
        if ch.pk in seen_change_ids:
            continue
        seen_change_ids.add(ch.pk)
        snap = ch.source_snapshot if isinstance(ch.source_snapshot, dict) else {}
        pm = ch.month.owner_pm
        pm_id = pm.pk if pm else None
        pm_name = (pm.name or "") if pm else ""
        sheet_title = _clean_text(snap.get("sheet_title") or snap.get("title") or "")
        spreadsheet_title = _clean_text(
            snap.get("spreadsheet_title") or snap.get("document_title") or ""
        )
        loc = snap.get("locator") if isinstance(snap.get("locator"), dict) else {}
        if (pm_id, loc.get("document_id"), loc.get("table_id")) in live_keys:
            continue

        if "header_row" in snap or "hidden_rows" in snap or "hidden_columns" in snap:
            inspections.append(
                {
                    "owner_pm_id": pm_id,
                    "owner_pm_name": pm_name,
                    "spreadsheet_title": spreadsheet_title or f"PM月度出勤表({pm_name})",
                    "sheet_title": sheet_title or ch.month.month.strftime("%Y-%m"),
                    "header_row": snap.get("header_row"),
                    "hidden_rows": snap.get("hidden_rows") or [],
                    "hidden_columns": snap.get("hidden_columns") or [],
                }
            )
        elif ch.error_code in {
            "missing_attendance_columns",
            "invalid_attendance_headers",
            "attendance_headers_not_found",
        }:
            missing_cols = ch.missing_columns if isinstance(ch.missing_columns, list) else []
            issues.append(
                {
                    "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_1,
                    "severity": PayrollAttendancePrecheckIssue.Severity.BLOCKING,
                    "issue_type": "header_mismatch",
                    "owner_pm_id": pm_id,
                    "owner_pm_name": pm_name,
                    "row_location": "A3:J3",
                    "summary": (
                        f"PM {pm_name} 源表 A3–J3 标准表头校验失败（{ch.error_code}），"
                        "视为整表阻断异常"
                    ),
                    "details": {
                        "cell": "A3:J3",
                        "submitted_value": ", ".join(str(x) for x in missing_cols) or ch.error_code,
                        "standard_value": " | ".join(standard_headers),
                        "error_code": ch.error_code,
                        "sheet_title": sheet_title,
                    },
                }
            )

    for extra in sheet_inspections or []:
        if isinstance(extra, dict):
            inspections.append(extra)

    live_ids = {id(item) for item in live_inspections or []}
    online_digest = _online_source_digest(online_changes or []) if live_ids else None
    for item in inspections:
        first_issue = len(issues)
        pm_id = item.get("owner_pm_id")
        pm_name = _clean_text(item.get("owner_pm_name") or item.get("project_manager"))
        spreadsheet_title = _clean_text(
            item.get("spreadsheet_title") or item.get("document_id") or "飞书考勤源表"
        )
        sheet_title = _clean_text(item.get("sheet_title") or item.get("table_id") or "默认工作表")

        # 规则 1：逐格核对 A3–J3 标准 10 列及多余非空列（如废弃的「工资天数」）
        header_row = item.get("header_row")
        if item.get("header_scan_status") == "FAILED":
            err_code = _clean_text(item.get("header_scan_error") or "unknown_error")
            issues.append(
                {
                    "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_1,
                    "severity": PayrollAttendancePrecheckIssue.Severity.WARNING,
                    "issue_type": "header_scan_failed",
                    "owner_pm_id": pm_id,
                    "owner_pm_name": pm_name,
                    "row_location": "A3:J3",
                    "summary": (
                        f"飞书源表「{spreadsheet_title} / {sheet_title}」表头自动扫描失败"
                        f"（{err_code}），请人工复核 A3–J3 标准模板表头"
                    ),
                    "details": {
                        "cell": "A3:J3",
                        "submitted_value": f"扫描失败（{err_code}）",
                        "standard_value": " | ".join(standard_headers),
                        "spreadsheet_title": spreadsheet_title,
                        "sheet_title": sheet_title,
                        "owner_pm_name": pm_name,
                        "scan_error": err_code,
                    },
                }
            )
        elif isinstance(header_row, (list, tuple)):
            for idx, expected in enumerate(standard_headers):
                cell = f"{_col_letter(idx + 1)}3"
                submitted = header_row[idx] if idx < len(header_row) else ""
                submitted_str = "" if submitted is None else str(submitted)
                if submitted_str != expected:
                    issues.append(
                        {
                            "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_1,
                            "severity": PayrollAttendancePrecheckIssue.Severity.BLOCKING,
                            "issue_type": "header_mismatch",
                            "owner_pm_id": pm_id,
                            "owner_pm_name": pm_name,
                            "row_location": cell,
                            "summary": (
                                f"表头单元格 {cell} 与标准 10 列模板不一致"
                                f"（提交值：{submitted_str or '空'}，"
                                f"标准值：{expected.replace(chr(10), ' ')}）"
                            ),
                            "details": {
                                "cell": cell,
                                "submitted_value": submitted_str,
                                "standard_value": expected,
                                "spreadsheet_title": spreadsheet_title,
                                "sheet_title": sheet_title,
                                "owner_pm_name": pm_name,
                            },
                        }
                    )
            for idx in range(len(standard_headers), len(header_row)):
                submitted = header_row[idx]
                submitted_str = "" if submitted is None else str(submitted).strip()
                if submitted_str:
                    cell = f"{_col_letter(idx + 1)}3"
                    issues.append(
                        {
                            "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_1,
                            "severity": PayrollAttendancePrecheckIssue.Severity.BLOCKING,
                            "issue_type": "header_extra_column",
                            "owner_pm_id": pm_id,
                            "owner_pm_name": pm_name,
                            "row_location": cell,
                            "summary": (
                                f"表头 {cell} 存在超出标准 10 列模板的冗余列「{submitted_str}」"
                            ),
                            "details": {
                                "cell": cell,
                                "submitted_value": submitted_str,
                                "standard_value": "（标准模板仅限 A3–J3 共 10 列）",
                                "spreadsheet_title": spreadsheet_title,
                                "sheet_title": sheet_title,
                                "owner_pm_name": pm_name,
                            },
                        }
                    )

        # 规则 6：扫描全部隐藏行与隐藏列（无论是否含数据）
        if item.get("hidden_scan_status") == "FAILED":
            err_code = _clean_text(item.get("hidden_scan_error") or "unknown_error")
            issues.append(
                {
                    "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_6,
                    "severity": PayrollAttendancePrecheckIssue.Severity.WARNING,
                    "issue_type": "hidden_scan_failed",
                    "owner_pm_id": pm_id,
                    "owner_pm_name": pm_name,
                    "row_location": "整表",
                    "summary": (
                        f"飞书源表「{spreadsheet_title} / {sheet_title}」隐藏行列自动扫描失败"
                        f"（{err_code}），请人工核查是否存在隐藏行或隐藏列"
                    ),
                    "details": {
                        "spreadsheet_title": spreadsheet_title,
                        "sheet_title": sheet_title,
                        "owner_pm_name": pm_name,
                        "hidden_type": "源表扫描失败待复核",
                        "location": "整表",
                        "scan_error": err_code,
                    },
                }
            )
        for hidden_row in item.get("hidden_rows") or []:
            row_idx = int(hidden_row)
            loc = f"第{row_idx}行"
            issues.append(
                {
                    "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_6,
                    "severity": PayrollAttendancePrecheckIssue.Severity.BLOCKING,
                    "issue_type": "hidden_row",
                    "owner_pm_id": pm_id,
                    "owner_pm_name": pm_name,
                    "row_location": loc,
                    "summary": f"飞书源表「{spreadsheet_title} / {sheet_title}」存在隐藏行 {loc}",
                    "details": {
                        "spreadsheet_title": spreadsheet_title,
                        "sheet_title": sheet_title,
                        "owner_pm_name": pm_name,
                        "hidden_type": "隐藏行",
                        "location": loc,
                        "index": row_idx,
                    },
                }
            )
        for hidden_col in item.get("hidden_columns") or []:
            if isinstance(hidden_col, int):
                col_id = f"{_col_letter(hidden_col)}列"
                col_idx = hidden_col
            else:
                col_str = str(hidden_col).strip().upper()
                col_id = col_str if col_str.endswith("列") else f"{col_str}列"
                col_idx = col_str
            issues.append(
                {
                    "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_6,
                    "severity": PayrollAttendancePrecheckIssue.Severity.BLOCKING,
                    "issue_type": "hidden_col",
                    "owner_pm_id": pm_id,
                    "owner_pm_name": pm_name,
                    "row_location": col_id,
                    "summary": (
                        f"飞书源表「{spreadsheet_title} / {sheet_title}」存在隐藏列 {col_id}"
                    ),
                    "details": {
                        "spreadsheet_title": spreadsheet_title,
                        "sheet_title": sheet_title,
                        "owner_pm_name": pm_name,
                        "hidden_type": "隐藏列",
                        "location": col_id,
                        "index": col_idx,
                    },
                }
            )

        if id(item) in live_ids:
            for issue in issues[first_issue:]:
                issue["details"]["online_source_digest"] = online_digest

    return issues


def _training_subsidy_blocked_identities() -> tuple[dict[int, dict], dict[str, dict]]:
    """只读采集已触发培训补贴（淘汰/放弃等）人员集合；严禁修改 downstream_locked_at。"""
    payables = list(
        TrainingSubsidyPayable.objects.select_related("candidate")
        .filter(Q(amount__gt=0) | Q(days__gt=0))
        .order_by("pk")
    )
    if not payables:
        return {}, {}

    candidate_ids = [p.candidate_id for p in payables]
    source_keys = [
        p.candidate.source_key
        for p in payables
        if p.candidate_id and p.candidate and p.candidate.source_key
    ]

    reservations_by_key: dict[str, CandidateNumberReservation] = {}
    if source_keys:
        for res in CandidateNumberReservation.objects.filter(source_key__in=source_keys):
            if res.source_key:
                reservations_by_key[res.source_key] = res

    candidate_id_set = set(candidate_ids)
    candidate_id_strs = [str(cid) for cid in candidate_ids]
    onboarding_by_cand: dict[int, PendingOnboarding] = {}
    if candidate_id_strs:
        for case in (
            PendingOnboarding.objects.filter(person_id__isnull=False)
            .annotate(
                local_cand_text=KeyTextTransform("local_training_candidate_id", "details"),
                legacy_cand_text=KeyTextTransform("candidate_id", "details"),
            )
            .filter(
                Q(local_cand_text__in=candidate_id_strs) | Q(legacy_cand_text__in=candidate_id_strs)
            )
            .only("pk", "person_id", "details")
        ):
            det = case.details if isinstance(case.details, dict) else {}
            raw_cid = det.get("local_training_candidate_id")
            if raw_cid in (None, ""):
                raw_cid = det.get("candidate_id")
            try:
                cid = int(raw_cid)
            except (TypeError, ValueError):
                continue
            if cid in candidate_id_set:
                onboarding_by_cand[cid] = case

    by_person_id: dict[int, dict] = {}
    by_emp_no: dict[str, dict] = {}
    for p in payables:
        cand = p.candidate
        det = cand.details if cand and isinstance(cand.details, dict) else {}
        res = reservations_by_key.get(cand.source_key) if cand and cand.source_key else None
        ob = onboarding_by_cand.get(p.candidate_id)
        person_id = (
            (res.person_id if res and res.person_id else None)
            or (ob.person_id if ob and ob.person_id else None)
            or (det.get("person_id") if isinstance(det.get("person_id"), int) else None)
        )
        emp_no = _clean_text(
            (res.employee_no if res and res.employee_no else "")
            or det.get("employee_no")
            or det.get("emp_no")
            or ""
        )
        info = {
            "candidate_id": p.candidate_id,
            "basis": p.basis,
            "days": format(p.days.normalize(), "f"),
            "amount": format(p.amount.quantize(Decimal("0.01")), "f"),
            "candidate_name": _clean_text(det.get("name") or ""),
            "employee_no": emp_no,
            "person_id": person_id,
        }
        if person_id:
            by_person_id[person_id] = info
        if emp_no:
            by_emp_no[emp_no] = info

    return by_person_id, by_emp_no


_NON_FULLTIME_TYPE_FILTERS = (
    Q(person__employment_type__icontains="INTERN")
    | Q(person__employment_type__icontains="实习")
    | Q(person__employment_type__icontains="PART_TIME")
    | Q(person__employment_type__icontains="兼职")
    | Q(person__employment_type__icontains="OUTSOURCE")
    | Q(person__employment_type__icontains="外包")
    | Q(person__employment_type__icontains="TEMP")
    | Q(person__employment_type__icontains="临时")
    | Q(person__employment_type__icontains="劳务")
)


def _check_probation_stalled_warnings(as_of: date) -> list[dict]:
    """§6.2 到期转正审批卡滞预警：巡检预计转正日已到/已过但飞书审批未发起或卡滞的全职试用员。"""
    profiles = list(
        PayrollPersonProfile.objects.filter(
            is_probation=True,
            probation_end_date__isnull=False,
            probation_end_date__lte=as_of,
            person__employment_status="EMPLOYED",
        )
        .exclude(_NON_FULLTIME_TYPE_FILTERS)
        .select_related("person", "person__manager", "payroll_entity")
        .order_by("probation_end_date", "person_id")
    )
    if not profiles:
        return []

    person_ids = [p.person_id for p in profiles]
    assignments = _active_assignments_map(person_ids)
    approval_codes = hr_approval_codes_snapshot()
    probation_code = approval_codes.get("PROBATION_CONVERSION", "")

    # 读取已同步的飞书转正审批记录
    approvals_by_person: dict[int, list[dict]] = defaultdict(list)
    if probation_code:
        metas = (
            ApprovalDisplayMetadata.objects.filter(
                approval_code=probation_code,
                person_mapping__person_id__in=person_ids,
            )
            .select_related("person_mapping", "source_event")
            .order_by("-updated_at", "-pk")
        )
        for meta in metas:
            pid = meta.person_mapping.person_id if meta.person_mapping_id else None
            if not pid:
                continue
            ev = meta.source_event
            status = (ev.approval_status or "") if ev else ""
            det = ev.details if ev and isinstance(ev.details, dict) else {}
            current_node = _clean_text(
                det.get("current_node")
                or det.get("pending_node")
                or det.get("current_approver_role")
                or ""
            )
            approvals_by_person[pid].append(
                {
                    "instance_code": meta.instance_code,
                    "serial_number": meta.serial_number or "",
                    "approval_status": status.upper(),
                    "current_node": current_node,
                }
            )
        # 兜底：仅按目标员工 person_id 精确过滤 IntegrationInboxEvent（严禁全表扫历史事件）
        seen_instances = {
            row["instance_code"] for rows in approvals_by_person.values() for row in rows
        }
        inbox_events = (
            IntegrationInboxEvent.objects.filter(
                approval_code=probation_code,
                details__person_id__in=person_ids,
            )
            .exclude(instance_code__in=seen_instances)
            .order_by("-occurred_at", "-pk")
        )
        for ev in inbox_events:
            if not ev.instance_code or ev.instance_code in seen_instances:
                continue
            det = ev.details if isinstance(ev.details, dict) else {}
            pid = det.get("person_id")
            if isinstance(pid, int) and pid in person_ids:
                approvals_by_person[pid].append(
                    {
                        "instance_code": ev.instance_code,
                        "serial_number": _clean_text(det.get("serial_number")),
                        "approval_status": (ev.approval_status or "").upper(),
                        "current_node": _clean_text(
                            det.get("current_node") or det.get("pending_node") or ""
                        ),
                    }
                )

    issues: list[dict] = []
    for prof in profiles:
        person = prof.person
        records = approvals_by_person.get(person.pk, [])
        if any(r["approval_status"] == "APPROVED" for r in records):
            continue
        assign = assignments.get(person.pk)
        dept_name, pos_name = _dept_pos_from_assignment(assign)
        pm_person = person.manager
        pm_name = (pm_person.name or "") if pm_person else ""
        overdue_days = (as_of - prof.probation_end_date).days
        in_progress = next(
            (
                r
                for r in records
                if r["approval_status"] in {"PENDING", "IN_PROGRESS", "PROCESSING"}
            ),
            None,
        )
        if in_progress:
            stuck_node = in_progress["current_node"] or "审批进行中（待查当前节点）"
            issue_type = "probation_stuck_at_pm"
            summary = (
                f"{person.name or ''}（{person.employee_no or ''}）预计转正日 "
                f"{prof.probation_end_date.isoformat()}（已超期 {overdue_days} 天），"
                f"飞书转正审批处于「{stuck_node}」未完结"
            )
        else:
            stuck_node = "尚未发起飞书转正审批"
            issue_type = "probation_not_started"
            summary = (
                f"{person.name or ''}（{person.employee_no or ''}）预计转正日 "
                f"{prof.probation_end_date.isoformat()}（已超期 {overdue_days} 天），"
                "飞书转正审批尚未发起"
            )
        issues.append(
            {
                "rule_code": PayrollAttendancePrecheckIssue.RuleCode.PROBATION_STALLED,
                "severity": PayrollAttendancePrecheckIssue.Severity.WARNING,
                "issue_type": issue_type,
                "owner_pm_id": pm_person.pk if pm_person else None,
                "owner_pm_name": pm_name,
                "person_id": person.pk,
                "employee_no": person.employee_no or "",
                "employee_name": person.name or "",
                "summary": summary,
                "details": {
                    "person_id": person.pk,
                    "employee_no": person.employee_no or "",
                    "person_name": person.name or "",
                    "department_name": dept_name,
                    "position_name": pos_name,
                    "probation_end_date": prof.probation_end_date.isoformat(),
                    "overdue_days": overdue_days,
                    "stuck_node": stuck_node,
                    "pm_name": pm_name,
                    "instance_code": in_progress["instance_code"] if in_progress else "",
                    "serial_number": in_progress["serial_number"] if in_progress else "",
                    "approval_status": in_progress["approval_status"]
                    if in_progress
                    else "NOT_STARTED",
                },
            }
        )
    return issues


def run_attendance_precheck(
    actor,
    *,
    month: str | date,
    sheet_inspections: list[dict] | None = None,
    scan_live_sheets: bool = False,
    as_of: date | None = None,
    transport=None,
) -> dict:
    """执行闭环三新版 8 条出勤校验、培训补贴防重发强拦截与到期转正卡滞预警。

    在线扫描飞书源表（规则 1/6）在数据库事务锁外执行，避免长 HTTP I/O 阻塞行锁。
    """
    user = require_payroll_permission(actor, PERM_MANAGE_ATTENDANCE_FUSION)
    month_start = parse_month_start(month)
    check_date = as_of or _today_beijing()

    if PayrollAttendanceCycle.objects.filter(
        month=month_start, status=PayrollAttendanceCycle.Status.SEALED
    ).exists():
        raise HttpError(409, "当月双线考勤已封口，不可重新执行初检")

    live_inspections: list[dict] = []
    scanned_digest = None
    if scan_live_sheets:
        _, _, pre_online_changes, _ = _collect_pm_attendance_rows(month_start)
        scanned_digest = _online_source_digest(pre_online_changes)
        live_inspections = _scan_live_sheets_outside_tx(pre_online_changes, transport=transport)

    return _persist_attendance_precheck(
        user,
        month_start=month_start,
        check_date=check_date,
        live_inspections=live_inspections,
        scanned_digest=scanned_digest,
        sheet_inspections=sheet_inspections,
    )


def _evaluate_pm_attendance(
    month_start: date,
    rows: list[dict],
    changes: list[AttendanceMonthChange],
    online_changes: list[AttendanceMonthChange],
    *,
    live_inspections: list[dict] | None = None,
    sheet_inspections: list[dict] | None = None,
) -> list[dict]:
    """预检和封口共用同一套本地规则，不写入预检批次或触发飞书请求。"""
    raw_issues = _check_rule1_and_rule6(
        changes,
        online_changes=online_changes,
        live_inspections=live_inspections,
        sheet_inspections=sheet_inspections,
    )
    if not rows:
        return raw_issues

    # 预加载主库人员（按工号 & 按姓名索引）
    all_people = list(
        Person.objects.only(
            "person_id",
            "employee_no",
            "name",
            "employment_status",
            "hire_date",
            "probation_start_date",
        ).order_by("pk")
    )
    person_by_emp_no: dict[str, Person] = {}
    people_by_name: dict[str, list[Person]] = defaultdict(list)
    for p in all_people:
        emp = _clean_text(p.employee_no)
        if emp:
            person_by_emp_no[emp] = p
        pname = _clean_text(p.name)
        if pname:
            people_by_name[pname].append(p)

    # 预加载已生效的项目专项激励方案审批表（规则 5）
    approved_incentives = list(
        ProjectIncentivePlan.objects.filter(is_current=True, source_status="APPROVED").only(
            "pk", "project_id", "source_project_name"
        )
    )
    incentive_project_ids = {p.project_id for p in approved_incentives if p.project_id}
    incentive_project_names = {
        _clean_text(p.source_project_name).casefold()
        for p in approved_incentives
        if _clean_text(p.source_project_name)
    }

    # 预加载同名多工号所需身份摘要与任职信息（规则 8）
    multi_name_person_ids = [
        p.pk
        for group in people_by_name.values()
        if len([x for x in group if _clean_text(x.employee_no)]) >= 2
        for p in group
    ]
    identities_by_pid: dict[int, PayrollPersonIdentity] = (
        {
            ident.person_id: ident
            for ident in PayrollPersonIdentity.objects.filter(
                person_id__in=multi_name_person_ids
            ).only("person_id", "id_number_digest", "id_number_masked")
        }
        if multi_name_person_ids
        else {}
    )
    multi_assignments = _active_assignments_map(multi_name_person_ids)

    # 预加载培训补贴防重发名单（只读，绝不回写）
    subsidy_by_pid, subsidy_by_emp = _training_subsidy_blocked_identities()

    for row in rows:
        emp_no = row["submitted_emp_no"]
        sub_name = row["submitted_name"]
        pm_id = row["owner_pm_id"]
        pm_name = row["owner_pm_name"]
        proj_id = row["project_id"]
        proj_code = row["project_code"]
        proj_name = row["project_name"]
        row_loc = row["row_location"]

        # 规则 7 & 规则 2：员工编号为空/空格/特殊符号 vs 工号主库姓名一致性
        if _is_blank_or_symbol_emp_no(emp_no):
            name_matches = [
                p for p in people_by_name.get(sub_name, []) if _clean_text(p.employee_no)
            ]
            # 规则 2：工号为空但姓名可匹配
            if emp_no == "" and name_matches:
                raw_issues.append(
                    {
                        "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_2,
                        "severity": PayrollAttendancePrecheckIssue.Severity.BLOCKING,
                        "issue_type": "emp_no_blank_matched",
                        "owner_pm_id": pm_id,
                        "owner_pm_name": pm_name,
                        "project_id": proj_id,
                        "row_location": row_loc,
                        "employee_no": emp_no,
                        "employee_name": sub_name,
                        "project_code": proj_code,
                        "project_name": proj_name,
                        "summary": (
                            f"{row_loc}「{sub_name}」未填员工编号，"
                            f"但人员主库可按姓名匹配到 {len(name_matches)} 条记录"
                        ),
                        "details": {
                            "submitted_employee_no": emp_no,
                            "submitted_name": sub_name,
                            "exception_type": "编号为空但姓名可匹配",
                            "match_count": len(name_matches),
                        },
                    }
                )
            # 规则 7：空/空格/特殊符号按姓名反查，唯一匹配输出建议工号（不自动回填）
            if len(name_matches) == 1:
                matched = name_matches[0]
                raw_issues.append(
                    {
                        "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_7,
                        "severity": PayrollAttendancePrecheckIssue.Severity.BLOCKING,
                        "issue_type": "emp_no_invalid_unique_match",
                        "owner_pm_id": pm_id,
                        "owner_pm_name": pm_name,
                        "person_id": matched.pk,
                        "project_id": proj_id,
                        "row_location": row_loc,
                        "employee_no": emp_no,
                        "employee_name": sub_name,
                        "project_code": proj_code,
                        "project_name": proj_name,
                        "summary": (
                            f"{row_loc}「{sub_name}」员工编号无效（{emp_no or '空'}），"
                            f"主库唯一匹配建议工号：{matched.employee_no or ''}"
                            "（仅供人工补正，系统不自动回填）"
                        ),
                        "details": {
                            "submitted_employee_no": emp_no,
                            "submitted_name": sub_name,
                            "suggested_employee_no": matched.employee_no or "",
                            "matched_person_id": matched.pk,
                            "matched_employment_status": matched.employment_status or "",
                            "auto_backfill": False,
                            "verdict": "唯一匹配（供人工补正）",
                        },
                    }
                )
            else:
                raw_issues.append(
                    {
                        "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_7,
                        "severity": PayrollAttendancePrecheckIssue.Severity.BLOCKING,
                        "issue_type": "emp_no_invalid_manual_review",
                        "owner_pm_id": pm_id,
                        "owner_pm_name": pm_name,
                        "project_id": proj_id,
                        "row_location": row_loc,
                        "employee_no": emp_no,
                        "employee_name": sub_name,
                        "project_code": proj_code,
                        "project_name": proj_name,
                        "summary": (
                            f"{row_loc}「{sub_name or '未填姓名'}」员工编号无效"
                            f"（{emp_no or '空'}），主库匹配数={len(name_matches)}，待人工核验"
                        ),
                        "details": {
                            "submitted_employee_no": emp_no,
                            "submitted_name": sub_name,
                            "suggested_employee_no": "",
                            "match_count": len(name_matches),
                            "candidate_employee_nos": [
                                p.employee_no or "" for p in name_matches[:10]
                            ],
                            "auto_backfill": False,
                            "verdict": "待人工核验",
                        },
                    }
                )
            matched_person = None
        else:
            matched_person = person_by_emp_no.get(emp_no)
            if matched_person is None:
                raw_issues.append(
                    {
                        "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_2,
                        "severity": PayrollAttendancePrecheckIssue.Severity.BLOCKING,
                        "issue_type": "emp_no_not_found",
                        "owner_pm_id": pm_id,
                        "owner_pm_name": pm_name,
                        "project_id": proj_id,
                        "row_location": row_loc,
                        "employee_no": emp_no,
                        "employee_name": sub_name,
                        "project_code": proj_code,
                        "project_name": proj_name,
                        "summary": (
                            f"{row_loc} 员工编号「{emp_no}」"
                            f"（提报姓名：{sub_name}）在人员主库不存在"
                        ),
                        "details": {
                            "submitted_employee_no": emp_no,
                            "submitted_name": sub_name,
                            "master_name": "",
                            "exception_type": "编号不存在",
                        },
                    }
                )
            elif (matched_person.name or "").strip() != sub_name:
                raw_issues.append(
                    {
                        "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_2,
                        "severity": PayrollAttendancePrecheckIssue.Severity.BLOCKING,
                        "issue_type": "emp_no_name_mismatch",
                        "owner_pm_id": pm_id,
                        "owner_pm_name": pm_name,
                        "person_id": matched_person.pk,
                        "project_id": proj_id,
                        "row_location": row_loc,
                        "employee_no": emp_no,
                        "employee_name": sub_name,
                        "project_code": proj_code,
                        "project_name": proj_name,
                        "summary": (
                            f"{row_loc} 工号「{emp_no}」提报姓名「{sub_name}」与主库姓名"
                            f"「{matched_person.name or ''}」不一致（严禁静默覆盖）"
                        ),
                        "details": {
                            "submitted_employee_no": emp_no,
                            "submitted_name": sub_name,
                            "master_name": matched_person.name or "",
                            "exception_type": "编号与姓名不匹配",
                            "silent_overwrite_forbidden": True,
                        },
                    }
                )
            else:
                # 规则 8：按工号定位姓名后核查主库同名多工号（17 项完整明细 + 三态判定）
                same_name_peers = [
                    p
                    for p in people_by_name.get(matched_person.name or "", [])
                    if _clean_text(p.employee_no)
                ]
                if len(same_name_peers) >= 2:
                    sub_ident = identities_by_pid.get(matched_person.pk)
                    sub_hash = sub_ident.id_number_digest if sub_ident else ""
                    sub_masked = sub_ident.id_number_masked if sub_ident else ""
                    sub_dept, sub_pos = _dept_pos_from_assignment(
                        multi_assignments.get(matched_person.pk)
                    )
                    sub_hire = (
                        (
                            matched_person.hire_date or matched_person.probation_start_date
                        ).isoformat()
                        if (matched_person.hire_date or matched_person.probation_start_date)
                        else ""
                    )

                    active_emp_nos = [
                        p.employee_no or ""
                        for p in same_name_peers
                        if (p.employment_status or "") == "EMPLOYED"
                    ]
                    peer_records = []
                    same_id_peers: list[Person] = [matched_person]
                    other_id_peers: list[Person] = []
                    unknown_id_peers: list[Person] = []
                    for peer in same_name_peers:
                        p_ident = identities_by_pid.get(peer.pk)
                        p_hash = p_ident.id_number_digest if p_ident else ""
                        if peer.pk != matched_person.pk:
                            if sub_hash and p_hash:
                                if p_hash == sub_hash:
                                    same_id_peers.append(peer)
                                else:
                                    other_id_peers.append(peer)
                            else:
                                unknown_id_peers.append(peer)
                            p_dept, p_pos = _dept_pos_from_assignment(
                                multi_assignments.get(peer.pk)
                            )
                            peer_records.append(
                                {
                                    "person_id": peer.pk,
                                    "employee_no": peer.employee_no or "",
                                    "employment_status": peer.employment_status or "",
                                    "department_name": p_dept,
                                    "position_name": p_pos,
                                    "id_number_masked": p_ident.id_number_masked if p_ident else "",
                                }
                            )

                    same_id_active_nos = [
                        p.employee_no or ""
                        for p in same_id_peers
                        if (p.employment_status or "") == "EMPLOYED"
                    ]
                    # 优先判定提交人自身身份证号组内的在职/历史编号状态（防第三人冲淡）
                    if not sub_hash or (len(same_id_peers) <= 1 and unknown_id_peers):
                        id_result = "UNKNOWN_ID"
                        tri_verdict = "SAME_PERSON_UNCONFIRMED_ERROR"
                        sev = PayrollAttendancePrecheckIssue.Severity.BLOCKING
                        itype = "same_name_inactive_emp_no"
                        msg = (
                            f"{row_loc}「{sub_name}」（{emp_no}）存在 "
                            f"{len(same_name_peers)} 个同名工号且身份证号缺失无法确认，阻断待核验"
                        )
                    elif len(same_id_peers) >= 2:
                        if same_id_active_nos:
                            if (matched_person.employment_status or "") != "EMPLOYED":
                                id_result = "SAME_ID"
                                tri_verdict = "SAME_PERSON_NON_ACTIVE_ERROR"
                                sev = PayrollAttendancePrecheckIssue.Severity.BLOCKING
                                itype = "same_name_inactive_emp_no"
                                active_nos_text = ", ".join(same_id_active_nos)
                                msg = (
                                    f"{row_loc}「{sub_name}」（{emp_no}）身份证号一致，"
                                    f"但未使用主库在职编号（在职编号：{active_nos_text}）"
                                )
                            elif other_id_peers or unknown_id_peers:
                                id_result = "DIFFERENT_ID" if other_id_peers else "UNKNOWN_ID"
                                tri_verdict = "DIFFERENT_ID_MANUAL_REVIEW"
                                sev = PayrollAttendancePrecheckIssue.Severity.WARNING
                                itype = "same_name_diff_id_manual"
                                peer_cnt = len(same_name_peers)
                                msg = (
                                    f"{row_loc}「{sub_name}」（{emp_no}）本人已用在职编号，"
                                    f"但主库另存在其他同名员工（共 {peer_cnt} 个工号），"
                                    "请人工核验确认（严禁自动合并主库）"
                                )
                            else:
                                id_result = "SAME_ID"
                                tri_verdict = "SAME_PERSON_ACTIVE_OK"
                                sev = PayrollAttendancePrecheckIssue.Severity.NORMAL
                                itype = "same_name_active_emp_no_ok"
                                msg = (
                                    f"{row_loc}「{sub_name}」（{emp_no}）存在历史同名工号，身份证号一致"
                                    "且已使用主库在职编号（正常不报警）"
                                )
                        else:
                            # 同身份证所有编号均已离职：匹配最近生效编号转人工核验
                            def _peer_sort_key(peer_obj: Person):
                                assign = multi_assignments.get(peer_obj.pk)
                                end_dt = (
                                    assign.effective_to
                                    if assign and assign.effective_to
                                    else date.min
                                )
                                start_dt = (
                                    peer_obj.hire_date or peer_obj.probation_start_date or date.min
                                )
                                return (end_dt, start_dt, peer_obj.pk)

                            latest_peer = max(same_id_peers, key=_peer_sort_key)
                            matched_assign = multi_assignments.get(matched_person.pk)
                            matched_end = (
                                matched_assign.effective_to
                                if matched_assign and matched_assign.effective_to
                                else None
                            )
                            if matched_person.pk == latest_peer.pk and (
                                matched_end is None or matched_end >= month_start
                            ):
                                id_result = "SAME_ID"
                                tri_verdict = "SAME_PERSON_RESIGNED_MANUAL_REVIEW"
                                sev = PayrollAttendancePrecheckIssue.Severity.WARNING
                                itype = "same_name_resigned_manual"
                                msg = (
                                    f"{row_loc}「{sub_name}」（{emp_no}）同名历史记录均已离职，"
                                    "当前提报为最近生效编号，请人工核验确认"
                                )
                            else:
                                id_result = "SAME_ID"
                                tri_verdict = "SAME_PERSON_NON_ACTIVE_ERROR"
                                sev = PayrollAttendancePrecheckIssue.Severity.BLOCKING
                                itype = "same_name_inactive_emp_no"
                                latest_no = latest_peer.employee_no or "无"
                                msg = (
                                    f"{row_loc}「{sub_name}」（{emp_no}）身份证号一致，"
                                    f"但未使用最近生效编号（建议核对：{latest_no}）"
                                )
                    else:
                        id_result = "DIFFERENT_ID"
                        tri_verdict = "DIFFERENT_ID_MANUAL_REVIEW"
                        sev = PayrollAttendancePrecheckIssue.Severity.WARNING
                        itype = "same_name_diff_id_manual"
                        msg = (
                            f"{row_loc}「{sub_name}」（{emp_no}）主库存在 "
                            f"{len(same_name_peers)} 个同名工号且身份证号不同，"
                            "转人工核验（严禁自动合并主库）"
                        )

                    # 规则 8：严格输出 17 项完整明细（无论身份证是否相同均输出）
                    rule8_details = {
                        "submitted_employee_no": emp_no,
                        "submitted_name": sub_name,
                        "owner_pm_name": pm_name,
                        "project_code": proj_code,
                        "project_name": proj_name,
                        "row_location": row_loc,
                        "submitted_person_id": matched_person.pk,
                        "submitted_employment_status": matched_person.employment_status or "",
                        "submitted_department": sub_dept,
                        "submitted_position": sub_pos,
                        "submitted_hire_date": sub_hire,
                        "submitted_id_masked": sub_masked,
                        "same_name_count": len(same_name_peers),
                        "active_employee_nos": active_emp_nos,
                        "peer_records": peer_records,
                        "id_comparison_result": id_result,
                        "tri_state_verdict": tri_verdict,
                    }
                    raw_issues.append(
                        {
                            "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_8,
                            "severity": sev,
                            "issue_type": itype,
                            "owner_pm_id": pm_id,
                            "owner_pm_name": pm_name,
                            "person_id": matched_person.pk,
                            "project_id": proj_id,
                            "row_location": row_loc,
                            "employee_no": emp_no,
                            "employee_name": sub_name,
                            "project_code": proj_code,
                            "project_name": proj_name,
                            "summary": msg,
                            "details": rule8_details,
                        }
                    )

        # 规则 3：凡填写项目名称的行必须同时填写项目编号（覆盖旧版部门归集允许为空写法）
        if proj_name and not proj_code:
            raw_issues.append(
                {
                    "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_3,
                    "severity": PayrollAttendancePrecheckIssue.Severity.BLOCKING,
                    "issue_type": "missing_project_code",
                    "owner_pm_id": pm_id,
                    "owner_pm_name": pm_name,
                    "person_id": matched_person.pk if matched_person else row["person_id"],
                    "project_id": proj_id,
                    "row_location": row_loc,
                    "employee_no": emp_no,
                    "employee_name": sub_name,
                    "project_code": "",
                    "project_name": proj_name,
                    "summary": f"{row_loc} 填写了项目/归属名称「{proj_name}」但未填写项目编号",
                    "details": {
                        "manager_name": row["submitted_manager"],
                        "project_name": proj_name,
                        "project_code": "",
                    },
                }
            )

        # 规则 4：出勤总天数非空且不可为负数 + 备注含「培训天数」人工复核提醒
        if row["attendance_days"] is None:
            raw_issues.append(
                {
                    "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_4,
                    "severity": PayrollAttendancePrecheckIssue.Severity.BLOCKING,
                    "issue_type": "attendance_days_empty",
                    "owner_pm_id": pm_id,
                    "owner_pm_name": pm_name,
                    "person_id": matched_person.pk if matched_person else row["person_id"],
                    "project_id": proj_id,
                    "row_location": row_loc,
                    "employee_no": emp_no,
                    "employee_name": sub_name,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "summary": f"{row_loc}「{sub_name}」出勤总天数为空（阻断异常）",
                    "details": {
                        "attendance_days_raw": row["attendance_days_raw"],
                        "remarks": row["remarks"],
                    },
                }
            )
        elif row["attendance_days"] < Decimal("0"):
            raw_issues.append(
                {
                    "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_4,
                    "severity": PayrollAttendancePrecheckIssue.Severity.BLOCKING,
                    "issue_type": "attendance_days_negative",
                    "owner_pm_id": pm_id,
                    "owner_pm_name": pm_name,
                    "person_id": matched_person.pk if matched_person else row["person_id"],
                    "project_id": proj_id,
                    "row_location": row_loc,
                    "employee_no": emp_no,
                    "employee_name": sub_name,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "summary": (
                        f"{row_loc}「{sub_name}」出勤总天数为负数"
                        f"（{row['attendance_days_raw']}），阻断异常"
                    ),
                    "details": {
                        "attendance_days_raw": row["attendance_days_raw"],
                        "remarks": row["remarks"],
                    },
                }
            )
        if _TRAINING_REMARKS_KEYWORD in row["remarks"]:
            raw_issues.append(
                {
                    "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_4,
                    "severity": PayrollAttendancePrecheckIssue.Severity.WARNING,
                    "issue_type": "remarks_training_days",
                    "owner_pm_id": pm_id,
                    "owner_pm_name": pm_name,
                    "person_id": matched_person.pk if matched_person else row["person_id"],
                    "project_id": proj_id,
                    "row_location": row_loc,
                    "employee_no": emp_no,
                    "employee_name": sub_name,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "summary": f"{row_loc}「{sub_name}」备注包含「培训天数」，请人工复核",
                    "details": {
                        "attendance_days": (
                            format(row["attendance_days"], "f")
                            if row["attendance_days"] is not None
                            else ""
                        ),
                        "remarks": row["remarks"],
                    },
                }
            )

        # 规则 5：提成金额 > 0 校验项目专项激励方案审批表（ProjectIncentivePlan）
        perf = row["performance_amount"]
        if perf is not None and perf > Decimal("0"):
            has_plan = (proj_id is not None and proj_id in incentive_project_ids) or (
                bool(proj_name) and proj_name.casefold() in incentive_project_names
            )
            if not has_plan:
                raw_issues.append(
                    {
                        "rule_code": PayrollAttendancePrecheckIssue.RuleCode.RULE_5,
                        "severity": PayrollAttendancePrecheckIssue.Severity.BLOCKING,
                        "issue_type": "incentive_plan_unmatched",
                        "owner_pm_id": pm_id,
                        "owner_pm_name": pm_name,
                        "person_id": matched_person.pk if matched_person else row["person_id"],
                        "project_id": proj_id,
                        "row_location": row_loc,
                        "employee_no": emp_no,
                        "employee_name": sub_name,
                        "project_code": proj_code,
                        "project_name": proj_name,
                        "summary": (
                            f"{row_loc} 项目「{proj_name or proj_code}」填报提成金额 "
                            f"{format(perf.quantize(Decimal('0.01')), 'f')} 元，"
                            "未匹配到已生效的项目专项激励方案审批表"
                        ),
                        "details": {
                            "project_code": proj_code,
                            "project_name": proj_name,
                            "performance_amount": format(perf.quantize(Decimal("0.01")), "f"),
                        },
                    }
                )

        # §6.2 培训补贴防重发强拦截（只读交叉比对，绝不回写 downstream_locked_at）
        effective_pid = row["person_id"] or (matched_person.pk if matched_person else None)
        subsidy_hit = (
            subsidy_by_pid.get(effective_pid)
            or subsidy_by_emp.get(emp_no)
            or (subsidy_by_pid.get(matched_person.pk) if matched_person else None)
        )
        if subsidy_hit:
            raw_issues.append(
                {
                    "rule_code": PayrollAttendancePrecheckIssue.RuleCode.TRAINING_SUBSIDY_CONFLICT,
                    "severity": PayrollAttendancePrecheckIssue.Severity.BLOCKING,
                    "issue_type": "training_subsidy_overlap",
                    "owner_pm_id": pm_id,
                    "owner_pm_name": pm_name,
                    "person_id": effective_pid,
                    "project_id": proj_id,
                    "row_location": row_loc,
                    "employee_no": emp_no,
                    "employee_name": sub_name,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "summary": (
                        f"{row_loc}「{sub_name}」（{emp_no}）已触发培训补贴"
                        f"（{subsidy_hit['days']} 天 / {subsidy_hit['amount']} 元），"
                        "严禁同时报入 PM 出勤表，已标红阻断"
                    ),
                    "details": {
                        "candidate_id": subsidy_hit["candidate_id"],
                        "subsidy_basis": subsidy_hit["basis"],
                        "subsidy_days": subsidy_hit["days"],
                        "subsidy_amount": subsidy_hit["amount"],
                        "pm_attendance_days": (
                            format(row["attendance_days"], "f")
                            if row["attendance_days"] is not None
                            else ""
                        ),
                        "owner_pm_name": pm_name,
                        "project_name": proj_name,
                    },
                }
            )

    return raw_issues


def checked_pm_rows_for_seal(cycle: PayrollAttendanceCycle) -> list[AttendanceMonthEffective]:
    rows, changes, online_changes, active = _collect_pm_attendance_rows(cycle.month, for_seal=True)
    if (
        cycle.precheck_issues.filter(
            details__has_key="online_source_digest",
            severity=PayrollAttendancePrecheckIssue.Severity.BLOCKING,
        )
        .exclude(details__online_source_digest=_online_source_digest(online_changes))
        .exists()
    ):
        raise HttpError(409, "在线出勤来源已变化，请重新在线扫描后再封口")
    current = _evaluate_pm_attendance(cycle.month, rows, changes, online_changes)
    blocking = [
        item
        for item in current
        if item["severity"] == PayrollAttendancePrecheckIssue.Severity.BLOCKING
    ]
    if not blocking:
        return active

    # 只复用同一人、同一来源位置、同一异常内容的人事核验。补贴错报必须从源表更正。
    fields = (
        "rule_code",
        "issue_type",
        "owner_pm_id",
        "project_id",
        "person_id",
        "row_location",
        "employee_no",
        "employee_name",
        "details",
    )
    reviewed = Counter(
        fingerprint(values)
        for values in cycle.precheck_issues.filter(
            run_seq=cycle.last_precheck_run_seq,
            severity=PayrollAttendancePrecheckIssue.Severity.BLOCKING,
            is_resolved=True,
            resolved_by__isnull=False,
            resolved_at__isnull=False,
        ).values_list(*fields)
    )
    for item in blocking:
        if item["rule_code"] == PayrollAttendancePrecheckIssue.RuleCode.TRAINING_SUBSIDY_CONFLICT:
            raise HttpError(409, "当前出勤存在培训补贴错报，请移除错报行并重新预检后再封口")
        key = fingerprint(
            [item.get(field, None if field.endswith("_id") else "") for field in fields]
        )
        if not reviewed[key]:
            raise HttpError(409, "当前出勤存在阻断级预检异常，请重新预检并处理后再封口")
        reviewed[key] -= 1
    return active


@transaction.atomic
def _persist_attendance_precheck(
    user,
    *,
    month_start: date,
    check_date: date,
    live_inspections: list[dict],
    scanned_digest: str | None = None,
    sheet_inspections: list[dict] | None = None,
) -> dict:
    cycle, _ = PayrollAttendanceCycle.objects.select_for_update().get_or_create(month=month_start)
    if cycle.status == PayrollAttendanceCycle.Status.SEALED:
        raise HttpError(409, "当月双线考勤已封口，不可重新执行初检")

    rows, changes, online_changes, _ = _collect_pm_attendance_rows(month_start, for_seal=True)
    if scanned_digest is not None and scanned_digest != _online_source_digest(online_changes):
        raise HttpError(409, "在线出勤来源已变化，请重新在线扫描")
    # 关掉扫描或飞书读取失败均不能作为已更正的证据。兼容升级前未记摘要的异常。
    prior = cycle.precheck_issues.filter(
        severity=PayrollAttendancePrecheckIssue.Severity.BLOCKING,
        rule_code__in=["RULE_1", "RULE_6"],
    )
    if (
        online_changes
        and prior.exists()
        and (
            not live_inspections
            or any(
                item.get("hidden_scan_status") == "FAILED"
                or item.get("header_scan_status") == "FAILED"
                for item in live_inspections
            )
        )
    ):
        raise HttpError(409, "上次源表检查存在阻断异常，请启用在线扫描重新核实")
    raw_issues = _evaluate_pm_attendance(
        month_start,
        rows,
        changes,
        online_changes,
        live_inspections=live_inspections,
        sheet_inspections=sheet_inspections,
    )
    # §6.2 到期转正审批卡滞预警
    raw_issues.extend(_check_probation_stalled_warnings(check_date))

    # 持久化最新一次预检批次（保留最新 run_seq，清理旧 run 避免重复计数）
    next_seq = cycle.last_precheck_run_seq + 1
    cycle.precheck_issues.all().delete()
    created_objs = [
        PayrollAttendancePrecheckIssue(
            cycle=cycle,
            run_seq=next_seq,
            rule_code=item["rule_code"],
            severity=item["severity"],
            issue_type=item["issue_type"],
            owner_pm_id=item.get("owner_pm_id"),
            owner_pm_name=(item.get("owner_pm_name") or "")[:128],
            person_id=item.get("person_id"),
            project_id=item.get("project_id"),
            row_location=(item.get("row_location") or "")[:128],
            employee_no=(item.get("employee_no") or "")[:64],
            employee_name=(item.get("employee_name") or "")[:128],
            project_code=(item.get("project_code") or "")[:64],
            project_name=(item.get("project_name") or "")[:200],
            summary=(item["summary"] or "")[:500],
            details=item.get("details") or {},
        )
        for item in raw_issues
    ]
    if created_objs:
        PayrollAttendancePrecheckIssue.objects.bulk_create(created_objs)

    blocking_count = sum(
        1
        for obj in created_objs
        if obj.severity == PayrollAttendancePrecheckIssue.Severity.BLOCKING
    )
    warning_count = sum(
        1 for obj in created_objs if obj.severity == PayrollAttendancePrecheckIssue.Severity.WARNING
    )
    cycle.last_precheck_run_seq = next_seq
    cycle.last_precheck_at = timezone.now()
    cycle.last_precheck_by = user
    cycle.blocking_issue_count = blocking_count
    cycle.warning_issue_count = warning_count
    if blocking_count > 0:
        cycle.status = PayrollAttendanceCycle.Status.EXCEPTIONS_PENDING
    elif cycle.baseline_frozen_at:
        cycle.status = PayrollAttendanceCycle.Status.CONFIRMING
    else:
        cycle.status = PayrollAttendanceCycle.Status.COLLECTING
    cycle.version += 1
    cycle.save()

    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_attendance_cycle.prechecked",
        object_type="payroll_attendance_cycle",
        object_id=cycle.pk,
        reason=f"执行 {month_start.strftime('%Y-%m')} 双线考勤新版 8 条预检",
        detail={
            "month": month_start.strftime("%Y-%m"),
            "run_seq": next_seq,
            "blocking_issue_count": blocking_count,
            "warning_issue_count": warning_count,
            "scanned_rows": len(rows),
        },
        public_action="payroll_attendance_cycle.prechecked",
        public_object_type="payroll_attendance_cycle",
        public_after={
            "month": month_start.strftime("%Y-%m"),
            "status": cycle.status,
            "version": cycle.version,
            "blocking_issue_count": blocking_count,
            "warning_issue_count": warning_count,
        },
    )
    return list_attendance_precheck_issues(user, month=month_start)


def list_attendance_precheck_issues(
    actor, *, month: str | date, rule_code: str = "", severity: str = ""
) -> dict:
    """按规则编号分组返回预检异常与预警明细（附规则 6/7/8 专项列）。"""
    require_payroll_permission(actor, PERM_VIEW_ATTENDANCE_FUSION)
    month_start = parse_month_start(month)
    cycle = PayrollAttendanceCycle.objects.filter(month=month_start).first()
    if cycle is None:
        return {
            "month": month_start.strftime("%Y-%m"),
            "cycle_status": PayrollAttendanceCycle.Status.COLLECTING,
            "run_seq": 0,
            "last_precheck_at": None,
            "blocking_count": 0,
            "warning_count": 0,
            "normal_count": 0,
            "groups": [],
            "items": [],
        }

    qs = cycle.precheck_issues.all().order_by("rule_code", "severity", "pk")
    if rule_code:
        qs = qs.filter(rule_code=rule_code)
    if severity:
        qs = qs.filter(severity=severity)
    rows = list(qs)

    label_map = dict(PayrollAttendancePrecheckIssue.RuleCode.choices)
    grouped: dict[str, dict] = {}
    items = []
    for row in rows:
        serialized = {
            "id": row.pk,
            "rule_code": row.rule_code,
            "rule_label": label_map.get(row.rule_code, row.rule_code),
            "severity": row.severity,
            "issue_type": row.issue_type,
            "owner_pm_id": row.owner_pm_id,
            "owner_pm_name": row.owner_pm_name or "",
            "person_id": row.person_id,
            "project_id": row.project_id,
            "row_location": row.row_location or "",
            "employee_no": row.employee_no or "",
            "employee_name": row.employee_name or "",
            "project_code": row.project_code or "",
            "project_name": row.project_name or "",
            "summary": row.summary,
            "details": row.details if isinstance(row.details, dict) else {},
            "is_resolved": row.is_resolved,
            "resolved_note": row.resolved_note or "",
            "created_at": row.created_at.isoformat(),
        }
        items.append(serialized)
        grp = grouped.setdefault(
            row.rule_code,
            {
                "rule_code": row.rule_code,
                "rule_label": label_map.get(row.rule_code, row.rule_code),
                "blocking_count": 0,
                "warning_count": 0,
                "normal_count": 0,
                "total_count": 0,
                "items": [],
            },
        )
        grp["total_count"] += 1
        if row.severity == PayrollAttendancePrecheckIssue.Severity.BLOCKING and not row.is_resolved:
            grp["blocking_count"] += 1
        elif (
            row.severity == PayrollAttendancePrecheckIssue.Severity.WARNING and not row.is_resolved
        ):
            grp["warning_count"] += 1
        else:
            grp["normal_count"] += 1
        grp["items"].append(serialized)

    rule_order = [choice[0] for choice in PayrollAttendancePrecheckIssue.RuleCode.choices]
    ordered_groups = [grouped[code] for code in rule_order if code in grouped]
    return {
        "month": month_start.strftime("%Y-%m"),
        "cycle_status": cycle.status,
        "run_seq": cycle.last_precheck_run_seq,
        "last_precheck_at": cycle.last_precheck_at.isoformat() if cycle.last_precheck_at else None,
        "blocking_count": sum(
            1
            for r in rows
            if r.severity == PayrollAttendancePrecheckIssue.Severity.BLOCKING and not r.is_resolved
        ),
        "warning_count": sum(
            1
            for r in rows
            if r.severity == PayrollAttendancePrecheckIssue.Severity.WARNING and not r.is_resolved
        ),
        "normal_count": sum(
            1
            for r in rows
            if r.severity == PayrollAttendancePrecheckIssue.Severity.NORMAL or r.is_resolved
        ),
        "groups": ordered_groups,
        "items": items,
    }


def _descendant_department_ids(root_ids: set[int]) -> set[int]:
    if not root_ids:
        return set()
    children: dict[int, list[int]] = defaultdict(list)
    for org_id, parent_id in Organization.objects.filter(
        status="ACTIVE", parent_id__isnull=False
    ).values_list("pk", "parent_id"):
        children[parent_id].append(org_id)
    visited = set(root_ids)
    stack = list(root_ids)
    while stack:
        current = stack.pop()
        for child_id in children.get(current, []):
            if child_id not in visited:
                visited.add(child_id)
                stack.append(child_id)
    return visited


def _resolve_target_role_recipients(role_name: str) -> list[dict]:
    """解析目标角色（默认「人事运营与薪酬部负责人」）对应的活跃收件人列表。

    严格校验 AuthorizationBinding 有效期窗口，并支持 person / department / position /
    department_position（含 include_descendants）全类型角色绑定解析。
    """
    User = get_user_model()
    now = timezone.now()
    today = _today_beijing()
    recipients_by_uid: dict[int, dict] = {}

    roles = list(
        RoleProfile.objects.filter(
            is_active=True,
            group__name__icontains=role_name,
        ).select_related("group")
    )
    if not roles and role_name == TARGET_HR_ROLE_NAME:
        roles = list(
            RoleProfile.objects.filter(
                is_active=True,
                group__name__icontains="人事运营与薪酬",
            ).select_related("group")
        )

    if not roles:
        return []

    role_ids = [r.pk for r in roles]
    group_ids = [r.group_id for r in roles]
    group_users = list(
        User.objects.filter(
            is_active=True,
            is_integration_principal=False,
            groups__id__in=group_ids,
        ).distinct()
    )
    group_user_names = user_display_names(u.pk for u in group_users)
    for u in group_users:
        recipients_by_uid[u.pk] = {
            "user_id": u.pk,
            "username": u.username,
            "display_name": group_user_names.get(u.pk, "") or u.username,
            "match_source": "role_group",
        }

    active_bindings = list(
        AuthorizationBinding.objects.filter(
            role_id__in=role_ids,
            is_active=True,
        )
        .filter(Q(valid_from__isnull=True) | Q(valid_from__lte=now))
        .filter(Q(valid_until__isnull=True) | Q(valid_until__gte=now))
    )
    person_ids: set[int] = set()
    active_assignments = EmploymentAssignment.objects.filter(status="ACTIVE").filter(
        Q(effective_to__isnull=True) | Q(effective_to__gte=today)
    )
    for b in active_bindings:
        if b.target_type == "person" and b.person_id:
            person_ids.add(b.person_id)
        elif b.target_type == "department" and b.department_id:
            dept_ids = (
                _descendant_department_ids({b.department_id})
                if b.include_descendants
                else {b.department_id}
            )
            person_ids.update(
                active_assignments.filter(organization_id__in=dept_ids).values_list(
                    "person_id", flat=True
                )
            )
        elif b.target_type == "position" and b.position_id:
            person_ids.update(
                active_assignments.filter(position_id=b.position_id).values_list(
                    "person_id", flat=True
                )
            )
        elif b.target_type == "department_position" and b.department_id and b.position_id:
            dept_ids = (
                _descendant_department_ids({b.department_id})
                if b.include_descendants
                else {b.department_id}
            )
            person_ids.update(
                active_assignments.filter(
                    organization_id__in=dept_ids,
                    position_id=b.position_id,
                ).values_list("person_id", flat=True)
            )

    if person_ids:
        for link in UserPersonLink.objects.filter(
            person_id__in=person_ids,
            user__is_active=True,
            user__is_integration_principal=False,
        ).select_related("user", "person"):
            recipients_by_uid[link.user_id] = {
                "user_id": link.user_id,
                "username": link.user.username,
                "display_name": (link.person.name or "") if link.person_id else link.user.username,
                "match_source": "role_binding",
            }

    return list(recipients_by_uid.values())


def payroll_attendance_notifications(actor, *, unread_only: bool = False):
    """供站内通知中心读取当前用户的薪资考勤预检与转正预警推送通知。"""
    if not getattr(actor, "pk", None) or not getattr(actor, "is_active", False):
        return PayrollAttendanceNotice.objects.none()
    qs = PayrollAttendanceNotice.objects.filter(recipient=actor)
    if unread_only:
        qs = qs.filter(read_at__isnull=True)
    return qs


def read_payroll_attendance_notifications(actor, ids=None):
    """供站内通知中心将薪资考勤推送通知标记为已读。"""
    qs = payroll_attendance_notifications(actor, unread_only=True)
    if ids is not None:
        qs = qs.filter(pk__in=ids)
    qs.update(read_at=timezone.now())


@transaction.atomic
def resolve_attendance_precheck_issue(
    actor,
    *,
    issue_id: int,
    resolution_note: str,
) -> dict:
    """授权人事人工核验确认/放行预检异常（如规则 8 同名多工号核验），留痕审计不改主库。"""
    user = require_payroll_permission(actor, PERM_MANAGE_ATTENDANCE_FUSION)
    note = (resolution_note or "").strip()
    if not note:
        raise HttpError(422, "请填写人工核验确认说明")

    issue = get_object_or_404(
        PayrollAttendancePrecheckIssue.objects.select_for_update().select_related("cycle"),
        pk=issue_id,
    )
    cycle = PayrollAttendanceCycle.objects.select_for_update().get(pk=issue.cycle_id)
    if cycle.status == PayrollAttendanceCycle.Status.SEALED:
        raise HttpError(409, "当月双线考勤已封口，不可修改核验状态")

    now = timezone.now()
    issue.is_resolved = True
    issue.resolved_note = note[:500]
    issue.resolved_by = user
    issue.resolved_at = now
    issue.save(update_fields=["is_resolved", "resolved_note", "resolved_by", "resolved_at"])

    open_blocking = cycle.precheck_issues.filter(
        severity=PayrollAttendancePrecheckIssue.Severity.BLOCKING,
        is_resolved=False,
    ).count()
    open_warning = cycle.precheck_issues.filter(
        severity=PayrollAttendancePrecheckIssue.Severity.WARNING,
        is_resolved=False,
    ).count()
    cycle.blocking_issue_count = open_blocking
    cycle.warning_issue_count = open_warning
    if open_blocking == 0 and cycle.status == PayrollAttendanceCycle.Status.EXCEPTIONS_PENDING:
        cycle.status = (
            PayrollAttendanceCycle.Status.CONFIRMING
            if cycle.baseline_frozen_at
            else PayrollAttendanceCycle.Status.COLLECTING
        )
    cycle.version += 1
    cycle.save(
        update_fields=[
            "blocking_issue_count",
            "warning_issue_count",
            "status",
            "version",
            "updated_at",
        ]
    )

    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_attendance_cycle.issue_resolved",
        object_type="payroll_attendance_cycle",
        object_id=cycle.pk,
        reason=note[:500],
        detail={
            "month": cycle.month.strftime("%Y-%m"),
            "issue_id": issue.pk,
            "rule_code": issue.rule_code,
            "issue_type": issue.issue_type,
            "open_blocking_remaining": open_blocking,
            "open_warning_remaining": open_warning,
        },
        public_action="payroll_attendance_cycle.issue_resolved",
        public_object_type="payroll_attendance_cycle",
        public_after={
            "month": cycle.month.strftime("%Y-%m"),
            "status": cycle.status,
            "version": cycle.version,
            "blocking_issue_count": open_blocking,
            "warning_issue_count": open_warning,
        },
    )

    return {
        "id": issue.pk,
        "month": cycle.month.strftime("%Y-%m"),
        "rule_code": issue.rule_code,
        "is_resolved": issue.is_resolved,
        "resolved_note": issue.resolved_note,
        "resolved_at": issue.resolved_at.isoformat() if issue.resolved_at else None,
        "blocking_issue_count": open_blocking,
        "cycle_status": cycle.status,
    }


def get_attendance_precheck_issue_resolution(actor, issue_id: int) -> dict:
    """只读回放单条预检异常的人工核验结果（供 CLI 写操作回放严格对齐输出契约）。"""
    require_payroll_permission(actor, PERM_VIEW_ATTENDANCE_FUSION)
    issue = get_object_or_404(
        PayrollAttendancePrecheckIssue.objects.select_related("cycle"),
        pk=issue_id,
    )
    cycle = issue.cycle
    open_blocking = cycle.precheck_issues.filter(
        severity=PayrollAttendancePrecheckIssue.Severity.BLOCKING,
        is_resolved=False,
    ).count()
    return {
        "id": issue.pk,
        "month": cycle.month.strftime("%Y-%m"),
        "rule_code": issue.rule_code,
        "is_resolved": issue.is_resolved,
        "resolved_note": issue.resolved_note or "",
        "resolved_at": issue.resolved_at.isoformat() if issue.resolved_at else None,
        "blocking_issue_count": open_blocking,
        "cycle_status": cycle.status,
    }


@transaction.atomic
def push_attendance_precheck_issues(
    actor,
    *,
    month: str | date,
    push_kind: str = PayrollAttendancePushLog.PushKind.PRECHECK_ISSUES,
    target_role_name: str = TARGET_HR_ROLE_NAME,
    note: str = "",
) -> dict:
    """一键推送预检异常汇总或到期转正卡滞预警至目标角色，真实投递站内通知中心并留存日志。"""
    user = require_payroll_permission(actor, PERM_MANAGE_ATTENDANCE_FUSION)
    month_start = parse_month_start(month)
    month_text = month_start.strftime("%Y-%m")
    valid_kinds = {c[0] for c in PayrollAttendancePushLog.PushKind.choices}
    if push_kind not in valid_kinds:
        raise HttpError(422, "不支持的推送类型")

    cycle, _ = PayrollAttendanceCycle.objects.select_for_update().get_or_create(month=month_start)
    if push_kind == PayrollAttendancePushLog.PushKind.PROBATION_WARNINGS:
        issue_qs = cycle.precheck_issues.filter(
            rule_code=PayrollAttendancePrecheckIssue.RuleCode.PROBATION_STALLED,
            is_resolved=False,
        )
    else:
        issue_qs = cycle.precheck_issues.filter(is_resolved=False).exclude(
            severity=PayrollAttendancePrecheckIssue.Severity.NORMAL
        )
    issue_count = issue_qs.count()
    blocking_count = issue_qs.filter(
        severity=PayrollAttendancePrecheckIssue.Severity.BLOCKING
    ).count()
    role_label = (target_role_name or TARGET_HR_ROLE_NAME).strip() or TARGET_HR_ROLE_NAME
    recipients = _resolve_target_role_recipients(role_label)

    if not recipients:
        status = PayrollAttendancePushLog.Status.NO_RECIPIENTS
        failure_reason = f"未找到绑定「{role_label}」角色的在职有效用户，请在权限管理配置后补发"
    else:
        status = PayrollAttendancePushLog.Status.SENT
        failure_reason = ""

    log = PayrollAttendancePushLog.objects.create(
        cycle=cycle,
        push_kind=push_kind,
        target_role_name=role_label,
        recipient_count=len(recipients),
        issue_count=issue_count,
        status=status,
        recipients_snapshot=recipients,
        failure_reason=failure_reason,
        actor=user,
    )

    if recipients:
        if push_kind == PayrollAttendancePushLog.PushKind.PROBATION_WARNINGS:
            title = f"{month_text} 到期转正审批卡滞预警（{issue_count} 条）"
            reason_text = note.strip() or (
                f"共发现 {issue_count} 位预计转正日已到/已过但飞书转正审批未完结的试用期员工，"
                "请及时跟进。"
            )
            severity = "warning"
        else:
            title = f"{month_text} 双线考勤预检异常汇总（{issue_count} 条）"
            reason_text = note.strip() or (
                f"共检出 {issue_count} 条待处理异常/提醒（含阻断异常 {blocking_count} 条），"
                "请核对处理。"
            )
            severity = "error" if blocking_count > 0 else "warning"
        PayrollAttendanceNotice.objects.bulk_create(
            [
                PayrollAttendanceNotice(
                    push_log=log,
                    recipient_id=rec["user_id"],
                    title=title[:200],
                    reason=reason_text[:500],
                    severity=severity,
                    target_url=f"/payroll/attendance-fusion?month={month_text}",
                )
                for rec in recipients
            ]
        )

    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_attendance_cycle.issues_pushed",
        object_type="payroll_attendance_cycle",
        object_id=cycle.pk,
        reason=(note or f"推送 {month_text} 异常至 {role_label}")[:500],
        detail={
            "month": month_text,
            "push_log_id": log.pk,
            "push_kind": push_kind,
            "target_role_name": role_label,
            "recipient_count": len(recipients),
            "issue_count": issue_count,
            "status": status,
        },
        public_action="payroll_attendance_cycle.issues_pushed",
        public_object_type="payroll_attendance_cycle",
        public_after={
            "month": month_text,
            "status": cycle.status,
            "version": cycle.version,
            "push_log_id": log.pk,
        },
    )

    attach_user_names([log], id_field="actor_id", name_field="actor_name")
    return {
        "id": log.pk,
        "month": month_text,
        "push_kind": log.push_kind,
        "target_role_name": log.target_role_name,
        "recipient_count": log.recipient_count,
        "issue_count": log.issue_count,
        "status": log.status,
        "recipients": recipients,
        "failure_reason": log.failure_reason,
        "actor_name": getattr(log, "actor_name", None),
        "created_at": log.created_at.isoformat(),
    }
