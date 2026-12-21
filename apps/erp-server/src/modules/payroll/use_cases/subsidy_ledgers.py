"""MMOS 2.16.0 薪资体系一期 · 闭环二补贴资格台账（5.1 / 5.2 / 5.4）。

覆盖范围：
- 5.1 专项补贴台账（AK，唯一来源飞书「专项补贴/奖金申请通道」）与内推奖励独立子台账；
  彻底不建 PMO 入库奖与公积金补贴（历史单据含 PMO方案入库奖 显式排除留痕）。
- 5.2 见习补贴名单（AP，读取 FeishuPersonnelSourceSnapshot 雇主责任险=见习人员）与
  线下小语种通勤资格名单（AL，岗位=小语种实习生（线下）且工作地点非线上且日薪实习生），
  岗位/地点自相矛盾自动生成异常并推送站内通知中心。
- 5.4 培训补贴只读展示视图（调用 read_training_subsidies，严禁写原表或回写锁账时间）。
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import xml.etree.ElementTree as ET
import zlib
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from zipfile import BadZipFile
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from modules.hr.models import Candidate, EmploymentAssignment, Person
from modules.hr.services import scheduling_employment_category
from modules.iam.models import AuthorizationBinding, RoleProfile, UserPersonLink
from modules.iam.services import attach_user_names, user_display_names
from modules.integration.models import FeishuPersonMapping, FeishuPersonnelSourceSnapshot
from modules.integration.services import (
    SpecialSubsidyReadError,
    configured_special_subsidy_approval_codes,
    fetch_special_subsidy_approvals,
)
from modules.organization.models import Organization

from ..models import (
    PayrollPersonIdentity,
    PayrollProfileVersion,
    PayrollReferralBonusImportBatch,
    PayrollReferralBonusRecord,
    PayrollRetentionTenure,
    PayrollSensitiveAuditLog,
    PayrollSpecialSubsidyMonthlyCheck,
    PayrollSpecialSubsidyRecord,
    PayrollSubsidyAnomaly,
    PayrollSubsidyNotice,
    PayrollSubsidyPolicyChangeLog,
    PayrollSubsidyPolicyConfig,
    PayrollSubsidyPushLog,
    TrainingSubsidyPayable,
)
from .payroll_access import (
    PERM_MANAGE_SUBSIDY_LEDGERS,
    PERM_VIEW_SUBSIDY_LEDGERS,
    can_manage_subsidy_ledgers,
    require_payroll_permission,
)
from .payroll_audit import record_payroll_sensitive_audit
from .payroll_identity import canonical_id_number, id_number_digest_for_lookup
from .salary_source_details import one_time_month_status
from .training_subsidy import read_training_subsidies

SHANGHAI = ZoneInfo("Asia/Shanghai")
TARGET_HR_ROLE_NAME = "人事运营与薪酬部负责人"
MINOR_LANGUAGE_OFFLINE_POSITION = "小语种实习生（线下）"
_UNSET = object()

EMPLOYMENT_STATUS_LABELS = {
    "PENDING_ONBOARDING": "待入职",
    "EMPLOYED": "在职",
    "LEAVING": "离职中",
    "LEFT": "已离职",
    "": "未标注",
}
EMPLOYMENT_TYPE_LABELS = {
    "FULL_TIME": "全职",
    "INTERN": "实习生",
    "PART_TIME": "兼职",
    "CONTRACTOR": "外包/顾问",
    "": "未标注",
}
FEISHU_STATUS_LABELS = {
    "APPROVED": "已通过",
    "REVERTED": "已撤销",
    "REJECTED": "已驳回",
    "CANCELED": "已撤回",
    "PENDING": "审批中",
    "DELETED": "已删除",
}
TRAINING_BASIS_LABELS = {
    "day_one": "培训第1天淘汰/退出",
    "day_two": "培训第2天淘汰/退出",
    "day_three": "培训第3天淘汰/退出",
    "corrected": "人事更正培训补贴",
    "confirmed_exit": "超72小时放弃（人事确认160元）",
    "project_elimination": "项目培训淘汰补贴",
}

DEFAULT_POLICY_SPECS = {
    PayrollSubsidyPolicyConfig.PolicyKey.INTERNSHIP_SUBSIDY: {
        "monthly_amount": Decimal("200.00"),
        "threshold_days": None,
        "valid_until_month": date(2026, 12, 1),
        "note": "默认标准：见习人员每人每月 200 元，默认有效期至 2026-12，不买雇主责任险",
    },
    PayrollSubsidyPolicyConfig.PolicyKey.COMMUTE_SUBSIDY: {
        "monthly_amount": Decimal("500.00"),
        "threshold_days": None,
        "valid_until_month": None,
        "note": "默认标准：线下小语种实习生通勤补贴 500 元/月（仅维护资格与月标准额）",
    },
    PayrollSubsidyPolicyConfig.PolicyKey.RETENTION_SUBSIDY: {
        "monthly_amount": Decimal("500.00"),
        "threshold_days": Decimal("50.00"),
        "valid_until_month": None,
        "note": "默认标准：日薪实习生累计总出勤（含加班）满 50 天，达标次月 1 日起 500 元/月入档",
    },
}


# ---------------------------------------------------------------------------
# Common helpers
# ---------------------------------------------------------------------------


def parse_month_start(value: str | date | None) -> date:
    if isinstance(value, date):
        return value.replace(day=1)
    if not value:
        today = timezone.localtime(timezone.now(), SHANGHAI).date()
        return today.replace(day=1)
    text = str(value).strip()
    m = re.fullmatch(r"(\d{4})-(\d{2})(?:-\d{2})?", text)
    if not m:
        raise HttpError(422, f"月份格式无效（应为 YYYY-MM）：{text}")
    year, month = int(m.group(1)), int(m.group(2))
    if not (1990 <= year <= 2100 and 1 <= month <= 12):
        raise HttpError(422, f"月份超出允许范围：{text}")
    return date(year, month, 1)


def next_month_start(month_start: date) -> date:
    if month_start.month == 12:
        return date(month_start.year + 1, 1, 1)
    return date(month_start.year, month_start.month + 1, 1)


def month_end_date(month_start: date) -> date:
    return next_month_start(month_start) - timedelta(days=1)


def fmt_money(value: Decimal | None) -> str:
    if value is None:
        return "0.00"
    return format(value.quantize(Decimal("0.01")), "f")


def fmt_days(value: Decimal | None) -> str:
    if value is None:
        return "0"
    normalized = value.normalize()
    text = format(normalized, "f")
    return "0" if text in ("-0", "-0.0") else text


def csv_safe_text(value: str | None) -> str:
    text = str(value or "")
    if text and text[0] in ("=", "+", "-", "@"):
        return "\t" + text
    return text


def extract_snapshot_plain_text(value: object) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float, Decimal)):
        return str(value).strip()
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = [extract_snapshot_plain_text(item) for item in value]
        return " ".join(p for p in parts if p).strip()
    if isinstance(value, dict):
        for key in ("text", "value", "name", "label"):
            if key in value and value[key] is not None:
                text = extract_snapshot_plain_text(value[key])
                if text:
                    return text
        return ""
    return ""


def cell_to_exact_text(value: object) -> str:
    """严格按文本读取工号/身份证/日期单元格，防止 Excel 浮点或科学计数法精度截断。"""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, datetime):
        return value.date().strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value:  # NaN
            return ""
        dec = Decimal(str(value))
        if dec == dec.to_integral_value():
            return format(dec.to_integral_value(), "f")
        return format(dec.normalize(), "f")
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return format(value.to_integral_value(), "f")
        return format(value.normalize(), "f")
    return str(value).strip()


def parse_spreadsheet_rows(
    filename: str, raw_bytes: bytes
) -> tuple[list[str], list[tuple[int, list[object]]]]:
    """统一解析 .xlsx 或 .csv（UTF-8/UTF-8-SIG/GB18030），损坏文件返回 422。"""
    if not raw_bytes:
        raise HttpError(422, "上传文件为空，请检查后重新上传")
    lower = (filename or "").lower()
    if lower.endswith(".csv"):
        text: str | None = None
        for encoding in ("utf-8-sig", "utf-8", "gb18030"):
            try:
                text = raw_bytes.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise HttpError(422, "CSV 文件编码无法识别，请另存为 UTF-8 或 Excel(.xlsx) 后上传")
        try:
            reader = csv.reader(io.StringIO(text))
            all_rows = list(reader)
        except (csv.Error, ValueError):
            raise HttpError(422, "CSV 文件格式无效或已损坏，请检查引号/换行后重新上传") from None
        if not all_rows:
            raise HttpError(422, "CSV 文件不包含任何数据行")
        header_idx = 0
        for idx, row in enumerate(all_rows):
            if any(str(c or "").strip() for c in row):
                header_idx = idx
                break
        headers = [str(c or "").strip() for c in all_rows[header_idx]]
        data_rows: list[tuple[int, list[object]]] = []
        for row_num, row in enumerate(all_rows[header_idx + 1 :], start=header_idx + 2):
            if any(str(c or "").strip() for c in row):
                data_rows.append((row_num, list(row)))
        return headers, data_rows

    if not lower.endswith(".xlsx"):
        raise HttpError(422, "仅支持上传 .xlsx 或 .csv 格式的模板文件")

    wb = None
    try:
        wb = load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
        ws = wb.active
        if ws is None:
            raise HttpError(422, "Excel 工作簿不包含有效工作表")
        raw_rows = list(ws.iter_rows(values_only=True))
    except HttpError:
        raise
    except (
        BadZipFile,
        InvalidFileException,
        OSError,
        KeyError,
        ValueError,
        TypeError,
        SyntaxError,
        ET.ParseError,
        zlib.error,
        EOFError,
    ):
        raise HttpError(
            422, "Excel 文件已损坏或格式无效，请确认是有效的 .xlsx 文件后重试"
        ) from None
    finally:
        if wb is not None:
            wb.close()

    if not raw_rows:
        raise HttpError(422, "Excel 工作表为空")

    header_idx = 0
    for idx, row in enumerate(raw_rows):
        if any(cell_to_exact_text(c) for c in row):
            header_idx = idx
            break
    headers = [cell_to_exact_text(c) for c in raw_rows[header_idx]]
    data_rows = []
    for row_num, row in enumerate(raw_rows[header_idx + 1 :], start=header_idx + 2):
        if any(cell_to_exact_text(c) for c in row):
            data_rows.append((row_num, list(row)))
    return headers, data_rows


def find_column_index(
    headers: list[str],
    keywords: tuple[str, ...],
    *,
    exclude: tuple[str, ...] = (),
) -> int | None:
    normalized = [re.sub(r"\s+", "", h).lower() for h in headers]
    for kw in keywords:
        kw_low = kw.lower()
        for idx, cell in enumerate(normalized):
            if not cell:
                continue
            if any(ex.lower() in cell for ex in exclude):
                continue
            if kw_low in cell:
                return idx
    return None


def active_assignments_by_person(
    person_ids: list[int] | set[int],
) -> dict[int, EmploymentAssignment]:
    """批量加载人员当前生效的 EmploymentAssignment（与闭环一保持完全一致口径）。"""
    if not person_ids:
        return {}
    result: dict[int, EmploymentAssignment] = {}
    qs = (
        EmploymentAssignment.objects.filter(person_id__in=person_ids, status="ACTIVE")
        .select_related("organization", "position", "work_location")
        .order_by("person_id", "-effective_from", "-assignment_id")
    )
    for row in qs:
        if row.person_id not in result:
            result[row.person_id] = row
    return result


def person_work_location_name(
    person: Person, assignment: EmploymentAssignment | None = None
) -> str:
    if assignment is not None:
        if assignment.work_location_id and getattr(assignment, "work_location", None):
            val = (assignment.work_location.name or "").strip()
            if val:
                return val
        snap = (assignment.work_location_name_snapshot or "").strip()
        if snap:
            return snap
    if person.work_location_ref_id and getattr(person, "work_location_ref", None):
        return (person.work_location_ref.name or "").strip()
    return (person.work_location or "").strip()


def person_position_name(person: Person, assignment: EmploymentAssignment | None = None) -> str:
    if assignment is not None:
        if assignment.position_id and getattr(assignment, "position", None):
            val = (assignment.position.position_name or "").strip()
            if val:
                return val
        snap = (assignment.position_name_snapshot or "").strip()
        if snap:
            return snap
    if person.position_id and getattr(person, "position", None):
        return (person.position.position_name or "").strip()
    return ""


def person_department_name(person: Person, assignment: EmploymentAssignment | None = None) -> str:
    if assignment is not None:
        if assignment.organization_id and getattr(assignment, "organization", None):
            val = (assignment.organization.organization_name or "").strip()
            if val:
                return val
        snap = (assignment.department_name_snapshot or "").strip()
        if snap:
            return snap
    if person.organization_id and getattr(person, "organization", None):
        return (person.organization.organization_name or "").strip()
    return ""


def is_daily_intern_person(
    person: Person,
    latest_version_by_person: dict[int, PayrollProfileVersion] | None = None,
    assignment: EmploymentAssignment | None = None,
    *,
    employment_type: str | None = None,
) -> bool:
    emp_type_raw = (employment_type or person.employment_type or "").strip()
    category = scheduling_employment_category(emp_type_raw)
    # 明确为全职（FULL_TIME / 全职）时，绝不因岗位名称包含「实习」误判为日薪实习生
    if category == "FULL_TIME" or "全职" in emp_type_raw:
        return False
    pos_name = person_position_name(person, assignment)
    is_intern_type = category == "INTERN" or "实习" in emp_type_raw or "实习" in pos_name
    if not is_intern_type:
        return False
    if latest_version_by_person is not None:
        ver = latest_version_by_person.get(person.person_id)
        if ver is not None:
            return ver.p_unit == PayrollProfileVersion.PayUnit.DAILY
    return True


def latest_effective_profile_versions(
    person_ids: list[int] | None = None,
    *,
    as_of: date | None = None,
) -> dict[int, PayrollProfileVersion]:
    qs = PayrollProfileVersion.objects.filter(
        status=PayrollProfileVersion.Status.EFFECTIVE
    ).select_related("profile", "payroll_entity")
    if person_ids is not None:
        qs = qs.filter(profile__person_id__in=person_ids)
    if as_of is not None:
        qs = qs.filter(effective_from__lte=as_of).filter(
            Q(effective_to__isnull=True) | Q(effective_to__gte=as_of)
        )
    result: dict[int, PayrollProfileVersion] = {}
    for ver in qs.order_by("profile__person_id", "-effective_from", "-sort_order", "-version_no"):
        pid = ver.profile.person_id
        if pid not in result:
            result[pid] = ver
    return result


# ---------------------------------------------------------------------------
# Policy Configs (5.2 & 5.3 standards)
# ---------------------------------------------------------------------------


def ensure_subsidy_policies() -> dict[str, PayrollSubsidyPolicyConfig]:
    existing = {c.policy_key: c for c in PayrollSubsidyPolicyConfig.objects.all()}
    for key, spec in DEFAULT_POLICY_SPECS.items():
        if key not in existing:
            obj, _ = PayrollSubsidyPolicyConfig.objects.get_or_create(policy_key=key, defaults=spec)
            existing[key] = obj
    return existing


def _serialize_policy(cfg: PayrollSubsidyPolicyConfig) -> dict:
    label_map = dict(PayrollSubsidyPolicyConfig.PolicyKey.choices)
    return {
        "policy_key": cfg.policy_key,
        "policy_label": label_map.get(cfg.policy_key, cfg.policy_key),
        "monthly_amount": fmt_money(cfg.monthly_amount),
        "threshold_days": fmt_days(cfg.threshold_days) if cfg.threshold_days is not None else None,
        "valid_until_month": cfg.valid_until_month.strftime("%Y-%m")
        if cfg.valid_until_month
        else None,
        "effective_from_month": cfg.effective_from_month.strftime("%Y-%m")
        if cfg.effective_from_month
        else None,
        "note": cfg.note or "",
        "version": cfg.version,
        "updated_by_name": getattr(cfg, "updated_by_name", None),
        "updated_at": cfg.updated_at.isoformat(),
    }


def list_subsidy_policies(actor) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    policies_map = ensure_subsidy_policies()
    ordered = [
        policies_map[PayrollSubsidyPolicyConfig.PolicyKey.INTERNSHIP_SUBSIDY],
        policies_map[PayrollSubsidyPolicyConfig.PolicyKey.COMMUTE_SUBSIDY],
        policies_map[PayrollSubsidyPolicyConfig.PolicyKey.RETENTION_SUBSIDY],
    ]
    attach_user_names(ordered, id_field="updated_by_id", name_field="updated_by_name")
    changes = list(
        PayrollSubsidyPolicyChangeLog.objects.select_related("config").order_by("-created_at")[:50]
    )
    attach_user_names(changes, id_field="actor_id", name_field="actor_name")
    label_map = dict(PayrollSubsidyPolicyConfig.PolicyKey.choices)
    return {
        "items": [_serialize_policy(c) for c in ordered],
        "changes": [
            {
                "id": ch.pk,
                "policy_key": ch.config.policy_key,
                "policy_label": label_map.get(ch.config.policy_key, ch.config.policy_key),
                "before_snapshot": ch.before_snapshot
                if isinstance(ch.before_snapshot, dict)
                else {},
                "after_snapshot": ch.after_snapshot if isinstance(ch.after_snapshot, dict) else {},
                "reason": ch.reason or "",
                "actor_name": getattr(ch, "actor_name", None),
                "created_at": ch.created_at.isoformat(),
            }
            for ch in changes
        ],
    }


@transaction.atomic
def update_subsidy_policy(
    actor,
    *,
    policy_key: str,
    monthly_amount: str,
    reason: str,
    expected_version: int,
    threshold_days: str | None | object = _UNSET,
    valid_until_month: str | None | object = _UNSET,
    effective_from_month: str | None | object = _UNSET,
) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_SUBSIDY_LEDGERS)
    ensure_subsidy_policies()
    cfg = get_object_or_404(
        PayrollSubsidyPolicyConfig.objects.select_for_update(), policy_key=policy_key
    )
    if cfg.version != expected_version:
        raise HttpError(409, "补贴标准配置已被他人更新，请刷新后重试")
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise HttpError(422, "修改补贴标准或门槛必须填写变更原因")

    try:
        amount_dec = Decimal(str(monthly_amount).strip()).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise HttpError(422, "月标准金额格式无效") from None
    if not amount_dec.is_finite() or amount_dec < 0:
        raise HttpError(422, "月标准金额不能为负数")

    threshold_dec = cfg.threshold_days
    if policy_key == PayrollSubsidyPolicyConfig.PolicyKey.RETENTION_SUBSIDY:
        if (
            threshold_days is not _UNSET
            and threshold_days is not None
            and str(threshold_days).strip()
        ):
            try:
                threshold_dec = Decimal(str(threshold_days).strip()).quantize(Decimal("0.01"))
            except (InvalidOperation, ValueError):
                raise HttpError(422, "稳岗累计达标门槛天数格式无效") from None
            if not threshold_dec.is_finite() or threshold_dec <= 0:
                raise HttpError(422, "稳岗累计达标门槛天数必须大于 0")
    else:
        threshold_dec = None

    if valid_until_month is _UNSET:
        valid_until_date = cfg.valid_until_month
    elif valid_until_month is None or not str(valid_until_month).strip():
        valid_until_date = None
    else:
        valid_until_date = parse_month_start(str(valid_until_month))

    if effective_from_month is _UNSET:
        effective_from_date = cfg.effective_from_month
    elif effective_from_month is None or not str(effective_from_month).strip():
        effective_from_date = None
    else:
        effective_from_date = parse_month_start(str(effective_from_month))

    before_snap = {
        "monthly_amount": fmt_money(cfg.monthly_amount),
        "threshold_days": fmt_days(cfg.threshold_days) if cfg.threshold_days is not None else None,
        "valid_until_month": cfg.valid_until_month.strftime("%Y-%m")
        if cfg.valid_until_month
        else None,
        "effective_from_month": cfg.effective_from_month.strftime("%Y-%m")
        if cfg.effective_from_month
        else None,
    }
    cfg.monthly_amount = amount_dec
    cfg.threshold_days = threshold_dec
    cfg.valid_until_month = valid_until_date
    cfg.effective_from_month = effective_from_date
    cfg.note = clean_reason[:500]
    cfg.version += 1
    cfg.updated_by = user
    cfg.save()

    after_snap = {
        "monthly_amount": fmt_money(cfg.monthly_amount),
        "threshold_days": fmt_days(cfg.threshold_days) if cfg.threshold_days is not None else None,
        "valid_until_month": cfg.valid_until_month.strftime("%Y-%m")
        if cfg.valid_until_month
        else None,
        "effective_from_month": cfg.effective_from_month.strftime("%Y-%m")
        if cfg.effective_from_month
        else None,
    }
    PayrollSubsidyPolicyChangeLog.objects.create(
        config=cfg,
        before_snapshot=before_snap,
        after_snapshot=after_snap,
        reason=clean_reason[:500],
        actor=user,
    )
    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_subsidy.policy_updated",
        object_type="payroll_subsidy_policy",
        object_id=cfg.pk,
        reason=clean_reason,
        detail={"policy_key": cfg.policy_key, "before": before_snap, "after": after_snap},
        public_action="payroll_subsidy.policy_updated",
        public_object_type="payroll_subsidy_ledger",
        public_after={"policy_key": cfg.policy_key, "version": cfg.version},
    )
    attach_user_names([cfg], id_field="updated_by_id", name_field="updated_by_name")
    return _serialize_policy(cfg)


def get_subsidy_policy(actor, policy_key: str) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    ensure_subsidy_policies()
    cfg = get_object_or_404(PayrollSubsidyPolicyConfig, policy_key=policy_key)
    attach_user_names([cfg], id_field="updated_by_id", name_field="updated_by_name")
    return _serialize_policy(cfg)


# ---------------------------------------------------------------------------
# 5.1 Special Subsidy (AK) — Feishu Approval Sync & Monthly Check
# ---------------------------------------------------------------------------


def _is_discontinued_special_type(application_type: str) -> bool:
    text = (application_type or "").strip()
    if not text:
        return False
    upper = text.upper()
    return ("PMO" in upper and "入库" in text) or "方案入库奖" in text or "公积金" in text


def _is_person_left_for_month(
    person: Person | None, ref_month: date, exits: dict[int, date] | None = None
) -> bool:
    if person is None or (person.employment_status or "").strip() != Person.EmploymentStatus.LEFT:
        return False
    m_end = month_end_date(ref_month)
    if exits is not None:
        exit_date = exits.get(person.person_id)
    else:
        from modules.hr.services import payroll_confirmed_exits

        exit_date = payroll_confirmed_exits([person.person_id]).get(person.person_id)
    return not (exit_date is not None and exit_date > m_end)


def _compute_special_record_status(
    *,
    feishu_status: str,
    application_type: str,
    subsidy_kind: str,
    person: Person | None,
    first_payout_month: date | None,
    last_payout_month: date | None,
    ref_month: date,
    exits: dict[int, date] | None = None,
) -> tuple[str, str]:
    if _is_discontinued_special_type(application_type):
        return (
            PayrollSpecialSubsidyRecord.Status.EXCLUDED_DISCONTINUED,
            f"已停发类型（{application_type}）不入有效补贴台账",
        )
    if feishu_status == "REVERTED":
        return (
            PayrollSpecialSubsidyRecord.Status.REVERTED_VOID,
            "飞书审批已撤销，自动失效不参与补贴发放",
        )
    if feishu_status in {"REJECTED", "CANCELED", "DELETED"}:
        lbl = FEISHU_STATUS_LABELS.get(feishu_status, feishu_status)
        return (
            PayrollSpecialSubsidyRecord.Status.REVERTED_VOID,
            f"飞书审批状态为「{lbl}」，不入有效台账",
        )
    if feishu_status != "APPROVED":
        return (PayrollSpecialSubsidyRecord.Status.PENDING_EFFECTIVE, "专项审批尚未通过")
    if person is None:
        return (
            PayrollSpecialSubsidyRecord.Status.UNMATCHED_PERSON,
            "飞书受益人未匹配到人员主库（请核对飞书账号映射或工号）",
        )
    if _is_person_left_for_month(person, ref_month, exits):
        return (
            PayrollSpecialSubsidyRecord.Status.RESIGNED_STOPPED,
            "员工已离职，补贴自动止付",
        )
    if subsidy_kind != PayrollSpecialSubsidyRecord.SubsidyKind.RECURRING:
        return one_time_month_status(first_payout_month, ref_month)
    if first_payout_month and ref_month < first_payout_month:
        return (
            PayrollSpecialSubsidyRecord.Status.PENDING_EFFECTIVE,
            f"尚未到达首期发放月（{first_payout_month:%Y-%m}）",
        )
    if last_payout_month and ref_month > last_payout_month:
        return (
            PayrollSpecialSubsidyRecord.Status.EXPIRED_STOPPED,
            f"已超过预计最后一期发放月（{last_payout_month:%Y-%m}），自动止付",
        )
    return (PayrollSpecialSubsidyRecord.Status.ACTIVE, "周期性补贴发放中")


def sync_special_subsidy_approvals(
    actor,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    month: str | None = None,
    transport=None,
) -> dict:
    """同步飞书「专项补贴/奖金申请通道」审批单据。

    严格分离网络 I/O 与数据库事务：先在事务外拉取飞书数据，再开短事务幂等落库。
    """
    user = require_payroll_permission(actor, PERM_MANAGE_SUBSIDY_LEDGERS)
    approval_codes = configured_special_subsidy_approval_codes()
    if not approval_codes:
        raise HttpError(422, "尚未配置飞书专项补贴审批码（FEISHU_SPECIAL_SUBSIDY_APPROVAL_CODES）")

    today = timezone.localtime(timezone.now(), SHANGHAI).date()
    if bool(start_date) != bool(end_date):
        raise HttpError(422, "同步开始日期与结束日期必须同时填写或同时留空")
    if start_date and end_date:
        try:
            s_date = date.fromisoformat(start_date)
            e_date = date.fromisoformat(end_date)
        except ValueError:
            raise HttpError(
                422, "同步日期格式无效或为非法日历日期，请填写合法的 YYYY-MM-DD 日期"
            ) from None
    elif month:
        m_start = parse_month_start(month)
        s_date = m_start - timedelta(days=35)
        e_date = min(month_end_date(m_start) + timedelta(days=15), today)
        if s_date > e_date:
            # 选择未来月份时回退为过去 60 天至今天，避免 s_date > e_date 报错
            e_date = today
            s_date = today - timedelta(days=60)
    else:
        e_date = today
        s_date = today - timedelta(days=30)

    if e_date < s_date:
        raise HttpError(422, "同步结束日期不能早于开始日期")
    if (e_date - s_date).days > 366:
        raise HttpError(422, "单次同步时间跨度最长支持 366 天")

    start_dt = datetime.combine(s_date, time.min, tzinfo=SHANGHAI)
    end_dt = datetime.combine(e_date, time(23, 59, 59), tzinfo=SHANGHAI)

    # 1. 事务外执行飞书 HTTP 拉取
    try:
        instances = fetch_special_subsidy_approvals(
            start_time=start_dt,
            end_time=end_dt,
            approval_codes=approval_codes,
            transport=transport,
        )
    except SpecialSubsidyReadError as exc:
        status_code = 503 if exc.retryable else 422
        msg_map = {
            "special_subsidy_app_not_configured": "飞书审批应用凭证未配置，无法读取专项补贴审批",
            "special_subsidy_codes_not_configured": "未配置专项补贴审批码",
            "special_subsidy_unavailable": "飞书审批接口暂时不可用或触发限流，请稍后重试",
            "special_subsidy_rejected": "飞书审批接口拒绝访问，请检查应用权限与审批码配置",
        }
        raise HttpError(
            status_code, msg_map.get(exc.code, f"读取飞书专项补贴审批失败（{exc.code}）")
        ) from None

    # 2. 短事务内完成受益人解析与幂等落库
    ref_month = parse_month_start(month) if month else today.replace(day=1)
    with transaction.atomic():
        open_ids = {
            item["open_id"]
            for inst in instances
            for item in inst.get("items", [])
            if item.get("open_id")
        }
        user_ids = {
            item["user_id"]
            for inst in instances
            for item in inst.get("items", [])
            if item.get("user_id")
        }
        # 兼容历史仅把非 ou_ 标识放在 open_id 里的场景
        user_ids |= {oid for oid in open_ids if not oid.startswith("ou_")}
        emp_nos = {
            item["employee_no_hint"]
            for inst in instances
            for item in inst.get("items", [])
            if item.get("employee_no_hint")
        }

        person_by_open_id: dict[str, Person] = {}
        person_by_user_id: dict[str, Person] = {}
        if open_ids or user_ids:
            mapping_q = Q()
            if open_ids:
                mapping_q |= Q(open_id__in=open_ids)
            if user_ids:
                mapping_q |= Q(user_id__in=user_ids)
            for mp in FeishuPersonMapping.objects.filter(mapping_q).select_related("person"):
                if not mp.person_id:
                    continue
                if mp.open_id and mp.open_id not in person_by_open_id:
                    person_by_open_id[mp.open_id] = mp.person
                if mp.user_id and mp.user_id not in person_by_user_id:
                    person_by_user_id[mp.user_id] = mp.person

        person_by_emp_no: dict[str, Person] = {}
        if emp_nos:
            for p in Person.objects.filter(employee_no__in=emp_nos):
                if p.employee_no:
                    person_by_emp_no[p.employee_no.strip().upper()] = p

        synced_rows = 0
        excluded_rows = 0
        reverted_rows = 0
        unmatched_rows = 0

        for inst in instances:
            feishu_status = inst["feishu_status"]
            # 只同步 APPROVED 与 REVERTED（以及若库里已有该单据则更新其已撤销/取消状态）
            existing_for_inst = PayrollSpecialSubsidyRecord.objects.filter(
                instance_code=inst["instance_code"]
            )
            if feishu_status not in {"APPROVED", "REVERTED"}:
                if existing_for_inst.exists():
                    lbl = FEISHU_STATUS_LABELS.get(feishu_status, feishu_status)
                    existing_for_inst.update(
                        feishu_status=feishu_status,
                        status=PayrollSpecialSubsidyRecord.Status.REVERTED_VOID,
                        status_note=f"飞书审批状态已变更为「{lbl}」，自动失效",
                    )
                    reverted_rows += existing_for_inst.count()
                continue

            inst_items = inst.get("items") or []
            if not inst_items and feishu_status == "REVERTED" and existing_for_inst.exists():
                existing_for_inst.update(
                    feishu_status="REVERTED",
                    status=PayrollSpecialSubsidyRecord.Status.REVERTED_VOID,
                    status_note="飞书审批已撤销，自动失效不参与补贴发放",
                )
                reverted_rows += existing_for_inst.count()
                continue

            for item in inst_items:
                oid = (item.get("open_id") or "").strip()
                uid = (item.get("user_id") or "").strip()
                emp_hint = (item.get("employee_no_hint") or "").strip().upper()
                person = person_by_open_id.get(oid) if oid else None
                if person is None and uid:
                    person = person_by_user_id.get(uid)
                if person is None and oid:
                    person = person_by_user_id.get(oid)
                if person is None and emp_hint:
                    person = person_by_emp_no.get(emp_hint)

                row_status, row_note = _compute_special_record_status(
                    feishu_status=feishu_status,
                    application_type=inst["application_type"],
                    subsidy_kind=inst["subsidy_kind"],
                    person=person,
                    first_payout_month=inst["first_payout_month"],
                    last_payout_month=inst["last_payout_month"],
                    ref_month=ref_month,
                )
                PayrollSpecialSubsidyRecord.objects.update_or_create(
                    instance_code=inst["instance_code"],
                    detail_index=item["detail_index"],
                    beneficiary_index=item["beneficiary_index"],
                    defaults={
                        "approval_code": inst["approval_code"],
                        "serial_number": inst["serial_number"][:128],
                        "feishu_status": feishu_status,
                        "application_type": (inst["application_type"] or "")[:64],
                        "subsidy_kind": inst["subsidy_kind"],
                        "person": person,
                        "employee_no_snapshot": (
                            (person.employee_no or "") if person else emp_hint
                        )[:64],
                        "person_name_snapshot": ((person.name or "") if person else "")[:128],
                        "beneficiary_open_id": (oid or uid)[:128],
                        "amount": item["amount"],
                        "first_payout_month": inst["first_payout_month"],
                        "last_payout_month": inst["last_payout_month"],
                        "reason": inst["reason"] or "",
                        "remark": (item.get("remark") or "")[:500],
                        "attachments_json": inst.get("attachments") or [],
                        "status": row_status,
                        "status_note": row_note[:500],
                        "approved_at": inst["approved_at"],
                    },
                )
                synced_rows += 1
                if row_status == PayrollSpecialSubsidyRecord.Status.EXCLUDED_DISCONTINUED:
                    excluded_rows += 1
                elif row_status == PayrollSpecialSubsidyRecord.Status.REVERTED_VOID:
                    reverted_rows += 1
                elif row_status == PayrollSpecialSubsidyRecord.Status.UNMATCHED_PERSON:
                    unmatched_rows += 1

        log = record_payroll_sensitive_audit(
            actor=user,
            action="payroll_subsidy.special_synced",
            object_type="payroll_special_subsidy",
            object_id=f"{s_date.isoformat()}:{e_date.isoformat()}",
            reason=f"同步飞书专项补贴审批（{s_date.isoformat()} 至 {e_date.isoformat()}）",
            detail={
                "start_date": s_date.isoformat(),
                "end_date": e_date.isoformat(),
                "approval_codes": list(approval_codes),
                "fetched_instances": len(instances),
                "synced_rows": synced_rows,
                "excluded_discontinued_rows": excluded_rows,
                "reverted_rows": reverted_rows,
                "unmatched_rows": unmatched_rows,
            },
            public_action="payroll_subsidy.special_synced",
            public_object_type="payroll_subsidy_ledger",
            public_after={
                "synced_count": synced_rows,
                "excluded_count": excluded_rows,
                "unmatched_count": unmatched_rows,
            },
        )

    return {
        "start_date": s_date.isoformat(),
        "end_date": e_date.isoformat(),
        "approval_codes": list(approval_codes),
        "fetched_instances": len(instances),
        "synced_rows": synced_rows,
        "excluded_discontinued_rows": excluded_rows,
        "reverted_rows": reverted_rows,
        "unmatched_rows": unmatched_rows,
        "audit_log_id": log.pk,
    }


def _evaluate_special_record_for_month(
    rec: PayrollSpecialSubsidyRecord,
    ref_month: date | None,
    *,
    exits: dict[int, date] | None = None,
) -> tuple[str, str]:
    """按目标月份动态计算实时状态（如员工后来离职或已过最后一期发放月自动止付）。"""
    effective_month = ref_month or timezone.localtime(timezone.now(), SHANGHAI).date().replace(
        day=1
    )
    return _compute_special_record_status(
        feishu_status=rec.feishu_status,
        application_type=rec.application_type,
        subsidy_kind=rec.subsidy_kind,
        person=rec.person,
        first_payout_month=rec.first_payout_month,
        last_payout_month=rec.last_payout_month,
        ref_month=effective_month,
        exits=exits,
    )


def list_special_subsidies(
    actor,
    *,
    month: str | None = None,
    status: str = "",
    subsidy_kind: str = "",
    keyword: str = "",
) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month) if month else None

    qs = PayrollSpecialSubsidyRecord.objects.select_related("person").order_by(
        "-approved_at", "-created_at", "detail_index", "beneficiary_index"
    )
    if subsidy_kind:
        qs = qs.filter(subsidy_kind=subsidy_kind)
    if keyword and keyword.strip():
        kw = keyword.strip()
        qs = qs.filter(
            Q(serial_number__icontains=kw)
            | Q(instance_code__icontains=kw)
            | Q(employee_no_snapshot__icontains=kw)
            | Q(person_name_snapshot__icontains=kw)
            | Q(person__name__icontains=kw)
            | Q(person__employee_no__icontains=kw)
            | Q(application_type__icontains=kw)
            | Q(reason__icontains=kw)
        )

    records = list(qs)
    checks_by_rec: dict[int, PayrollSpecialSubsidyMonthlyCheck] = {}
    if ref_month and records:
        checks = list(
            PayrollSpecialSubsidyMonthlyCheck.objects.filter(
                record_id__in=[r.pk for r in records], month=ref_month
            )
        )
        attach_user_names(checks, id_field="confirmed_by_id", name_field="confirmed_by_name")
        checks_by_rec = {c.record_id: c for c in checks}

    status_label_map = dict(PayrollSpecialSubsidyRecord.Status.choices)
    kind_label_map = dict(PayrollSpecialSubsidyRecord.SubsidyKind.choices)

    items: list[dict] = []
    active_count = 0
    active_amount = Decimal("0.00")
    excluded_count = 0
    unmatched_count = 0

    from modules.hr.services import payroll_confirmed_exits

    left_rec_pids = {
        rec.person_id
        for rec in records
        if rec.person_id
        and (rec.person.employment_status or "").strip() == Person.EmploymentStatus.LEFT
    }
    special_exits = payroll_confirmed_exits(list(left_rec_pids)) if left_rec_pids else {}

    for rec in records:
        eval_status, eval_note = _evaluate_special_record_for_month(
            rec, ref_month, exits=special_exits
        )
        if status and eval_status != status:
            continue
        emp_status = (rec.person.employment_status or "") if rec.person_id else ""
        emp_no = ((rec.person.employee_no or "") if rec.person_id else "") or (
            rec.employee_no_snapshot or ""
        )
        p_name = ((rec.person.name or "") if rec.person_id else "") or (
            rec.person_name_snapshot or ""
        )
        chk = checks_by_rec.get(rec.pk)
        month_eligible = eval_status == PayrollSpecialSubsidyRecord.Status.ACTIVE and (
            chk is None or chk.eligible_to_receive
        )
        if month_eligible:
            active_count += 1
            active_amount += rec.amount
        if eval_status in {
            PayrollSpecialSubsidyRecord.Status.EXCLUDED_DISCONTINUED,
            PayrollSpecialSubsidyRecord.Status.REVERTED_VOID,
        }:
            excluded_count += 1
        if eval_status == PayrollSpecialSubsidyRecord.Status.UNMATCHED_PERSON:
            unmatched_count += 1

        items.append(
            {
                "id": rec.pk,
                "approval_code": rec.approval_code,
                "instance_code": rec.instance_code,
                "serial_number": rec.serial_number or "",
                "detail_index": rec.detail_index,
                "beneficiary_index": rec.beneficiary_index,
                "feishu_status": rec.feishu_status,
                "feishu_status_label": FEISHU_STATUS_LABELS.get(
                    rec.feishu_status, rec.feishu_status
                ),
                "application_type": rec.application_type or "",
                "subsidy_kind": rec.subsidy_kind,
                "subsidy_kind_label": kind_label_map.get(rec.subsidy_kind, rec.subsidy_kind),
                "person_id": rec.person_id,
                "employee_no": emp_no,
                "person_name": p_name,
                "employment_status": emp_status,
                "employment_status_label": EMPLOYMENT_STATUS_LABELS.get(
                    emp_status, emp_status or "未标注"
                ),
                "beneficiary_open_id": rec.beneficiary_open_id or "",
                "amount": fmt_money(rec.amount),
                "first_payout_month": rec.first_payout_month.strftime("%Y-%m")
                if rec.first_payout_month
                else None,
                "last_payout_month": rec.last_payout_month.strftime("%Y-%m")
                if rec.last_payout_month
                else None,
                "reason": rec.reason or "",
                "remark": rec.remark or "",
                "attachments": rec.attachments_json
                if isinstance(rec.attachments_json, list)
                else [],
                "status": eval_status,
                "status_label": status_label_map.get(eval_status, eval_status),
                "status_note": eval_note,
                "month_eligible_to_receive": month_eligible if ref_month else None,
                "month_check_note": (chk.note or "") if chk else "",
                "month_checked_by": getattr(chk, "confirmed_by_name", None) if chk else None,
                "approved_at": rec.approved_at.isoformat() if rec.approved_at else None,
                "synced_at": rec.synced_at.isoformat(),
            }
        )

    return {
        "month": ref_month.strftime("%Y-%m") if ref_month else None,
        "configured_approval_codes": list(configured_special_subsidy_approval_codes()),
        "total_count": len(items),
        "active_count": active_count,
        "active_amount": fmt_money(active_amount),
        "excluded_count": excluded_count,
        "unmatched_count": unmatched_count,
        "items": items,
    }


@transaction.atomic
def confirm_special_subsidy_monthly_check(
    actor,
    *,
    record_id: int,
    month: str,
    eligible_to_receive: bool,
    note: str = "",
) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month)
    rec = get_object_or_404(
        PayrollSpecialSubsidyRecord.objects.select_for_update(of=("self",)).select_related(
            "person"
        ),
        pk=record_id,
    )
    eval_status, eval_note = _evaluate_special_record_for_month(rec, ref_month)
    if rec.subsidy_kind == PayrollSpecialSubsidyRecord.SubsidyKind.ONE_TIME and (
        rec.first_payout_month != ref_month
        or eval_status != PayrollSpecialSubsidyRecord.Status.ACTIVE
    ):
        raise HttpError(409, "一次性专项只可在审批核准的发放月办理领取确认")
    if eval_status in {
        PayrollSpecialSubsidyRecord.Status.EXCLUDED_DISCONTINUED,
        PayrollSpecialSubsidyRecord.Status.REVERTED_VOID,
        PayrollSpecialSubsidyRecord.Status.RESIGNED_STOPPED,
        PayrollSpecialSubsidyRecord.Status.EXPIRED_STOPPED,
    }:
        raise HttpError(409, f"该补贴当前状态为「{eval_note}」，不可确认本月领取")

    chk, _ = PayrollSpecialSubsidyMonthlyCheck.objects.update_or_create(
        record=rec,
        month=ref_month,
        defaults={
            "eligible_to_receive": eligible_to_receive,
            "note": (note or "").strip()[:500],
            "confirmed_by": user,
            "confirmed_at": timezone.now(),
        },
    )
    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_subsidy.special_monthly_checked",
        object_type="payroll_special_subsidy",
        object_id=rec.pk,
        person_id=rec.person_id,
        reason=(note or "").strip() or f"确认 {ref_month:%Y-%m} 专项补贴是否领取",
        detail={
            "month": ref_month.strftime("%Y-%m"),
            "eligible_to_receive": eligible_to_receive,
            "check_id": chk.pk,
        },
        public_action="payroll_subsidy.special_monthly_checked",
        public_object_type="payroll_subsidy_ledger",
        public_after={
            "record_id": rec.pk,
            "month": ref_month.strftime("%Y-%m"),
            "status": "ELIGIBLE" if eligible_to_receive else "SKIPPED",
        },
    )
    return get_special_subsidy_record(user, record_id=rec.pk, month=ref_month.strftime("%Y-%m"))


def get_special_subsidy_record(actor, *, record_id: int, month: str | None = None) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month) if month else None
    rec = get_object_or_404(
        PayrollSpecialSubsidyRecord.objects.select_related("person"), pk=record_id
    )
    eval_status, eval_note = _evaluate_special_record_for_month(rec, ref_month)
    status_label_map = dict(PayrollSpecialSubsidyRecord.Status.choices)
    kind_label_map = dict(PayrollSpecialSubsidyRecord.SubsidyKind.choices)
    chk = (
        PayrollSpecialSubsidyMonthlyCheck.objects.filter(record=rec, month=ref_month).first()
        if ref_month
        else None
    )
    if chk is not None:
        attach_user_names([chk], id_field="confirmed_by_id", name_field="confirmed_by_name")
    emp_status = (rec.person.employment_status or "") if rec.person_id else ""
    emp_no = ((rec.person.employee_no or "") if rec.person_id else "") or (
        rec.employee_no_snapshot or ""
    )
    p_name = ((rec.person.name or "") if rec.person_id else "") or (rec.person_name_snapshot or "")
    month_eligible = eval_status == PayrollSpecialSubsidyRecord.Status.ACTIVE and (
        chk is None or chk.eligible_to_receive
    )
    return {
        "id": rec.pk,
        "approval_code": rec.approval_code,
        "instance_code": rec.instance_code,
        "serial_number": rec.serial_number or "",
        "detail_index": rec.detail_index,
        "beneficiary_index": rec.beneficiary_index,
        "feishu_status": rec.feishu_status,
        "feishu_status_label": FEISHU_STATUS_LABELS.get(rec.feishu_status, rec.feishu_status),
        "application_type": rec.application_type or "",
        "subsidy_kind": rec.subsidy_kind,
        "subsidy_kind_label": kind_label_map.get(rec.subsidy_kind, rec.subsidy_kind),
        "person_id": rec.person_id,
        "employee_no": emp_no,
        "person_name": p_name,
        "employment_status": emp_status,
        "employment_status_label": EMPLOYMENT_STATUS_LABELS.get(emp_status, emp_status or "未标注"),
        "beneficiary_open_id": rec.beneficiary_open_id or "",
        "amount": fmt_money(rec.amount),
        "first_payout_month": rec.first_payout_month.strftime("%Y-%m")
        if rec.first_payout_month
        else None,
        "last_payout_month": rec.last_payout_month.strftime("%Y-%m")
        if rec.last_payout_month
        else None,
        "reason": rec.reason or "",
        "remark": rec.remark or "",
        "attachments": rec.attachments_json if isinstance(rec.attachments_json, list) else [],
        "status": eval_status,
        "status_label": status_label_map.get(eval_status, eval_status),
        "status_note": eval_note,
        "month_eligible_to_receive": month_eligible if ref_month else None,
        "month_check_note": (chk.note or "") if chk else "",
        "month_checked_by": getattr(chk, "confirmed_by_name", None) if chk else None,
        "approved_at": rec.approved_at.isoformat() if rec.approved_at else None,
        "synced_at": rec.synced_at.isoformat(),
    }


def get_special_sync_audit_replay(actor, audit_log_id: int) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    log = get_object_or_404(
        PayrollSensitiveAuditLog, pk=audit_log_id, action="payroll_subsidy.special_synced"
    )
    d = log.detail_json if isinstance(log.detail_json, dict) else {}
    return {
        "start_date": str(d.get("start_date") or ""),
        "end_date": str(d.get("end_date") or ""),
        "approval_codes": list(d.get("approval_codes") or []),
        "fetched_instances": int(d.get("fetched_instances") or 0),
        "synced_rows": int(d.get("synced_rows") or 0),
        "excluded_discontinued_rows": int(d.get("excluded_discontinued_rows") or 0),
        "reverted_rows": int(d.get("reverted_rows") or 0),
        "unmatched_rows": int(d.get("unmatched_rows") or 0),
        "audit_log_id": log.pk,
    }


# ---------------------------------------------------------------------------
# 5.1 Referral Bonus (Independent Sub-ledger)
# ---------------------------------------------------------------------------


def _referral_dedup_key(
    *, person_id: int, payout_month: date, amount: Decimal, source_key: str
) -> str:
    raw = (
        f"{person_id}|{payout_month:%Y-%m}|{fmt_money(amount)}|{(source_key or '').strip().upper()}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def list_referral_bonuses(actor, *, month: str | None = None, keyword: str = "") -> dict:
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month) if month else None
    qs = PayrollReferralBonusRecord.objects.select_related("person").order_by(
        "-payout_month", "-created_at"
    )
    if ref_month:
        qs = qs.filter(payout_month=ref_month)
    if keyword and keyword.strip():
        kw = keyword.strip()
        qs = qs.filter(
            Q(employee_no_snapshot__icontains=kw)
            | Q(person_name_snapshot__icontains=kw)
            | Q(person__name__icontains=kw)
            | Q(person__employee_no__icontains=kw)
            | Q(source_key__icontains=kw)
            | Q(note__icontains=kw)
        )
    rows = list(qs)
    attach_user_names(rows, id_field="created_by_id", name_field="created_by_name")

    batch_qs = PayrollReferralBonusImportBatch.objects.order_by("-created_at")
    if ref_month:
        batch_qs = batch_qs.filter(month=ref_month)
    batches = list(batch_qs[:30])
    attach_user_names(batches, id_field="actor_id", name_field="actor_name")

    src_labels = dict(PayrollReferralBonusRecord.SourceKind.choices)
    batch_status_labels = dict(PayrollReferralBonusImportBatch.Status.choices)

    total_amount = sum((r.amount for r in rows), Decimal("0.00"))
    return {
        "month": ref_month.strftime("%Y-%m") if ref_month else None,
        "total_count": len(rows),
        "total_amount": fmt_money(total_amount),
        "items": [
            {
                "id": r.pk,
                "source_kind": r.source_kind,
                "source_kind_label": src_labels.get(r.source_kind, r.source_kind),
                "import_batch_id": r.import_batch_id,
                "person_id": r.person_id,
                "employee_no": (r.person.employee_no or "") or (r.employee_no_snapshot or ""),
                "person_name": (r.person.name or "") or (r.person_name_snapshot or ""),
                "employment_status": r.person.employment_status or "",
                "employment_status_label": EMPLOYMENT_STATUS_LABELS.get(
                    r.person.employment_status or "", r.person.employment_status or "未标注"
                ),
                "payout_month": r.payout_month.strftime("%Y-%m"),
                "amount": fmt_money(r.amount),
                "source_key": r.source_key or "",
                "note": r.note or "",
                "created_by_name": getattr(r, "created_by_name", None),
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
        "batches": [_serialize_referral_batch(b, batch_status_labels) for b in batches],
    }


def _serialize_referral_batch(
    batch: PayrollReferralBonusImportBatch, status_labels: dict[str, str] | None = None
) -> dict:
    labels = status_labels or dict(PayrollReferralBonusImportBatch.Status.choices)
    return {
        "id": batch.pk,
        "month": batch.month.strftime("%Y-%m"),
        "filename": batch.filename or "",
        "file_sha256": batch.file_sha256 or "",
        "row_count": batch.row_count,
        "imported_count": batch.imported_count,
        "skipped_duplicate_count": batch.skipped_duplicate_count,
        "error_count": batch.error_count,
        "status": batch.status,
        "status_label": labels.get(batch.status, batch.status),
        "errors": batch.errors_json if isinstance(batch.errors_json, list) else [],
        "note": batch.note or "",
        "actor_name": getattr(batch, "actor_name", None),
        "created_at": batch.created_at.isoformat(),
    }


def get_referral_import_batch(actor, batch_id: int) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    batch = get_object_or_404(PayrollReferralBonusImportBatch, pk=batch_id)
    attach_user_names([batch], id_field="actor_id", name_field="actor_name")
    return _serialize_referral_batch(batch)


def _extract_referral_amount_from_snapshot(snapshot: dict) -> tuple[Decimal | None, str]:
    """从人员主库飞书快照读取内推奖励专属字段（若招聘侧已维护）。"""
    if not isinstance(snapshot, dict):
        return None, ""
    amount_val: Decimal | None = None
    source_note = ""
    for key, val in snapshot.items():
        clean_k = re.sub(r"\s+", "", str(key))
        if "内推" in clean_k and ("奖" in clean_k or "金额" in clean_k or "补贴" in clean_k):
            text = (
                extract_snapshot_plain_text(val).replace(",", "").replace("¥", "").replace("￥", "")
            )
            m = re.search(r"(\d+(?:\.\d{1,2})?)", text)
            if m:
                dec = Decimal(m.group(1)).quantize(Decimal("0.01"))
                if dec > 0:
                    amount_val = dec
                    source_note = f"{clean_k}:{text}"
                    break
    return amount_val, source_note


@transaction.atomic
def sync_referral_bonuses_from_hr_master(actor, *, month: str) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month)
    snapshots = list(
        FeishuPersonnelSourceSnapshot.objects.filter(
            source="FEISHU_PERSONNEL_MASTER",
            state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        ).select_related("person")
    )
    created_count = 0
    skipped_dup = 0
    for snap in snapshots:
        amount_val, src_note = _extract_referral_amount_from_snapshot(snap.snapshot)
        if amount_val is None or amount_val <= 0:
            continue
        source_key = f"HR_MASTER:{snap.source_record_id or snap.pk}"
        dedup = _referral_dedup_key(
            person_id=snap.person_id,
            payout_month=ref_month,
            amount=amount_val,
            source_key=source_key,
        )
        _, created = PayrollReferralBonusRecord.objects.get_or_create(
            dedup_key=dedup,
            defaults={
                "source_kind": PayrollReferralBonusRecord.SourceKind.HR_MASTER_SYNC,
                "person": snap.person,
                "employee_no_snapshot": (snap.person.employee_no or "")[:64],
                "person_name_snapshot": (snap.person.name or "")[:128],
                "payout_month": ref_month,
                "amount": amount_val,
                "source_key": source_key[:128],
                "note": f"来自人员主库字段同步（{src_note}）"[:500],
                "created_by": user,
            },
        )
        if created:
            created_count += 1
        else:
            skipped_dup += 1

    log = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_subsidy.referrals_synced",
        object_type="payroll_referral_bonus",
        object_id=ref_month.strftime("%Y-%m"),
        reason=f"从人员主库同步 {ref_month:%Y-%m} 内推奖励字段",
        detail={
            "month": ref_month.strftime("%Y-%m"),
            "scanned_snapshots": len(snapshots),
            "created_count": created_count,
            "skipped_duplicate_count": skipped_dup,
        },
        public_action="payroll_subsidy.referrals_synced",
        public_object_type="payroll_subsidy_ledger",
        public_after={
            "month": ref_month.strftime("%Y-%m"),
            "imported_count": created_count,
            "skipped_duplicate_count": skipped_dup,
        },
    )
    return {
        "month": ref_month.strftime("%Y-%m"),
        "scanned_snapshots": len(snapshots),
        "created_count": created_count,
        "skipped_duplicate_count": skipped_dup,
        "audit_log_id": log.pk,
    }


def get_referral_sync_audit_replay(actor, audit_log_id: int) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    log = get_object_or_404(
        PayrollSensitiveAuditLog, pk=audit_log_id, action="payroll_subsidy.referrals_synced"
    )
    d = log.detail_json if isinstance(log.detail_json, dict) else {}
    return {
        "month": str(d.get("month") or ""),
        "scanned_snapshots": int(d.get("scanned_snapshots") or 0),
        "created_count": int(d.get("created_count") or 0),
        "skipped_duplicate_count": int(d.get("skipped_duplicate_count") or 0),
        "audit_log_id": log.pk,
    }


@transaction.atomic
def import_referral_bonuses_file(
    actor,
    *,
    month: str,
    filename: str,
    raw_bytes: bytes,
    note: str = "",
) -> dict:
    """过渡期批量导入招聘内推奖励底表（.xlsx / .csv），工号/身份证严格文本读取，错误行整批阻断。"""
    user = require_payroll_permission(actor, PERM_MANAGE_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month)
    file_sha = hashlib.sha256(raw_bytes).hexdigest()
    headers, data_rows = parse_spreadsheet_rows(filename, raw_bytes)

    emp_col = find_column_index(
        headers,
        ("内推人编号", "员工编号", "工号", "employee_no", "雇员编号"),
        exclude=("被推荐", "候选人"),
    )
    id_col = find_column_index(
        headers,
        ("内推人身份证", "身份证号", "证件号码", "身份证", "id_number"),
        exclude=("被推荐", "候选人"),
    )
    name_col = find_column_index(
        headers,
        ("内推人姓名", "员工姓名", "内推人", "姓名", "name"),
        exclude=("被推荐", "候选人"),
    )
    amt_col = find_column_index(
        headers,
        ("内推奖励", "奖励金额", "内推奖金", "金额", "amount"),
        exclude=("次数", "人数"),
    )
    month_col = find_column_index(headers, ("归属月", "发放月", "月份", "payout_month"))
    src_col = find_column_index(headers, ("被推荐人", "来源标识", "来源编号", "source_key", "单号"))
    note_col = find_column_index(headers, ("备注", "说明", "note"))

    if emp_col is None and id_col is None:
        raise HttpError(422, "模板缺少「员工编号」或「身份证号」列，请核对表头后重试")
    if amt_col is None:
        raise HttpError(422, "模板缺少「内推奖励/金额」列，请核对表头后重试")

    all_people = list(Person.objects.all())
    person_by_emp = {
        (p.employee_no or "").strip().upper(): p
        for p in all_people
        if (p.employee_no or "").strip()
    }
    person_by_id_digest: dict[str, Person] = {}
    id_digest_by_person_id: dict[int, str] = {}
    for ident in PayrollPersonIdentity.objects.select_related("person"):
        if ident.id_number_digest:
            person_by_id_digest[ident.id_number_digest] = ident.person
            id_digest_by_person_id[ident.person_id] = ident.id_number_digest

    errors: list[dict] = []
    parsed_items: list[dict] = []
    seen_file_keys: set[str] = set()

    def _cell(row_vals: list[object], idx: int | None) -> str:
        if idx is None or idx >= len(row_vals):
            return ""
        return cell_to_exact_text(row_vals[idx])

    for row_num, row in data_rows:
        emp_no = _cell(row, emp_col).upper()
        id_raw = canonical_id_number(_cell(row, id_col))
        name_val = _cell(row, name_col)
        amt_raw = _cell(row, amt_col).replace(",", "").replace("¥", "").replace("￥", "")
        row_month_raw = _cell(row, month_col)
        src_val = _cell(row, src_col)
        row_note = _cell(row, note_col)

        if not emp_no and not id_raw:
            errors.append({"row": row_num, "reason": "员工编号与身份证号同时为空，无法定位人员"})
            continue

        person: Person | None = None
        if emp_no:
            person = person_by_emp.get(emp_no)
            if person is None:
                errors.append({"row": row_num, "reason": f"员工编号 {emp_no} 在人员主库中不存在"})
                continue
        if id_raw:
            digest = id_number_digest_for_lookup(id_raw)
            if digest is None:
                if person is None:
                    errors.append(
                        {
                            "row": row_num,
                            "reason": (
                                "系统未配置证件摘要密钥，无法仅按身份证号匹配，请补充员工编号"
                            ),
                        }
                    )
                    continue
            else:
                id_person = person_by_id_digest.get(digest)
                if person is None:
                    person = id_person
                    if person is None:
                        errors.append(
                            {"row": row_num, "reason": "身份证号未匹配到已建档人员主库记录"}
                        )
                        continue
                elif id_person is not None and id_person.person_id != person.person_id:
                    errors.append(
                        {"row": row_num, "reason": f"员工编号 {emp_no} 与身份证号归属人员不一致"}
                    )
                    continue
                else:
                    expected_digest = id_digest_by_person_id.get(person.person_id)
                    if expected_digest and expected_digest != digest:
                        errors.append(
                            {
                                "row": row_num,
                                "reason": f"员工编号 {emp_no} 与其已登记身份证号不一致",
                            }
                        )
                        continue

        assert person is not None
        if name_val and (person.name or "").strip() and name_val != (person.name or "").strip():
            errors.append(
                {
                    "row": row_num,
                    "reason": (
                        f"姓名不一致：文件为「{name_val}」，"
                        f"主库工号 {person.employee_no or emp_no} 对应「{person.name}」"
                    ),
                }
            )
            continue

        try:
            amount_dec = Decimal(amt_raw).quantize(Decimal("0.01"))
        except (InvalidOperation, ValueError):
            errors.append({"row": row_num, "reason": f"金额格式无效：{amt_raw}"})
            continue
        if not amount_dec.is_finite() or amount_dec <= 0:
            errors.append({"row": row_num, "reason": "内推奖励金额必须大于 0"})
            continue

        if row_month_raw:
            try:
                payout_m = parse_month_start(row_month_raw)
            except HttpError:
                errors.append({"row": row_num, "reason": f"归属月格式无效：{row_month_raw}"})
                continue
        else:
            payout_m = ref_month

        dedup = _referral_dedup_key(
            person_id=person.person_id,
            payout_month=payout_m,
            amount=amount_dec,
            source_key=src_val,
        )
        if dedup in seen_file_keys:
            errors.append(
                {
                    "row": row_num,
                    "reason": (
                        f"文件内存在重复内推记录（员工 {person.employee_no or person.person_id} / "
                        f"{payout_m:%Y-%m} / {fmt_money(amount_dec)}）"
                    ),
                }
            )
            continue
        seen_file_keys.add(dedup)
        parsed_items.append(
            {
                "person": person,
                "payout_month": payout_m,
                "amount": amount_dec,
                "source_key": src_val[:128],
                "dedup_key": dedup,
                "note": row_note[:500],
            }
        )

    if errors:
        batch = PayrollReferralBonusImportBatch.objects.create(
            month=ref_month,
            filename=(filename or "")[:255],
            file_sha256=file_sha,
            row_count=len(data_rows),
            imported_count=0,
            skipped_duplicate_count=0,
            error_count=len(errors),
            status=PayrollReferralBonusImportBatch.Status.BLOCKED_ERRORS,
            errors_json=errors[:200],
            note=(note or "").strip()[:500],
            actor=user,
        )
        record_payroll_sensitive_audit(
            actor=user,
            action="payroll_subsidy.referrals_imported",
            object_type="payroll_referral_import_batch",
            object_id=batch.pk,
            reason=f"导入内推奖励底表存在 {len(errors)} 条异常，已整批阻断",
            export_sha256=file_sha,
            detail={
                "month": ref_month.strftime("%Y-%m"),
                "error_count": len(errors),
                "status": batch.status,
            },
            public_action="payroll_subsidy.referrals_imported",
            public_object_type="payroll_subsidy_ledger",
            public_after={"batch_id": batch.pk, "error_count": len(errors), "status": batch.status},
        )
        attach_user_names([batch], id_field="actor_id", name_field="actor_name")
        return _serialize_referral_batch(batch)

    batch = PayrollReferralBonusImportBatch.objects.create(
        month=ref_month,
        filename=(filename or "")[:255],
        file_sha256=file_sha,
        row_count=len(data_rows),
        imported_count=0,
        skipped_duplicate_count=0,
        error_count=0,
        status=PayrollReferralBonusImportBatch.Status.SUCCEEDED,
        errors_json=[],
        note=(note or "").strip()[:500],
        actor=user,
    )
    imported_count = 0
    skipped_dup = 0
    for item in parsed_items:
        _, created = PayrollReferralBonusRecord.objects.get_or_create(
            dedup_key=item["dedup_key"],
            defaults={
                "source_kind": PayrollReferralBonusRecord.SourceKind.EXCEL_IMPORT,
                "import_batch": batch,
                "person": item["person"],
                "employee_no_snapshot": (item["person"].employee_no or "")[:64],
                "person_name_snapshot": (item["person"].name or "")[:128],
                "payout_month": item["payout_month"],
                "amount": item["amount"],
                "source_key": item["source_key"],
                "note": item["note"] or (note or "").strip()[:500],
                "created_by": user,
            },
        )
        if created:
            imported_count += 1
        else:
            skipped_dup += 1
    batch.imported_count = imported_count
    batch.skipped_duplicate_count = skipped_dup
    batch.save(update_fields=["imported_count", "skipped_duplicate_count"])

    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_subsidy.referrals_imported",
        object_type="payroll_referral_import_batch",
        object_id=batch.pk,
        reason=f"导入内推奖励底表：新增 {imported_count} 条，幂等跳过 {skipped_dup} 条",
        export_sha256=file_sha,
        detail={
            "month": ref_month.strftime("%Y-%m"),
            "filename": batch.filename,
            "row_count": batch.row_count,
            "imported_count": imported_count,
            "skipped_duplicate_count": skipped_dup,
        },
        public_action="payroll_subsidy.referrals_imported",
        public_object_type="payroll_subsidy_ledger",
        public_after={
            "batch_id": batch.pk,
            "imported_count": imported_count,
            "skipped_duplicate_count": skipped_dup,
            "status": batch.status,
        },
    )
    attach_user_names([batch], id_field="actor_id", name_field="actor_name")
    return _serialize_referral_batch(batch)


# ---------------------------------------------------------------------------
# 5.2 Internship Subsidy (AP) & Offline Minor-Language Commute (AL) + Anomalies
# ---------------------------------------------------------------------------


def _extract_employer_liability_value(snapshot: dict) -> str:
    if not isinstance(snapshot, dict):
        return ""
    for k, v in snapshot.items():
        if re.sub(r"\s+", "", str(k)) == "雇主责任险":
            return extract_snapshot_plain_text(v)
    return ""


def _scan_eligibility_and_sync_anomalies(
    ref_month: date, *, persist_anomalies: bool = False
) -> dict:
    policies = ensure_subsidy_policies()
    internship_pol = policies[PayrollSubsidyPolicyConfig.PolicyKey.INTERNSHIP_SUBSIDY]
    commute_pol = policies[PayrollSubsidyPolicyConfig.PolicyKey.COMMUTE_SUBSIDY]

    # 1. 见习补贴（AP）：读取人员主库雇主责任险 = 见习人员
    snapshots = list(
        FeishuPersonnelSourceSnapshot.objects.filter(
            source="FEISHU_PERSONNEL_MASTER",
            state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        ).select_related(
            "person", "person__organization", "person__position", "person__work_location_ref"
        )
    )
    from modules.hr.models import EmploymentAssignment
    from modules.hr.services import payroll_confirmed_exits

    m_end = month_end_date(ref_month)
    all_internal_people = list(
        Person.objects.filter(person_type="INTERNAL")
        .select_related("organization", "position", "work_location_ref")
        .order_by("employee_no", "person_id")
    )
    left_candidate_pids = {
        p.person_id
        for p in all_internal_people
        if (p.employment_status or "").strip() == Person.EmploymentStatus.LEFT
    } | {
        snap.person_id
        for snap in snapshots
        if snap.person_id
        and (snap.person.employment_status or "").strip() == Person.EmploymentStatus.LEFT
    }
    confirmed_exits = (
        payroll_confirmed_exits(list(left_candidate_pids)) if left_candidate_pids else {}
    )
    active_people = [
        p
        for p in all_internal_people
        if not _is_person_left_for_month(p, ref_month, confirmed_exits)
        and (
            not (p.hire_date or p.probation_start_date)
            or (p.hire_date or p.probation_start_date) <= m_end
        )
    ]
    all_relevant_pids = {snap.person_id for snap in snapshots if snap.person_id} | {
        p.person_id for p in active_people
    }
    assignments_by_pid = active_assignments_by_person(all_relevant_pids)
    missing_assign_pids = all_relevant_pids - set(assignments_by_pid)
    if missing_assign_pids:
        for row in (
            EmploymentAssignment.objects.filter(
                person_id__in=missing_assign_pids,
                is_primary=True,
                effective_from__lte=m_end,
            )
            .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=m_end))
            .select_related("organization", "position", "work_location")
            .order_by("person_id", "-effective_from", "-pk")
        ):
            assignments_by_pid.setdefault(row.person_id, row)

    internship_expired = bool(
        internship_pol.valid_until_month and ref_month > internship_pol.valid_until_month
    )
    internship_items: list[dict] = []
    internship_eligible_count = 0
    internship_excluded_count = 0

    for snap in snapshots:
        ins_val = _extract_employer_liability_value(snap.snapshot)
        if "见习人员" not in ins_val:
            continue
        p = snap.person
        assignment = assignments_by_pid.get(p.person_id)
        emp_status = (p.employment_status or "").strip()
        is_left = _is_person_left_for_month(p, ref_month, confirmed_exits)
        if is_left:
            eligible = False
            status_lbl = "已离职自动排除"
            note = "员工已离职，不纳入当月见习补贴名单；见习人员不买雇主责任险"
            internship_excluded_count += 1
        elif internship_expired:
            eligible = False
            status_lbl = f"已过有效期（{internship_pol.valid_until_month:%Y-%m}）自动止付"
            note = "超过见习补贴配置截止月，自动止付；见习人员不买雇主责任险"
            internship_excluded_count += 1
        else:
            eligible = True
            status_lbl = "当月有效"
            note = "见习人员不买雇主责任险"
            internship_eligible_count += 1

        internship_items.append(
            {
                "person_id": p.person_id,
                "employee_no": p.employee_no or "",
                "person_name": p.name or "",
                "department_name": person_department_name(p, assignment),
                "position_name": person_position_name(p, assignment),
                "work_location_name": person_work_location_name(p, assignment),
                "employment_type": p.employment_type or "",
                "employment_type_label": EMPLOYMENT_TYPE_LABELS.get(
                    (p.employment_type or "").strip().upper(), p.employment_type or "未标注"
                ),
                "employment_status": emp_status,
                "employment_status_label": EMPLOYMENT_STATUS_LABELS.get(
                    emp_status, emp_status or "未标注"
                ),
                "source_basis": f"雇主责任险：{ins_val}",
                "monthly_standard": fmt_money(internship_pol.monthly_amount),
                "eligible": eligible,
                "status_label": status_lbl,
                "note": note,
            }
        )

    # 2. 线下小语种通勤补贴（AL）双重校验 + 主库岗位/工作地点自相矛盾扫描
    latest_vers = latest_effective_profile_versions(
        [p.person_id for p in active_people], as_of=month_end_date(ref_month)
    )

    commute_items: list[dict] = []
    detected_anomalies: list[dict] = []

    for p in active_people:
        assignment = assignments_by_pid.get(p.person_id)
        pos_name = person_position_name(p, assignment)
        loc_name = person_work_location_name(p, assignment)
        emp_status = (p.employment_status or "").strip()
        is_online_loc = loc_name == "线上" or "线上" in loc_name
        is_offline_loc = bool(loc_name) and not is_online_loc

        # 矛盾检测 A：小语种实习生（线下）但工作地点为线上或空
        if pos_name == MINOR_LANGUAGE_OFFLINE_POSITION:
            if not is_offline_loc:
                detected_anomalies.append(
                    {
                        "dedup_key": f"COMMUTE_LOC:{p.person_id}",
                        "anomaly_kind": PayrollSubsidyAnomaly.AnomalyKind.COMMUTE_LOCATION_CONFLICT,
                        "person": p,
                        "position_name": pos_name,
                        "work_location_name": loc_name or "（空）",
                        "summary": (
                            f"岗位为「{pos_name}」但工作地点为「{loc_name or '未填写'}」，"
                            "不符合线下小语种双重校验，请核正主库或走地点变更审批"
                        ),
                        "details": {"rule": "minor_language_offline_double_check"},
                    }
                )
            elif is_daily_intern_person(p, latest_vers, assignment):
                commute_items.append(
                    {
                        "person_id": p.person_id,
                        "employee_no": p.employee_no or "",
                        "person_name": p.name or "",
                        "department_name": person_department_name(p, assignment),
                        "position_name": pos_name,
                        "work_location_name": loc_name,
                        "employment_type": p.employment_type or "",
                        "employment_type_label": EMPLOYMENT_TYPE_LABELS.get(
                            (p.employment_type or "").strip().upper(), p.employment_type or "未标注"
                        ),
                        "employment_status": emp_status,
                        "employment_status_label": EMPLOYMENT_STATUS_LABELS.get(
                            emp_status, emp_status or "未标注"
                        ),
                        "source_basis": "岗位=小语种实习生（线下）且工作地点为线下（日薪制实习生）",
                        "monthly_standard": fmt_money(commute_pol.monthly_amount),
                        "eligible": True,
                        "status_label": "具备通勤补贴资格",
                        "note": "仅维护资格与月标准额，不做按出勤折算",
                    }
                )
        # 矛盾检测 B：其他岗位名称包含「线下」但工作地点为「线上」
        elif "线下" in pos_name and is_online_loc:
            detected_anomalies.append(
                {
                    "dedup_key": f"OFFLINE_LOC:{p.person_id}",
                    "anomaly_kind": PayrollSubsidyAnomaly.AnomalyKind.OFFLINE_LOCATION_CONFLICT,
                    "person": p,
                    "position_name": pos_name,
                    "work_location_name": loc_name,
                    "summary": (
                        f"岗位含「线下」（{pos_name}）但工作地点为「{loc_name}」，"
                        "主库字段自相矛盾，请核正"
                    ),
                    "details": {"rule": "offline_position_online_location"},
                }
            )
        # 矛盾检测 C：岗位名称包含「线上」但工作地点为线下实体地点
        elif "线上" in pos_name and is_offline_loc:
            detected_anomalies.append(
                {
                    "dedup_key": f"ONLINE_LOC:{p.person_id}",
                    "anomaly_kind": PayrollSubsidyAnomaly.AnomalyKind.ONLINE_LOCATION_CONFLICT,
                    "person": p,
                    "position_name": pos_name,
                    "work_location_name": loc_name,
                    "summary": (
                        f"岗位含「线上」（{pos_name}）但工作地点为「{loc_name}」，"
                        "主库字段自相矛盾，请核正"
                    ),
                    "details": {"rule": "online_position_offline_location"},
                }
            )

    if persist_anomalies:
        now = timezone.now()
        with transaction.atomic():
            active_keys: set[str] = set()
            for item in detected_anomalies:
                active_keys.add(item["dedup_key"])
                p = item["person"]
                obj, created = PayrollSubsidyAnomaly.objects.get_or_create(
                    month=ref_month,
                    dedup_key=item["dedup_key"],
                    defaults={
                        "anomaly_kind": item["anomaly_kind"],
                        "person": p,
                        "employee_no": (p.employee_no or "")[:64],
                        "person_name": (p.name or "")[:128],
                        "position_name": item["position_name"][:128],
                        "work_location_name": item["work_location_name"][:128],
                        "summary": item["summary"][:500],
                        "details": item["details"],
                    },
                )
                if not created:
                    obj.position_name = item["position_name"][:128]
                    obj.work_location_name = item["work_location_name"][:128]
                    obj.summary = item["summary"][:500]
                    obj.details = item["details"]
                    update_fields = [
                        "position_name",
                        "work_location_name",
                        "summary",
                        "details",
                        "updated_at",
                    ]
                    if obj.is_resolved:
                        # 矛盾复发时自动重新打开异常
                        obj.is_resolved = False
                        obj.resolved_at = None
                        obj.resolved_by = None
                        obj.resolved_note = ""
                        update_fields.extend(
                            ["is_resolved", "resolved_at", "resolved_by", "resolved_note"]
                        )
                    obj.save(update_fields=update_fields)

            # 主库已核正一致的历史未解决异常，自动消警标记为已解决
            stale_qs = PayrollSubsidyAnomaly.objects.filter(month=ref_month, is_resolved=False)
            if active_keys:
                stale_qs = stale_qs.exclude(dedup_key__in=active_keys)
            stale_qs.update(
                is_resolved=True,
                resolved_at=now,
                resolved_note="主库岗位与工作地点已核正一致，系统巡检自动消警",
                updated_at=now,
            )

    return {
        "internship_policy": internship_pol,
        "commute_policy": commute_pol,
        "internship_items": internship_items,
        "internship_eligible_count": internship_eligible_count,
        "internship_excluded_count": internship_excluded_count,
        "commute_items": commute_items,
        "commute_eligible_count": len(commute_items),
        "detected_anomalies": detected_anomalies,
    }


def _serialize_anomaly(row: PayrollSubsidyAnomaly) -> dict:
    kind_labels = dict(PayrollSubsidyAnomaly.AnomalyKind.choices)
    return {
        "id": row.pk,
        "month": row.month.strftime("%Y-%m"),
        "anomaly_kind": row.anomaly_kind,
        "anomaly_kind_label": kind_labels.get(row.anomaly_kind, row.anomaly_kind),
        "person_id": row.person_id,
        "employee_no": row.employee_no or "",
        "person_name": row.person_name or "",
        "position_name": row.position_name or "",
        "work_location_name": row.work_location_name or "",
        "summary": row.summary,
        "details": row.details if isinstance(row.details, dict) else {},
        "is_resolved": row.is_resolved,
        "resolved_note": row.resolved_note or "",
        "resolved_at": row.resolved_at.isoformat() if row.resolved_at else None,
        "created_at": row.created_at.isoformat(),
    }


def _serialize_push_log(log: PayrollSubsidyPushLog) -> dict:
    status_labels = dict(PayrollSubsidyPushLog.Status.choices)
    return {
        "id": log.pk,
        "month": log.month.strftime("%Y-%m"),
        "target_role_name": log.target_role_name,
        "recipient_count": log.recipient_count,
        "anomaly_count": log.anomaly_count,
        "status": log.status,
        "status_label": status_labels.get(log.status, log.status),
        "recipients": log.recipients_snapshot if isinstance(log.recipients_snapshot, list) else [],
        "failure_reason": log.failure_reason or "",
        "actor_name": getattr(log, "actor_name", None),
        "created_at": log.created_at.isoformat(),
    }


def _build_eligibility_response(ref_month: date, scan: dict) -> dict:
    policies = [scan["internship_policy"], scan["commute_policy"]]
    attach_user_names(policies, id_field="updated_by_id", name_field="updated_by_name")

    persisted = list(
        PayrollSubsidyAnomaly.objects.filter(month=ref_month).order_by("is_resolved", "-created_at")
    )
    detected_by_key = {item["dedup_key"]: item for item in scan["detected_anomalies"]}
    persisted_keys = {a.dedup_key for a in persisted}
    serialized_anomalies: list[dict] = []
    for a in persisted:
        row_dict = _serialize_anomaly(a)
        detected = detected_by_key.get(a.dedup_key)
        # 若已核正的历史异常在实时扫描中复发，只读投影直接反映未核正状态与最新摘要（不写库）
        if a.is_resolved and detected is not None:
            row_dict["is_resolved"] = False
            row_dict["resolved_note"] = ""
            row_dict["resolved_at"] = None
            row_dict["position_name"] = detected["position_name"][:128]
            row_dict["work_location_name"] = detected["work_location_name"][:128]
            row_dict["summary"] = detected["summary"][:500]
            row_dict["details"] = detected["details"]
        serialized_anomalies.append(row_dict)

    kind_labels = dict(PayrollSubsidyAnomaly.AnomalyKind.choices)
    now_iso = timezone.now().isoformat()
    for item in scan["detected_anomalies"]:
        if item["dedup_key"] in persisted_keys:
            continue
        p = item["person"]
        serialized_anomalies.insert(
            0,
            {
                "id": 0,
                "month": ref_month.strftime("%Y-%m"),
                "anomaly_kind": item["anomaly_kind"],
                "anomaly_kind_label": kind_labels.get(item["anomaly_kind"], item["anomaly_kind"]),
                "person_id": p.person_id,
                "employee_no": (p.employee_no or "")[:64],
                "person_name": (p.name or "")[:128],
                "position_name": item["position_name"][:128],
                "work_location_name": item["work_location_name"][:128],
                "summary": item["summary"][:500],
                "details": item["details"],
                "is_resolved": False,
                "resolved_note": "",
                "resolved_at": None,
                "created_at": now_iso,
            },
        )

    pushes = list(
        PayrollSubsidyPushLog.objects.filter(month=ref_month).order_by("-created_at")[:20]
    )
    attach_user_names(pushes, id_field="actor_id", name_field="actor_name")

    return {
        "month": ref_month.strftime("%Y-%m"),
        "internship_policy": _serialize_policy(scan["internship_policy"]),
        "commute_policy": _serialize_policy(scan["commute_policy"]),
        "internship_items": scan["internship_items"],
        "internship_eligible_count": scan["internship_eligible_count"],
        "internship_excluded_count": scan["internship_excluded_count"],
        "commute_items": scan["commute_items"],
        "commute_eligible_count": scan["commute_eligible_count"],
        "anomalies": serialized_anomalies,
        "open_anomaly_count": sum(1 for a in serialized_anomalies if not a["is_resolved"]),
        "recent_pushes": [_serialize_push_log(p) for p in pushes],
    }


def list_subsidy_eligibility(actor, *, month: str) -> dict:
    """只读查询见习（AP）、小语种通勤（AL）资格与异常，严禁在 GET 中静默写库。"""
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month)
    scan = _scan_eligibility_and_sync_anomalies(ref_month, persist_anomalies=False)
    return _build_eligibility_response(ref_month, scan)


def scan_subsidy_anomalies(actor, *, month: str) -> dict:
    """显式执行岗位/工作地点矛盾巡检：落库新异常、自动消警已核正异常、复发异常重新打开。"""
    user = require_payroll_permission(actor, PERM_MANAGE_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month)
    scan = _scan_eligibility_and_sync_anomalies(ref_month, persist_anomalies=True)
    result = _build_eligibility_response(ref_month, scan)
    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_subsidy.anomalies_scanned",
        object_type="payroll_subsidy_anomaly_scan",
        object_id=ref_month.strftime("%Y-%m"),
        reason=f"执行 {ref_month:%Y-%m} 补贴资格岗位与工作地点矛盾巡检与自动消警",
        detail={
            "month": ref_month.strftime("%Y-%m"),
            "open_anomaly_count": result["open_anomaly_count"],
            "total_anomalies": len(result["anomalies"]),
        },
        public_action="payroll_subsidy.anomalies_scanned",
        public_object_type="payroll_subsidy_ledger",
        public_after={
            "month": ref_month.strftime("%Y-%m"),
            "open_anomaly_count": result["open_anomaly_count"],
        },
    )
    return result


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
    User = get_user_model()
    now = timezone.now()
    today = timezone.localtime(now, SHANGHAI).date()
    recipients_by_uid: dict[int, dict] = {}

    roles = list(
        RoleProfile.objects.filter(is_active=True, group__name__icontains=role_name).select_related(
            "group"
        )
    )
    if not roles and role_name == TARGET_HR_ROLE_NAME:
        roles = list(
            RoleProfile.objects.filter(
                is_active=True, group__name__icontains="人事运营与薪酬"
            ).select_related("group")
        )
    if not roles:
        return []

    role_ids = [r.pk for r in roles]
    group_ids = [r.group_id for r in roles]
    group_users = list(
        User.objects.filter(
            is_active=True, is_integration_principal=False, groups__id__in=group_ids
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
        AuthorizationBinding.objects.filter(role_id__in=role_ids, is_active=True)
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
                    organization_id__in=dept_ids, position_id=b.position_id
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


@transaction.atomic
def push_subsidy_anomalies(
    actor,
    *,
    month: str,
    target_role_name: str = TARGET_HR_ROLE_NAME,
) -> dict:
    """将岗位线下/工作地点线上矛盾异常推送至站内通知中心，并留存推送日志。"""
    user = require_payroll_permission(actor, PERM_MANAGE_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month)
    _scan_eligibility_and_sync_anomalies(ref_month, persist_anomalies=True)

    open_anomalies = list(PayrollSubsidyAnomaly.objects.filter(month=ref_month, is_resolved=False))
    if not open_anomalies:
        raise HttpError(409, f"{ref_month:%Y-%m} 当前没有未处理的补贴资格矛盾异常，无需推送")

    role_name = (target_role_name or TARGET_HR_ROLE_NAME).strip() or TARGET_HR_ROLE_NAME
    recipients = _resolve_target_role_recipients(role_name)
    if not recipients:
        push_log = PayrollSubsidyPushLog.objects.create(
            month=ref_month,
            target_role_name=role_name[:128],
            recipient_count=0,
            anomaly_count=len(open_anomalies),
            status=PayrollSubsidyPushLog.Status.NO_RECIPIENTS,
            recipients_snapshot=[],
            failure_reason=f"未找到角色「{role_name}」对应的在职系统账号",
            actor=user,
        )
    else:
        push_log = PayrollSubsidyPushLog.objects.create(
            month=ref_month,
            target_role_name=role_name[:128],
            recipient_count=len(recipients),
            anomaly_count=len(open_anomalies),
            status=PayrollSubsidyPushLog.Status.SENT,
            recipients_snapshot=recipients,
            failure_reason="",
            actor=user,
        )
        title = f"{ref_month:%Y-%m} 补贴资格岗位与工作地点矛盾预警（{len(open_anomalies)} 条）"
        sample_names = "、".join(f"{a.person_name or a.employee_no}" for a in open_anomalies[:5])
        reason = (
            f"发现 {len(open_anomalies)} 条主库岗位与工作地点自相矛盾记录"
            f"（如：{sample_names}），请前往补贴台账核正。"
        )
        target_url = f"/payroll/subsidies?month={ref_month:%Y-%m}&tab=eligibility"
        PayrollSubsidyNotice.objects.bulk_create(
            [
                PayrollSubsidyNotice(
                    push_log=push_log,
                    recipient_id=r["user_id"],
                    title=title[:200],
                    reason=reason[:500],
                    severity="warning",
                    target_url=target_url,
                )
                for r in recipients
            ]
        )

    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_subsidy.anomalies_pushed",
        object_type="payroll_subsidy_push_log",
        object_id=push_log.pk,
        reason=f"推送 {ref_month:%Y-%m} 补贴资格矛盾异常至「{role_name}」",
        detail={
            "month": ref_month.strftime("%Y-%m"),
            "anomaly_count": len(open_anomalies),
            "recipient_count": push_log.recipient_count,
            "status": push_log.status,
        },
        public_action="payroll_subsidy.anomalies_pushed",
        public_object_type="payroll_subsidy_ledger",
        public_after={
            "month": ref_month.strftime("%Y-%m"),
            "push_log_id": push_log.pk,
            "recipient_count": push_log.recipient_count,
            "status": push_log.status,
        },
    )
    attach_user_names([push_log], id_field="actor_id", name_field="actor_name")
    return _serialize_push_log(push_log)


def get_subsidy_push_log(actor, push_log_id: int) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    log = get_object_or_404(PayrollSubsidyPushLog, pk=push_log_id)
    attach_user_names([log], id_field="actor_id", name_field="actor_name")
    return _serialize_push_log(log)


@transaction.atomic
def resolve_subsidy_anomaly(actor, *, anomaly_id: int, resolution_note: str) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_SUBSIDY_LEDGERS)
    note = (resolution_note or "").strip()
    if not note:
        raise HttpError(422, "请填写核正处理说明")
    anomaly = get_object_or_404(PayrollSubsidyAnomaly.objects.select_for_update(), pk=anomaly_id)
    anomaly.is_resolved = True
    anomaly.resolved_note = note[:500]
    anomaly.resolved_by = user
    anomaly.resolved_at = timezone.now()
    anomaly.save(
        update_fields=["is_resolved", "resolved_note", "resolved_by", "resolved_at", "updated_at"]
    )

    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_subsidy.anomaly_resolved",
        object_type="payroll_subsidy_anomaly",
        object_id=anomaly.pk,
        person_id=anomaly.person_id,
        reason=note,
        detail={"month": anomaly.month.strftime("%Y-%m"), "anomaly_kind": anomaly.anomaly_kind},
        public_action="payroll_subsidy.anomaly_resolved",
        public_object_type="payroll_subsidy_ledger",
        public_after={"anomaly_id": anomaly.pk, "month": anomaly.month.strftime("%Y-%m")},
    )
    return _serialize_anomaly(anomaly)


def get_subsidy_anomaly(actor, anomaly_id: int) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    anomaly = get_object_or_404(PayrollSubsidyAnomaly, pk=anomaly_id)
    return _serialize_anomaly(anomaly)


def payroll_subsidy_notifications(actor, *, unread_only: bool = False):
    """供站内通知中心读取当前用户的补贴资格矛盾预警通知。"""
    if not getattr(actor, "pk", None) or not getattr(actor, "is_active", False):
        return PayrollSubsidyNotice.objects.none()
    qs = PayrollSubsidyNotice.objects.filter(recipient=actor)
    if unread_only:
        qs = qs.filter(read_at__isnull=True)
    return qs


def read_payroll_subsidy_notifications(actor, ids=None):
    """供站内通知中心将补贴资格矛盾预警通知标记为已读。"""
    qs = payroll_subsidy_notifications(actor, unread_only=True)
    if ids is not None:
        qs = qs.filter(pk__in=ids)
    qs.update(read_at=timezone.now())


# ---------------------------------------------------------------------------
# 5.4 Training Subsidy Read-Only View (strictly read-only, never writes lock)
# ---------------------------------------------------------------------------


def _candidate_display_info(cand: Candidate) -> tuple[str, str]:
    details = cand.details if isinstance(cand.details, dict) else {}
    name = ""
    emp_no = ""
    for k in ("name", "姓名", "candidate_name"):
        v = details.get(k)
        if isinstance(v, str) and v.strip():
            name = v.strip()
            break
    for k in ("employee_no", "员工编号", "工号"):
        v = details.get(k)
        if isinstance(v, str) and v.strip():
            emp_no = v.strip()
            break
    return name or f"候选人#{cand.pk}", emp_no


def list_training_subsidies_readonly(
    actor,
    *,
    month: str | None = None,
    basis: str = "",
    keyword: str = "",
) -> dict:
    """5.4 培训补贴只读展示视图：调用 read_training_subsidies，严禁修改原表或锁账时间。"""
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month) if month else None

    qs = TrainingSubsidyPayable.objects.select_related(
        "candidate", "candidate__training_project", "candidate__training_department"
    ).order_by("-updated_at", "-pk")
    if basis:
        qs = qs.filter(basis=basis)
    if ref_month:
        start_dt = datetime.combine(ref_month, time.min, tzinfo=SHANGHAI)
        end_dt = datetime.combine(next_month_start(ref_month), time.min, tzinfo=SHANGHAI)
        qs = qs.filter(updated_at__gte=start_dt, updated_at__lt=end_dt)

    payables = list(qs)
    candidate_ids = [p.candidate_id for p in payables]
    # 严格通过既有只读服务 read_training_subsidies 读取金额口径
    readonly_facts = (
        read_training_subsidies(candidate_ids, include_amount=True) if candidate_ids else {}
    )

    kw = (keyword or "").strip().lower()
    items: list[dict] = []
    total_amount = Decimal("0.00")

    for p in payables:
        fact = readonly_facts.get(p.candidate_id) or {}
        cand = p.candidate
        cname, emp_no = _candidate_display_info(cand)
        proj_name = (
            (cand.training_project.project_name or "")
            if cand.training_project_id and cand.training_project
            else ""
        )
        dept_name = (
            (cand.training_department.organization_name or "")
            if cand.training_department_id and cand.training_department
            else ""
        )
        if kw and not (
            kw in cname.lower()
            or kw in emp_no.lower()
            or kw in proj_name.lower()
            or kw in dept_name.lower()
        ):
            continue
        amt = Decimal(str(fact.get("amount", p.amount))).quantize(Decimal("0.01"))
        days_val = Decimal(str(fact.get("days", p.days)))
        revisions = (
            fact.get("revisions") if isinstance(fact.get("revisions"), list) else p.revisions
        )
        total_amount += amt
        items.append(
            {
                "payable_id": p.pk,
                "candidate_id": p.candidate_id,
                "candidate_name": cname,
                "employee_no": emp_no,
                "project_name": proj_name,
                "department_name": dept_name,
                "basis": p.basis,
                "basis_label": TRAINING_BASIS_LABELS.get(p.basis, p.basis),
                "days": fmt_days(days_val),
                "amount": fmt_money(amt),
                "downstream_locked_at": p.downstream_locked_at.isoformat()
                if p.downstream_locked_at
                else None,
                "revision_count": len(revisions) if isinstance(revisions, list) else 0,
                "updated_at": p.updated_at.isoformat(),
            }
        )

    return {
        "month": ref_month.strftime("%Y-%m") if ref_month else None,
        "total_count": len(items),
        "total_amount": fmt_money(total_amount),
        "readonly_notice": (
            "本视图仅只读展示上游候选人培训补贴应发记录，不修改原记录，不回写锁账状态。"
        ),
        "items": items,
    }


def export_training_subsidies_csv(actor, *, month: str | None = None, reason: str = "") -> dict:
    user = require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    data = list_training_subsidies_readonly(user, month=month)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "候选人ID",
            "候选人姓名",
            "员工编号",
            "所属项目",
            "所属部门",
            "补贴依据",
            "培训天数",
            "应发金额(元)",
            "更正次数",
            "锁账状态",
            "最近更新时间",
        ]
    )
    for row in data["items"]:
        writer.writerow(
            [
                row["candidate_id"],
                csv_safe_text(row["candidate_name"]),
                csv_safe_text(row["employee_no"]),
                csv_safe_text(row["project_name"]),
                csv_safe_text(row["department_name"]),
                row["basis_label"],
                row["days"],
                row["amount"],
                row["revision_count"],
                "已锁账" if row["downstream_locked_at"] else "未锁账（只读展示）",
                row["updated_at"],
            ]
        )
    content_csv = "\ufeff" + buf.getvalue()
    sha = hashlib.sha256(content_csv.encode("utf-8")).hexdigest()
    suffix = data["month"] or "all"
    filename = f"training-subsidies-readonly-{suffix}.csv"
    log = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_subsidy.training_exported",
        object_type="payroll_training_subsidy_export",
        object_id=suffix,
        reason=(reason or "").strip() or f"导出 {suffix} 培训补贴只读核对表",
        export_sha256=sha,
        detail={"filename": filename, "month": data["month"], "row_count": len(data["items"])},
        public_action="payroll_subsidy.training_exported",
        public_object_type="payroll_subsidy_ledger",
        public_after={
            "month": suffix,
            "row_count": len(data["items"]),
            "export_sha256": sha,
        },
    )
    return {
        "filename": filename,
        "content_csv": content_csv,
        "row_count": len(data["items"]),
        "export_sha256": sha,
        "audit_log_id": log.pk,
    }


def export_special_subsidies_csv(actor, *, month: str | None = None, reason: str = "") -> dict:
    """受控导出专项补贴台账（AK）标准 CSV 底表，记录敏感导出审计与 SHA256。"""
    user = require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    data = list_special_subsidies(user, month=month)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "审批单号",
            "审批实例ID",
            "申请类型",
            "补贴类型",
            "员工编号",
            "姓名",
            "在职状态",
            "补贴金额(元)",
            "首期发放月",
            "预计末期月",
            "当月状态",
            "本月是否领取",
            "审批状态",
            "申请理由",
            "明细备注",
            "状态说明",
        ]
    )
    for row in data["items"]:
        eligible_text = (
            "未确认"
            if row["month_eligible_to_receive"] is None
            else ("领取" if row["month_eligible_to_receive"] else "停发/不领取")
        )
        writer.writerow(
            [
                csv_safe_text(row["serial_number"]),
                csv_safe_text(row["instance_code"]),
                csv_safe_text(row["application_type"]),
                row["subsidy_kind_label"],
                csv_safe_text(row["employee_no"]),
                csv_safe_text(row["person_name"]),
                row["employment_status_label"],
                row["amount"],
                row["first_payout_month"] or "",
                row["last_payout_month"] or "",
                row["status_label"],
                eligible_text,
                row["feishu_status_label"],
                csv_safe_text(row["reason"]),
                csv_safe_text(row["remark"]),
                csv_safe_text(row["status_note"]),
            ]
        )
    content_csv = "\ufeff" + buf.getvalue()
    sha = hashlib.sha256(content_csv.encode("utf-8")).hexdigest()
    suffix = data["month"] or "all"
    filename = f"special-subsidies-ak-{suffix}.csv"
    log = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_subsidy.special_exported",
        object_type="payroll_special_subsidy_export",
        object_id=suffix,
        reason=(reason or "").strip() or f"导出 {suffix} 专项补贴台账（AK）",
        export_sha256=sha,
        detail={"filename": filename, "month": data["month"], "row_count": len(data["items"])},
        public_action="payroll_subsidy.special_exported",
        public_object_type="payroll_subsidy_ledger",
        public_after={"month": suffix, "row_count": len(data["items"]), "export_sha256": sha},
    )
    return {
        "filename": filename,
        "content_csv": content_csv,
        "row_count": len(data["items"]),
        "export_sha256": sha,
        "audit_log_id": log.pk,
    }


def export_referral_bonuses_csv(actor, *, month: str | None = None, reason: str = "") -> dict:
    """受控导出内推奖励独立子台账标准 CSV 底表，记录敏感导出审计与 SHA256。"""
    user = require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    data = list_referral_bonuses(user, month=month)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "员工编号",
            "内推人姓名",
            "在职状态",
            "归属发薪月",
            "内推奖励金额(元)",
            "来源方式",
            "被推荐人/来源标识",
            "备注",
            "录入人",
            "创建时间",
        ]
    )
    for row in data["items"]:
        writer.writerow(
            [
                csv_safe_text(row["employee_no"]),
                csv_safe_text(row["person_name"]),
                row["employment_status_label"],
                row["payout_month"],
                row["amount"],
                row["source_kind_label"],
                csv_safe_text(row["source_key"]),
                csv_safe_text(row["note"]),
                csv_safe_text(row["created_by_name"]),
                row["created_at"],
            ]
        )
    content_csv = "\ufeff" + buf.getvalue()
    sha = hashlib.sha256(content_csv.encode("utf-8")).hexdigest()
    suffix = data["month"] or "all"
    filename = f"referral-bonuses-{suffix}.csv"
    log = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_subsidy.referrals_exported",
        object_type="payroll_referral_bonus_export",
        object_id=suffix,
        reason=(reason or "").strip() or f"导出 {suffix} 内推奖励独立子台账",
        export_sha256=sha,
        detail={"filename": filename, "month": data["month"], "row_count": len(data["items"])},
        public_action="payroll_subsidy.referrals_exported",
        public_object_type="payroll_subsidy_ledger",
        public_after={"month": suffix, "row_count": len(data["items"]), "export_sha256": sha},
    )
    return {
        "filename": filename,
        "content_csv": content_csv,
        "row_count": len(data["items"]),
        "export_sha256": sha,
        "audit_log_id": log.pk,
    }


def export_internship_subsidies_csv(actor, *, month: str | None = None, reason: str = "") -> dict:
    """受控导出见习补贴（AP）名单标准 CSV，记录敏感导出审计与 SHA256。"""
    user = require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month)
    m_str = ref_month.strftime("%Y-%m")
    data = list_subsidy_eligibility(user, month=m_str)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "归属月",
            "员工编号",
            "姓名",
            "所属部门",
            "岗位名称",
            "工作地点",
            "雇佣类型",
            "在职状态",
            "判定依据",
            "月标准额(元)",
            "当月是否有效",
            "状态说明",
            "备注",
        ]
    )
    for row in data["internship_items"]:
        writer.writerow(
            [
                m_str,
                csv_safe_text(row["employee_no"]),
                csv_safe_text(row["person_name"]),
                csv_safe_text(row["department_name"]),
                csv_safe_text(row["position_name"]),
                csv_safe_text(row["work_location_name"]),
                row["employment_type_label"],
                row["employment_status_label"],
                csv_safe_text(row["source_basis"]),
                row["monthly_standard"],
                "有效" if row["eligible"] else "不发放/已排除",
                row["status_label"],
                csv_safe_text(row["note"]),
            ]
        )
    content_csv = "\ufeff" + buf.getvalue()
    sha = hashlib.sha256(content_csv.encode("utf-8")).hexdigest()
    filename = f"internship-subsidies-ap-{m_str}.csv"
    log = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_subsidy.internship_exported",
        object_type="payroll_internship_subsidy_export",
        object_id=m_str,
        reason=(reason or "").strip() or f"导出 {m_str} 见习补贴（AP）名单",
        export_sha256=sha,
        detail={
            "filename": filename,
            "month": m_str,
            "row_count": len(data["internship_items"]),
        },
        public_action="payroll_subsidy.internship_exported",
        public_object_type="payroll_subsidy_ledger",
        public_after={
            "month": m_str,
            "row_count": len(data["internship_items"]),
            "export_sha256": sha,
        },
    )
    return {
        "filename": filename,
        "content_csv": content_csv,
        "row_count": len(data["internship_items"]),
        "export_sha256": sha,
        "audit_log_id": log.pk,
    }


def export_commute_subsidies_csv(actor, *, month: str | None = None, reason: str = "") -> dict:
    """受控导出线下小语种通勤补贴（AL）资格名单标准 CSV，记录敏感导出审计与 SHA256。"""
    user = require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month)
    m_str = ref_month.strftime("%Y-%m")
    data = list_subsidy_eligibility(user, month=m_str)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "归属月",
            "员工编号",
            "姓名",
            "所属部门",
            "岗位名称",
            "工作地点",
            "雇佣类型",
            "在职状态",
            "双重校验依据",
            "月标准额(元)",
            "资格状态",
            "备注",
        ]
    )
    for row in data["commute_items"]:
        writer.writerow(
            [
                m_str,
                csv_safe_text(row["employee_no"]),
                csv_safe_text(row["person_name"]),
                csv_safe_text(row["department_name"]),
                csv_safe_text(row["position_name"]),
                csv_safe_text(row["work_location_name"]),
                row["employment_type_label"],
                row["employment_status_label"],
                csv_safe_text(row["source_basis"]),
                row["monthly_standard"],
                row["status_label"],
                csv_safe_text(row["note"]),
            ]
        )
    content_csv = "\ufeff" + buf.getvalue()
    sha = hashlib.sha256(content_csv.encode("utf-8")).hexdigest()
    filename = f"commute-subsidies-al-{m_str}.csv"
    log = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_subsidy.commute_exported",
        object_type="payroll_commute_subsidy_export",
        object_id=m_str,
        reason=(reason or "").strip() or f"导出 {m_str} 线下小语种通勤补贴（AL）资格名单",
        export_sha256=sha,
        detail={"filename": filename, "month": m_str, "row_count": len(data["commute_items"])},
        public_action="payroll_subsidy.commute_exported",
        public_object_type="payroll_subsidy_ledger",
        public_after={
            "month": m_str,
            "row_count": len(data["commute_items"]),
            "export_sha256": sha,
        },
    )
    return {
        "filename": filename,
        "content_csv": content_csv,
        "row_count": len(data["commute_items"]),
        "export_sha256": sha,
        "audit_log_id": log.pk,
    }


def get_subsidy_export_audit_replay(actor, audit_log_id: int) -> dict:
    """CLI 幂等回放：绝不回放 CSV 明文，仅返回审计摘要与 SHA256 指纹。"""
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    log = get_object_or_404(
        PayrollSensitiveAuditLog,
        pk=audit_log_id,
        action__in=(
            "payroll_subsidy.special_exported",
            "payroll_subsidy.referrals_exported",
            "payroll_subsidy.internship_exported",
            "payroll_subsidy.commute_exported",
            "payroll_subsidy.training_exported",
            "payroll_retention.qualified_exported",
        ),
    )
    d = log.detail_json if isinstance(log.detail_json, dict) else {}
    return {
        "filename": str(d.get("filename") or ""),
        "content_csv": "",
        "row_count": int(d.get("row_count") or 0),
        "export_sha256": log.export_sha256 or "",
        "audit_log_id": log.pk,
    }


# ---------------------------------------------------------------------------
# Unified Overview
# ---------------------------------------------------------------------------


def subsidy_ledgers_overview(actor, *, month: str) -> dict:
    user = require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month)
    policies = ensure_subsidy_policies()
    special = list_special_subsidies(user, month=ref_month.strftime("%Y-%m"))
    referrals = list_referral_bonuses(user, month=ref_month.strftime("%Y-%m"))
    elig = list_subsidy_eligibility(user, month=ref_month.strftime("%Y-%m"))
    training = list_training_subsidies_readonly(user, month=ref_month.strftime("%Y-%m"))

    ret_pol = policies[PayrollSubsidyPolicyConfig.PolicyKey.RETENTION_SUBSIDY]
    current_tenures = list(PayrollRetentionTenure.objects.filter(is_current=True))
    ret_accumulating = 0
    ret_pending_next = 0
    ret_active_month = 0
    for t in current_tenures:
        if t.status in {
            PayrollRetentionTenure.Status.CANCELLED_CONVERSION,
            PayrollRetentionTenure.Status.RESIGNED_RESET,
        }:
            continue
        if t.effective_month and ref_month >= t.effective_month:
            ret_active_month += 1
        elif t.qualified_month and ref_month >= t.qualified_month:
            ret_pending_next += 1
        else:
            ret_accumulating += 1

    return {
        "month": ref_month.strftime("%Y-%m"),
        "configured_approval_codes": list(configured_special_subsidy_approval_codes()),
        "special_active_count": special["active_count"],
        "special_active_amount": special["active_amount"],
        "special_excluded_count": special["excluded_count"],
        "special_unmatched_count": special["unmatched_count"],
        "referral_count": referrals["total_count"],
        "referral_amount": referrals["total_amount"],
        "internship_active_count": elig["internship_eligible_count"],
        "internship_monthly_standard": fmt_money(
            policies[PayrollSubsidyPolicyConfig.PolicyKey.INTERNSHIP_SUBSIDY].monthly_amount
        ),
        "internship_valid_until_month": (
            policies[
                PayrollSubsidyPolicyConfig.PolicyKey.INTERNSHIP_SUBSIDY
            ].valid_until_month.strftime("%Y-%m")
            if policies[PayrollSubsidyPolicyConfig.PolicyKey.INTERNSHIP_SUBSIDY].valid_until_month
            else None
        ),
        "commute_eligible_count": elig["commute_eligible_count"],
        "commute_monthly_standard": fmt_money(
            policies[PayrollSubsidyPolicyConfig.PolicyKey.COMMUTE_SUBSIDY].monthly_amount
        ),
        "open_anomaly_count": elig["open_anomaly_count"],
        "retention_accumulating_count": ret_accumulating,
        "retention_qualified_pending_count": ret_pending_next,
        "retention_active_for_month_count": ret_active_month,
        "retention_threshold_days": fmt_days(ret_pol.threshold_days or Decimal("50")),
        "retention_monthly_standard": fmt_money(ret_pol.monthly_amount),
        "training_payable_count": training["total_count"],
        "training_payable_amount": training["total_amount"],
        "can_manage": can_manage_subsidy_ledgers(user),
    }
