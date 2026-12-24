"""薪资体系一期闭环四：社保（五险）独立参保台账、两轮增减员回执与重庆/成都双模板对账。

严格遵循《MMOS 2.16.0 薪资体系一期五大基础闭环开发交付文档》第 7 章与红线约束：
1. 本闭环严格纯化为五险（养老、基本医疗、大额医疗互助、失业、工伤），严禁混入公积金；
2. 独立权限隔离（payroll.view_social_security / payroll.manage_social_security），
   身份证号明文仅在受控导出且具备 payroll.export_sensitive_payroll 权限时解密输出，
   绝不写入普通日志或公共 BusinessOperation；
3. 回执驱动状态机：入离职审批绝不自动将员工置为「在保」或「已停保」，必须上传受控回执
   凭证（FileObject, owner_kind=PAYROLL_SOCIAL_RECEIPT）并确认办结后才驱动状态变更；
4. 每月倒数第 3 个工作日停保提醒严格依赖企业工作日历（fail-closed）；离职逾期实缴费用
   自动归集到「公司承担离职逾期社保费用台账」，绝不向离职员工追缴或流向负实发算薪；
5. 重庆 16+10 列（.xls/.xlsx）与成都 7 列（.xlsx/.xls）多文件混合批量导入：
   - 全文本读取身份证号，结合脱敏与查重摘要防科学计数法与重复导入；
   - 重庆 10 列税票表独立入库仅作主体总额交叉核验，绝不重复计入按人扣款；
   - 5 类智能对账预警（在保漏缴、停保/不在册多缴、姓名不符、身份证异常/重复、金额波动）。
"""

from __future__ import annotations

import calendar
import contextlib
import csv
import hashlib
import io
import json
import math
import re
import xml.etree.ElementTree as ET
import zlib
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import PurePath
from zipfile import BadZipFile, ZipFile

import xlrd
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.db.models import F, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from modules.hr.models import Person, ProbationConversion, Resignation
from modules.iam.services import user_display_names
from modules.integration.services import upload_social_security_receipt
from modules.organization.services import company_calendar_projection, sole_calendar_company_id

from ..models import (
    PayrollEntity,
    PayrollPersonIdentity,
    PayrollPersonProfile,
    PayrollProfileVersion,
    PayrollSensitiveAuditLog,
    PayrollSocialBaseHistory,
    PayrollSocialChangeTask,
    PayrollSocialImportBatch,
    PayrollSocialMonthlySummary,
    PayrollSocialOverdueCompanyExpense,
    PayrollSocialPaymentDetail,
    PayrollSocialReconciliationAlert,
    PayrollSocialSecurityNotice,
    PayrollSocialSecurityProfile,
    PayrollSocialTaxReceipt,
)
from .import_numbers import import_decimal
from .payroll_access import (
    PERM_EXPORT_SENSITIVE,
    PERM_MANAGE_SOCIAL_SECURITY,
    PERM_VIEW_SOCIAL_SECURITY,
    can_manage_social_security,
    has_payroll_permission,
    payroll_permission_recipient_user_ids,
    require_payroll_permission,
)
from .payroll_audit import SHANGHAI, record_payroll_sensitive_audit
from .payroll_identity import (
    canonical_id_number,
    decrypt_id_number,
    id_number_digest_for_lookup,
    mask_id_number,
)
from .subsidy_ledgers import latest_effective_profile_versions

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_XLSX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_BATCH_FILES = 30
TWO_PLACES = Decimal("0.01")
SIX_PLACES = Decimal("0.000001")
MAX_MONEY_AMOUNT = Decimal("9999999999.99")
SOCIAL_LOCK_NAMESPACE = 88514
SUMMARY_ROW_PREFIXES = (
    "合计",
    "总计",
    "小计",
    "本页小计",
    "本页合计",
    "汇总",
    "grandtotal",
    "total",
)
_EXCEL_ERROR_LITERALS = frozenset(
    {"#N/A", "#VALUE!", "#REF!", "#DIV/0!", "#NAME?", "#NUM!", "#NULL!", "#ERROR!"}
)
_FORMULA_TRIGGER_CHARS = ("=", "+", "-", "@")
_ID_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_ID_CHECKSUMS = "10X98765432"

PROFILE_STATUS_LABELS = dict(PayrollSocialSecurityProfile.Status.choices)
TASK_TYPE_LABELS = dict(PayrollSocialChangeTask.TaskType.choices)
BATCH_ROUND_LABELS = dict(PayrollSocialChangeTask.BatchRound.choices)
TASK_STATUS_LABELS = dict(PayrollSocialChangeTask.Status.choices)
TRIGGER_SOURCE_LABELS = dict(PayrollSocialChangeTask.TriggerSource.choices)
RECON_STATUS_LABELS = dict(PayrollSocialMonthlySummary.ReconciliationStatus.choices)
ALERT_KIND_LABELS = dict(PayrollSocialReconciliationAlert.AlertKind.choices)
INSURANCE_LABELS = dict(PayrollSocialPaymentDetail.InsuranceType.choices)
PAYER_SIDE_LABELS = dict(PayrollSocialPaymentDetail.PayerSide.choices)
OVERDUE_SOURCE_LABELS = dict(PayrollSocialOverdueCompanyExpense.SourceType.choices)
TEMPLATE_LABELS = {
    "CQ_16": "重庆16列申报明细",
    "CQ_10_TAX_RECEIPT": "重庆10列税票汇总（仅总额核验）",
    "CD_7": "成都7列单险种明细",
    "UNKNOWN": "未识别模板",
}

ALL_ALERT_KINDS = [choice for choice, _ in PayrollSocialReconciliationAlert.AlertKind.choices]


# ---------------------------------------------------------------------------
# 基础工具函数
# ---------------------------------------------------------------------------


def _month_bounds(month_str: str | None) -> tuple[date, date, str]:
    if not month_str:
        today = timezone.localtime(timezone.now(), SHANGHAI).date()
        first = date(today.year, today.month, 1)
    else:
        clean = str(month_str).strip()
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", clean):
            raise HttpError(422, "月份格式必须为 YYYY-MM")
        year, mon = int(clean[:4]), int(clean[5:7])
        if mon < 1 or mon > 12:
            raise HttpError(422, "月份不在有效范围（01-12）")
        first = date(year, mon, 1)
    last_day = calendar.monthrange(first.year, first.month)[1]
    return first, date(first.year, first.month, last_day), f"{first.year:04d}-{first.month:02d}"


def _parse_optional_month(month_str: str | None) -> date | None:
    if not month_str:
        return None
    first, _, _ = _month_bounds(month_str)
    return first


def _next_month(month_start: date) -> date:
    if month_start.month == 12:
        return date(month_start.year + 1, 1, 1)
    return date(month_start.year, month_start.month + 1, 1)


def _prev_month(month_start: date) -> date:
    if month_start.month == 1:
        return date(month_start.year - 1, 12, 1)
    return date(month_start.year, month_start.month - 1, 1)


def _month_end(month_start: date) -> date:
    return _next_month(month_start) - timedelta(days=1)


def _fmt_month(value: date | None) -> str | None:
    if value is None:
        return None
    return f"{value.year:04d}-{value.month:02d}"


def _quantize_money(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _money_str(value: Decimal | None) -> str:
    if value is None:
        return "0.00"
    return f"{_quantize_money(value):.2f}"


def _iso_dt(value: datetime | None) -> str | None:
    if value is None:
        return None
    return timezone.localtime(value, SHANGHAI).isoformat()


class _ExcelTextNumber(str):
    """标记长数字文本（如身份证号/银行卡号），在 CSV 导出时以制表符前缀防 Excel 科学计数法截断。"""


def _csv_cell(value: object) -> str:
    if isinstance(value, _ExcelTextNumber):
        text = str(value).strip()
        if not text:
            return ""
        if text[0] in _FORMULA_TRIGGER_CHARS:
            return "\t'" + text
        return "\t" + text
    text = "" if value is None else str(value)
    if text and (text[0] in ("\t", "\r", "\n") or text.lstrip()[:1] in _FORMULA_TRIGGER_CHARS):
        return "'" + text
    return text


def _is_summary_row_text(text: str) -> bool:
    norm = re.sub(r"[\s:：()（）\[\]【】]", "", text or "").lower()
    if not norm:
        return False
    return any(norm.startswith(prefix) for prefix in SUMMARY_ROW_PREFIXES)


def _is_excel_error_text(value: object) -> bool:
    if isinstance(value, str):
        return value.strip().upper() in _EXCEL_ERROR_LITERALS
    return False


def _build_csv(headers: list[str], rows: list[list[object]]) -> tuple[str, str]:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_csv_cell(c) for c in row])
    content = "\ufeff" + buf.getvalue()
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return content, digest


def _pg_lock_key(tag: str) -> int:
    digest = hashlib.sha256(tag.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big", signed=True)


def _acquire_advisory_xact_lock(tag: str) -> None:
    if connection.vendor == "postgresql":
        with connection.cursor() as cur:
            cur.execute(
                "SELECT pg_advisory_xact_lock(%s, %s)",
                [SOCIAL_LOCK_NAMESPACE, _pg_lock_key(tag)],
            )


def _cell_to_exact_text(value: object) -> str:
    """严格按文本读取单元格，绝不让 18 位身份证变成科学计数法。"""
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
        if not math.isfinite(value):
            return ""
        dec = Decimal(str(value))
        if dec == dec.to_integral_value():
            return format(dec.to_integral_value(), "f")
        return format(dec.normalize(), "f")
    if isinstance(value, Decimal):
        if not value.is_finite():
            return ""
        if value == value.to_integral_value():
            return format(value.to_integral_value(), "f")
        return format(value.normalize(), "f")
    return str(value).strip()


def _normalize_header(text: str) -> str:
    return re.sub(r"[\s_\-:：（）()\[\]【】/\\]", "", text or "").lower()


def _parse_money_cell(value: object, *, detail: bool = False) -> Decimal | None:
    amount = import_decimal(value)
    if amount is None or not 0 <= amount <= MAX_MONEY_AMOUNT:
        return None
    return amount if detail else _quantize_money(amount)


def _detail_hashes(identity: str, amount: Decimal) -> tuple[str, str]:
    # 历史导入先四舍五入到分才生成键。新版键保留精度，旧键仅用于核对旧记录。
    exact = format(amount.normalize(), "f") if amount else "0"
    return (
        hashlib.sha256(f"dtl2|{identity}|{exact}".encode()).hexdigest(),
        hashlib.sha256(f"dtl|{identity}|{_money_str(amount)}".encode()).hexdigest(),
    )


def _parse_rate_cell(value: object) -> Decimal:
    if value is None or value == "":
        return Decimal("0.000000")
    raw = _cell_to_exact_text(value).strip()
    if not raw or raw in {"-", "—"}:
        return Decimal("0.000000")
    is_pct = raw.endswith("%")
    if is_pct:
        raw = raw[:-1].strip()
    dec = import_decimal(raw, money=False)
    if dec is None or not dec.is_finite() or dec < Decimal("0"):
        return Decimal("0.000000")
    if is_pct:
        dec = dec / Decimal("100")
    if dec > Decimal("99.999999"):
        return Decimal("0.000000")
    return dec.quantize(SIX_PLACES, rounding=ROUND_HALF_UP)


def _parse_date_cell(value: object) -> date | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _cell_to_exact_text(value)
    if not text:
        return None
    # strptime 的 %m、%d 允许单个数字，直接按 %Y%m%d 会把 202611 读成 1 月 1 日。
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d"):
        if fmt == "%Y%m%d" and len(text) != 8:
            continue
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    if text[10:11] in {"T", " "}:
        try:
            return datetime.fromisoformat(text).date()
        except ValueError:
            return None
    m = re.fullmatch(r"(\d{4})[-/.]?(\d{2})", text)
    if m:
        year, mon = int(m.group(1)), int(m.group(2))
        if 1990 <= year <= 2100 and 1 <= mon <= 12:
            return date(year, mon, 1)
    return None


def _payment_period(start_cell, end_cell, default_month):
    start = _parse_date_cell(start_cell)
    end = _parse_date_cell(end_cell)
    for value, parsed, label in ((start_cell, start, "起"), (end_cell, end, "止")):
        if parsed is None and value is not None and str(value).strip():
            raise ValueError(f"费款所属日期{label}格式无效")
    start = start or default_month
    fee_month = start.replace(day=1)
    end = end or _month_end(fee_month)
    if end < start:
        raise ValueError(
            f"费款所属日期止（{end.isoformat()}）不可早于费款所属日期起（{start.isoformat()}）"
        )
    return start, end, fee_month


@sensitive_variables()
def _compute_id_digest(raw_id: str) -> tuple[str, str, bool]:
    """返回 (id_digest, id_masked, is_valid)，严禁保留明文。"""
    canonical = canonical_id_number(raw_id)
    if not canonical:
        return "", "", False
    # 检测科学计数法污染或非法长度
    valid = True
    if "E+" in canonical or "E-" in canonical:
        valid = False
    elif len(canonical) == 18 and canonical[:17].isdigit():
        total = sum(int(canonical[i]) * _ID_WEIGHTS[i] for i in range(17))
        expected = _ID_CHECKSUMS[total % 11]
        valid = canonical[17] == expected
    elif len(canonical) == 15 and canonical.isdigit():
        valid = True
    elif re.fullmatch(r"[0-9A-Z]{8,32}", canonical):
        # 护照/港澳台居民居住证等其他合法证件
        valid = len(canonical) >= 8
    else:
        valid = False

    lookup_digest = id_number_digest_for_lookup(canonical)
    if lookup_digest is None:
        raise HttpError(503, "身份摘要密钥未配置，暂无法处理证件号")
    masked = mask_id_number(canonical)
    return lookup_digest, masked, valid


def _resolve_social_notice_recipients(actor) -> list[int]:
    """仅向具备五险权限的在职用户发送站内通知（严格权限隔离，严禁扩散给无关角色）。"""
    recipient_ids = payroll_permission_recipient_user_ids(PERM_MANAGE_SOCIAL_SECURITY)
    if not recipient_ids and getattr(actor, "pk", None):
        recipient_ids = [actor.pk]
    return recipient_ids


# ---------------------------------------------------------------------------
# 权限与受控文件回调 + 统一通知中心接口
# ---------------------------------------------------------------------------


def social_security_receipt_file_access(
    actor, task_id_ref: str, *, write: bool = False, purpose=None
):
    """供 integration 受控文件模块鉴权社保办理回执凭证（严禁未授权用户下载）。"""
    if purpose is not None and purpose != "SOCIAL_SECURITY_RECEIPT":
        raise PermissionDenied
    if write:
        require_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)
    else:
        require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    try:
        task_id = int(str(task_id_ref))
    except (TypeError, ValueError):
        raise HttpError(422, "社保办理任务编号无效") from None
    qs = PayrollSocialChangeTask.objects
    if connection.in_atomic_block and write:
        qs = qs.select_for_update()
    return get_object_or_404(qs, pk=task_id)


def payroll_social_security_notifications(actor, *, unread_only: bool = False):
    """供站内通知中心读取当前用户的五险停保提醒与对账异常通知。"""
    if not getattr(actor, "pk", None) or not getattr(actor, "is_active", False):
        return PayrollSocialSecurityNotice.objects.none()
    if not has_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY):
        return PayrollSocialSecurityNotice.objects.none()
    qs = PayrollSocialSecurityNotice.objects.filter(recipient=actor)
    if unread_only:
        qs = qs.filter(read_at__isnull=True)
    return qs


def read_payroll_social_security_notifications(actor, ids=None):
    """供站内通知中心将五险相关通知标记为已读。"""
    qs = payroll_social_security_notifications(actor, unread_only=True)
    if ids is not None:
        qs = qs.filter(pk__in=ids)
    qs.update(read_at=timezone.now())


# ---------------------------------------------------------------------------
# 序列化辅助
# ---------------------------------------------------------------------------


def _serialize_base_history(row: PayrollSocialBaseHistory, user_names: dict[int, str]) -> dict:
    return {
        "id": row.pk,
        "effective_month": _fmt_month(row.effective_month) or "",
        "previous_base": _money_str(row.previous_base) if row.previous_base is not None else None,
        "new_base": _money_str(row.new_base),
        "reason": row.reason or "",
        "changed_by_name": user_names.get(row.changed_by_id, "") if row.changed_by_id else "",
        "created_at": _iso_dt(row.created_at) or "",
    }


def _latest_resignation_dates(person_ids: set[int]) -> dict[int, date]:
    if not person_ids:
        return {}
    result: dict[int, date] = {}
    for row in (
        Resignation.objects.filter(person_id__in=person_ids, last_working_date__isnull=False)
        .exclude(status__in=["CANCELLED", "VOIDED"])
        .order_by("person_id", "-last_working_date")
        .only("person_id", "last_working_date")
    ):
        if row.person_id is not None and row.person_id not in result:
            result[row.person_id] = row.last_working_date
    return result


def _id_masked_map(person_ids: set[int]) -> dict[int, str]:
    if not person_ids:
        return {}
    return {
        row.person_id: row.id_number_masked or ""
        for row in PayrollPersonIdentity.objects.filter(person_id__in=person_ids).only(
            "person_id", "id_number_masked"
        )
    }


def _serialize_profile(
    profile: PayrollSocialSecurityProfile,
    *,
    id_masked_by_person: dict[int, str],
    resign_by_person: dict[int, date],
    histories_by_profile: dict[int, list[PayrollSocialBaseHistory]],
    user_names: dict[int, str],
) -> dict:
    p = profile.person
    hire_date = p.hire_date or p.probation_start_date
    return {
        "id": profile.pk,
        "person_id": profile.person_id,
        "employee_no": p.employee_no or "",
        "person_name": p.name or "",
        "employment_type": p.employment_type or "",
        "employment_status": p.employment_status or "",
        "hire_date": hire_date.isoformat() if hire_date else None,
        "last_working_date": (
            resign_by_person[profile.person_id].isoformat()
            if profile.person_id in resign_by_person
            else None
        ),
        "payroll_entity_id": profile.payroll_entity_id,
        "payroll_entity_name": profile.payroll_entity.name if profile.payroll_entity_id else "",
        "city": profile.city or "",
        "agency": profile.agency or "",
        "start_month": _fmt_month(profile.start_month),
        "stop_month": _fmt_month(profile.stop_month),
        "contribution_base": _money_str(profile.contribution_base),
        "status": profile.status,
        "status_label": PROFILE_STATUS_LABELS.get(profile.status, profile.status),
        "manual_enrolled": bool(profile.manual_enrolled),
        "defer_or_proxy_note": profile.defer_or_proxy_note or "",
        "id_number_masked": id_masked_by_person.get(profile.person_id, ""),
        "version": profile.version,
        "updated_by_name": user_names.get(profile.updated_by_id, "")
        if profile.updated_by_id
        else "",
        "updated_at": _iso_dt(profile.updated_at) or "",
        "base_histories": [
            _serialize_base_history(h, user_names) for h in histories_by_profile.get(profile.pk, [])
        ],
    }


def _collect_user_names(user_ids: set[int]) -> dict[int, str]:
    clean_ids = {uid for uid in user_ids if uid}
    if not clean_ids:
        return {}
    return user_display_names(clean_ids)


def _serialize_task(
    task: PayrollSocialChangeTask,
    *,
    id_masked_by_person: dict[int, str],
    user_names: dict[int, str],
) -> dict:
    p = task.person
    prof = task.profile
    receipt_id = task.receipt_file_id
    return {
        "id": task.pk,
        "person_id": task.person_id,
        "profile_id": task.profile_id,
        "employee_no": p.employee_no or "",
        "person_name": p.name or "",
        "employment_status": p.employment_status or "",
        "payroll_entity_id": task.payroll_entity_id,
        "payroll_entity_name": task.payroll_entity.name if task.payroll_entity_id else "",
        "city": prof.city if prof else "",
        "month": _fmt_month(task.month) or "",
        "task_type": task.task_type,
        "task_type_label": TASK_TYPE_LABELS.get(task.task_type, task.task_type),
        "batch_round": task.batch_round,
        "batch_round_label": BATCH_ROUND_LABELS.get(task.batch_round, task.batch_round),
        "status": task.status,
        "status_label": TASK_STATUS_LABELS.get(task.status, task.status),
        "trigger_source": task.trigger_source,
        "trigger_source_label": TRIGGER_SOURCE_LABELS.get(task.trigger_source, task.trigger_source),
        "trigger_date": task.trigger_date.isoformat() if task.trigger_date else None,
        "effective_month": _fmt_month(task.effective_month),
        "merged_into_month": _fmt_month(task.merged_into_month),
        "id_number_masked": id_masked_by_person.get(task.person_id, ""),
        "contribution_base": _money_str(prof.contribution_base if prof else Decimal("0.00")),
        "receipt_file_id": receipt_id,
        "receipt_file_name": task.receipt_file.original_name
        if receipt_id and task.receipt_file
        else "",
        "receipt_download_url": f"/api/v1/integrations/files/{receipt_id}/download"
        if receipt_id
        else "",
        "receipt_uploaded_at": _iso_dt(task.receipt_uploaded_at),
        "failure_reason": task.failure_reason or "",
        "note": task.note or "",
        "version": task.version,
        "handled_by_name": user_names.get(task.handled_by_id, "") if task.handled_by_id else "",
        "handled_at": _iso_dt(task.handled_at),
        "updated_at": _iso_dt(task.updated_at) or "",
    }


def _serialize_batch(batch: PayrollSocialImportBatch, user_names: dict[int, str]) -> dict:
    return {
        "id": batch.pk,
        "payroll_entity_id": batch.payroll_entity_id,
        "payroll_entity_name": batch.payroll_entity.name if batch.payroll_entity_id else "",
        "default_month": _fmt_month(batch.default_month) or "",
        "file_count": batch.file_count,
        "total_detail_rows": batch.total_detail_rows,
        "imported_detail_rows": batch.imported_detail_rows,
        "skipped_duplicate_rows": batch.skipped_duplicate_rows,
        "backpay_row_count": batch.backpay_row_count,
        "tax_receipt_count": batch.tax_receipt_count,
        "personal_total": _money_str(batch.personal_total),
        "company_total": _money_str(batch.company_total),
        "note": batch.note or "",
        "files_summary": batch.files_summary_json
        if isinstance(batch.files_summary_json, list)
        else [],
        "imported_by_name": user_names.get(batch.imported_by_id, "")
        if batch.imported_by_id
        else "",
        "created_at": _iso_dt(batch.created_at) or "",
    }


def _serialize_summary(row: PayrollSocialMonthlySummary) -> dict:
    return {
        "id": row.pk,
        "payroll_entity_id": row.payroll_entity_id,
        "payroll_entity_name": row.payroll_entity.name if row.payroll_entity_id else "",
        "fee_month": _fmt_month(row.fee_month) or "",
        "person_id": row.person_id,
        "employee_no": row.employee_no_snapshot or "",
        "person_name": row.person_name_snapshot or "",
        "id_number_masked": row.id_number_masked or "",
        "personal_pension": _money_str(row.personal_pension),
        "personal_medical": _money_str(row.personal_medical),
        "personal_unemployment": _money_str(row.personal_unemployment),
        "personal_total": _money_str(row.personal_total),
        "company_total": _money_str(row.company_total),
        "has_backpay": bool(row.has_backpay),
        "is_company_borne_overdue": bool(row.is_company_borne_overdue),
        "reconciliation_status": row.reconciliation_status,
        "reconciliation_status_label": RECON_STATUS_LABELS.get(
            row.reconciliation_status, row.reconciliation_status
        ),
        "detail_row_count": row.detail_row_count,
        "updated_at": _iso_dt(row.updated_at) or "",
    }


def _serialize_tax_receipt(row: PayrollSocialTaxReceipt) -> dict:
    return {
        "id": row.pk,
        "batch_id": row.batch_id,
        "payroll_entity_id": row.payroll_entity_id,
        "payroll_entity_name": row.payroll_entity.name if row.payroll_entity_id else "",
        "fee_month": _fmt_month(row.fee_month) or "",
        "tax_receipt_no": row.tax_receipt_no,
        "levy_project": row.levy_project or "",
        "levy_item": row.levy_item or "",
        "paid_amount": _money_str(row.paid_amount),
        "period_start": row.period_start.isoformat(),
        "period_end": row.period_end.isoformat(),
        "entry_date": row.entry_date.isoformat() if row.entry_date else None,
        "payment_date": row.payment_date.isoformat() if row.payment_date else None,
        "invoice_date": row.invoice_date.isoformat() if row.invoice_date else None,
        "agency": row.agency or "",
        "source_filename": row.source_filename or "",
    }


def _serialize_alert(row: PayrollSocialReconciliationAlert, user_names: dict[int, str]) -> dict:
    return {
        "id": row.pk,
        "payroll_entity_id": row.payroll_entity_id,
        "payroll_entity_name": row.payroll_entity.name if row.payroll_entity_id else "",
        "fee_month": _fmt_month(row.fee_month) or "",
        "alert_kind": row.alert_kind,
        "alert_kind_label": ALERT_KIND_LABELS.get(row.alert_kind, row.alert_kind),
        "person_id": row.person_id,
        "employee_no": row.employee_no_snapshot or "",
        "person_name": row.person_name_snapshot or "",
        "id_number_masked": row.id_number_masked or "",
        "summary": row.summary or "",
        "detail_json": row.detail_json if isinstance(row.detail_json, dict) else {},
        "is_resolved": bool(row.is_resolved),
        "resolve_note": row.resolve_note or "",
        "resolved_by_name": user_names.get(row.resolved_by_id, "") if row.resolved_by_id else "",
        "resolved_at": _iso_dt(row.resolved_at),
        "updated_at": _iso_dt(row.updated_at) or "",
    }


def _serialize_overdue_expense(row: PayrollSocialOverdueCompanyExpense) -> dict:
    return {
        "id": row.pk,
        "payroll_entity_id": row.payroll_entity_id,
        "payroll_entity_name": row.payroll_entity.name if row.payroll_entity_id else "",
        "fee_month": _fmt_month(row.fee_month) or "",
        "person_id": row.person_id,
        "employee_no": row.employee_no_snapshot or "",
        "person_name": row.person_name_snapshot or "",
        "source_type": row.source_type,
        "source_type_label": OVERDUE_SOURCE_LABELS.get(row.source_type, row.source_type),
        "resignation_last_working_date": (
            row.resignation_last_working_date.isoformat()
            if row.resignation_last_working_date
            else None
        ),
        "personal_amount": _money_str(row.personal_amount),
        "company_amount": _money_str(row.company_amount),
        "total_amount": _money_str(row.total_amount),
        "reason_note": row.reason_note or "",
        "updated_at": _iso_dt(row.updated_at) or "",
    }


# ---------------------------------------------------------------------------
# 1. 五险参保档案、调基历史与人员详情页联动
# ---------------------------------------------------------------------------


def _default_city_for_entity(entity: PayrollEntity) -> str:
    note = (entity.region_note or "") + (entity.name or "")
    if "成都" in note:
        return "成都"
    return "重庆"


def list_social_security_profiles(
    actor,
    *,
    entity_id: int | None = None,
    city: str | None = None,
    status: str | None = None,
    search: str | None = None,
) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    qs = PayrollSocialSecurityProfile.objects.select_related("person", "payroll_entity").order_by(
        "person__employee_no", "id"
    )
    if entity_id:
        qs = qs.filter(payroll_entity_id=entity_id)
    if city and city.strip():
        qs = qs.filter(city__icontains=city.strip())
    if status and status.strip():
        qs = qs.filter(status=status.strip())
    if search and search.strip():
        kw = search.strip()
        qs = qs.filter(
            Q(person__name__icontains=kw)
            | Q(person__employee_no__icontains=kw)
            | Q(agency__icontains=kw)
            | Q(city__icontains=kw)
        )
    profiles = list(qs)
    person_ids = {row.person_id for row in profiles}
    profile_ids = [row.pk for row in profiles]
    histories_by_profile: dict[int, list[PayrollSocialBaseHistory]] = defaultdict(list)
    user_ids: set[int] = {row.updated_by_id for row in profiles if row.updated_by_id}
    if profile_ids:
        for hist in PayrollSocialBaseHistory.objects.filter(profile_id__in=profile_ids).order_by(
            "-effective_month", "-id"
        ):
            histories_by_profile[hist.profile_id].append(hist)
            if hist.changed_by_id:
                user_ids.add(hist.changed_by_id)
    user_names = _collect_user_names(user_ids)
    id_masked = _id_masked_map(person_ids)
    resign_map = _latest_resignation_dates(person_ids)
    items = [
        _serialize_profile(
            row,
            id_masked_by_person=id_masked,
            resign_by_person=resign_map,
            histories_by_profile=histories_by_profile,
            user_names=user_names,
        )
        for row in profiles
    ]
    return {"total": len(items), "items": items}


def get_social_security_profile(actor, profile_id: int) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    profile = get_object_or_404(
        PayrollSocialSecurityProfile.objects.select_related("person", "payroll_entity"),
        pk=profile_id,
    )
    histories = list(
        PayrollSocialBaseHistory.objects.filter(profile_id=profile.pk).order_by(
            "-effective_month", "-id"
        )
    )
    user_ids = {profile.updated_by_id} | {h.changed_by_id for h in histories}
    user_names = _collect_user_names({uid for uid in user_ids if uid})
    return _serialize_profile(
        profile,
        id_masked_by_person=_id_masked_map({profile.person_id}),
        resign_by_person=_latest_resignation_dates({profile.person_id}),
        histories_by_profile={profile.pk: histories},
        user_names=user_names,
    )


def list_social_security_person_options(
    actor, *, search: str | None = None, limit: int = 50
) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    limit = max(1, min(int(limit or 50), 200))
    qs = Person.objects.all().order_by("employee_no", "person_id")
    if search and search.strip():
        kw = search.strip()
        qs = qs.filter(Q(name__icontains=kw) | Q(employee_no__icontains=kw))
    people = list(qs[:limit])
    person_ids = [p.pk for p in people]
    existing_ss = set(
        PayrollSocialSecurityProfile.objects.filter(person_id__in=person_ids).values_list(
            "person_id", flat=True
        )
    )
    salary_profiles = {
        row.person_id: (
            row.payroll_entity_id,
            row.payroll_entity.name if row.payroll_entity_id else "",
        )
        for row in PayrollPersonProfile.objects.filter(person_id__in=person_ids)
        .select_related("payroll_entity")
        .only("person_id", "payroll_entity_id", "payroll_entity__name")
    }
    items = []
    for p in people:
        hire = p.hire_date or p.probation_start_date
        ent_id, ent_name = salary_profiles.get(p.pk, (None, ""))
        items.append(
            {
                "person_id": p.pk,
                "employee_no": p.employee_no or "",
                "person_name": p.name or "",
                "employment_type": p.employment_type or "",
                "employment_status": p.employment_status or "",
                "hire_date": hire.isoformat() if hire else None,
                "has_social_profile": p.pk in existing_ss,
                "default_entity_id": ent_id,
                "default_entity_name": ent_name,
            }
        )
    return {"items": items}


def upsert_social_security_profile(
    actor,
    *,
    person_id: int,
    payroll_entity_id: int,
    city: str,
    agency: str = "",
    start_month: str | None = None,
    stop_month: str | None = None,
    contribution_base: Decimal = Decimal("0.00"),
    base_effective_month: str | None = None,
    base_change_reason: str = "",
    status: str | None = None,
    manual_enrolled: bool = False,
    defer_or_proxy_note: str = "",
    version: int | None = None,
) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)
    person = get_object_or_404(Person, pk=person_id)
    entity = get_object_or_404(PayrollEntity, pk=payroll_entity_id)
    if not entity.is_enabled:
        raise HttpError(422, f"发薪/参保主体「{entity.name}」已停用，无法设为当前参保主体")
    city_clean = (city or "").strip()
    if not city_clean:
        raise HttpError(422, "参保城市不能为空")
    if contribution_base < Decimal("0") or contribution_base > MAX_MONEY_AMOUNT:
        raise HttpError(422, "五险缴费基数必须为有效非负金额")
    base_q = _quantize_money(contribution_base)

    start_m = _parse_optional_month(start_month)
    stop_m = _parse_optional_month(stop_month)
    if start_m and stop_m and stop_m < start_m:
        raise HttpError(422, "停保月份不能早于参保起始月份")
    eff_m = _parse_optional_month(base_effective_month)

    valid_statuses = set(PROFILE_STATUS_LABELS.keys())
    if status is not None and status not in valid_statuses:
        raise HttpError(422, f"不支持的参保状态：{status}")

    with transaction.atomic():
        # 先锁住员工记录，防止并发首次建档触发 OneToOne IntegrityError (500)
        person = get_object_or_404(Person.objects.select_for_update(), pk=person_id)
        existing = (
            PayrollSocialSecurityProfile.objects.select_for_update(of=("self",))
            .select_related("person", "payroll_entity")
            .filter(person_id=person.pk)
            .first()
        )
        # 若该员工存在未办结（或最近一次办理失败尚未通过回执办结）的增减员任务，
        # 严禁通过改档案跳过回执直接改为在保或已停保
        if status in {
            PayrollSocialSecurityProfile.Status.INSURED,
            PayrollSocialSecurityProfile.Status.STOPPED,
        } and (existing is None or existing.status != status):
            target_types = (
                [
                    PayrollSocialChangeTask.TaskType.ADD,
                    PayrollSocialChangeTask.TaskType.ENTITY_TRANSFER,
                ]
                if status == PayrollSocialSecurityProfile.Status.INSURED
                else [PayrollSocialChangeTask.TaskType.REMOVE]
            )
            has_open_task = PayrollSocialChangeTask.objects.filter(
                person_id=person.pk,
                task_type__in=target_types,
                status__in=[
                    PayrollSocialChangeTask.Status.PENDING,
                    PayrollSocialChangeTask.Status.SUBMITTED,
                    PayrollSocialChangeTask.Status.FAILED,
                ],
            ).exists()
            if has_open_task:
                raise HttpError(
                    409,
                    "该员工存在未办结或办理失败的增减员任务，请通过任务上传受控回执凭证确认办结，"
                    "禁止跳过回执直接修改参保状态",
                )

        before_snapshot: dict = {}
        if existing is None:
            new_status = status or PayrollSocialSecurityProfile.Status.UNINSURED
            profile = PayrollSocialSecurityProfile.objects.create(
                person=person,
                payroll_entity=entity,
                city=city_clean,
                agency=(agency or "").strip(),
                start_month=start_m,
                stop_month=stop_m,
                contribution_base=base_q,
                status=new_status,
                manual_enrolled=bool(manual_enrolled),
                defer_or_proxy_note=(defer_or_proxy_note or "").strip(),
                version=1,
                updated_by=user,
            )
            if base_q > Decimal("0.00"):
                PayrollSocialBaseHistory.objects.create(
                    profile=profile,
                    effective_month=eff_m or start_m or _month_bounds(None)[0],
                    previous_base=None,
                    new_base=base_q,
                    reason=(base_change_reason or "").strip() or "建档初始五险基数",
                    changed_by=user,
                )
        else:
            if version is None or existing.version != version:
                raise HttpError(409, "五险参保档案版本不匹配或已更新，请刷新后重试")
            before_snapshot = {
                "entity_id": existing.payroll_entity_id,
                "city": existing.city,
                "status": existing.status,
                "contribution_base": _money_str(existing.contribution_base),
                "version": existing.version,
            }
            old_base = existing.contribution_base
            existing.payroll_entity = entity
            existing.city = city_clean
            existing.agency = (agency or "").strip()
            existing.start_month = start_m
            existing.stop_month = stop_m
            existing.contribution_base = base_q
            if status is not None:
                existing.status = status
            existing.manual_enrolled = bool(manual_enrolled)
            existing.defer_or_proxy_note = (defer_or_proxy_note or "").strip()
            existing.version += 1
            existing.updated_by = user
            existing.save()
            profile = existing
            if base_q != old_base:
                PayrollSocialBaseHistory.objects.create(
                    profile=profile,
                    effective_month=eff_m or _month_bounds(None)[0],
                    previous_base=old_base,
                    new_base=base_q,
                    reason=(base_change_reason or "").strip() or "调整五险缴费基数",
                    changed_by=user,
                )

        record_payroll_sensitive_audit(
            actor=user,
            action="payroll_social.profile_saved",
            object_type="payroll_social_security_profile",
            object_id=profile.pk,
            person_id=person.pk,
            reason=(base_change_reason or defer_or_proxy_note or "维护五险参保档案")[:500],
            detail={
                "before": before_snapshot,
                "after": {
                    "entity_id": profile.payroll_entity_id,
                    "city": profile.city,
                    "status": profile.status,
                    "contribution_base": _money_str(profile.contribution_base),
                    "version": profile.version,
                },
            },
            public_action="payroll_social.profile_saved",
            public_object_type="payroll_social_security",
            public_after={
                "profile_id": profile.pk,
                "person_id": person.pk,
                "entity_id": profile.payroll_entity_id,
                "status": profile.status,
                "version": profile.version,
            },
        )
    return get_social_security_profile(user, profile.pk)


def person_social_security_summary(actor, person_id: int) -> dict:
    """人员详情页「薪资与保障」只读五险卡片，仅持有 payroll.view_social_security 可调用。"""
    require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    get_object_or_404(Person, pk=person_id)
    profile = (
        PayrollSocialSecurityProfile.objects.select_related("person", "payroll_entity")
        .filter(person_id=person_id)
        .first()
    )
    profile_out = get_social_security_profile(actor, profile.pk) if profile else None
    recent_rows = list(
        PayrollSocialMonthlySummary.objects.filter(person_id=person_id)
        .select_related("payroll_entity")
        .order_by("-fee_month", "-id")[:12]
    )
    return {
        "person_id": person_id,
        "has_profile": profile is not None,
        "profile": profile_out,
        "recent_summaries": [
            {
                "fee_month": _fmt_month(r.fee_month) or "",
                "payroll_entity_name": r.payroll_entity.name if r.payroll_entity_id else "",
                "personal_pension": _money_str(r.personal_pension),
                "personal_medical": _money_str(r.personal_medical),
                "personal_unemployment": _money_str(r.personal_unemployment),
                "personal_total": _money_str(r.personal_total),
                "company_total": _money_str(r.company_total),
                "has_backpay": bool(r.has_backpay),
                "is_company_borne_overdue": bool(r.is_company_borne_overdue),
                "reconciliation_status": r.reconciliation_status,
                "reconciliation_status_label": RECON_STATUS_LABELS.get(
                    r.reconciliation_status, r.reconciliation_status
                ),
            }
            for r in recent_rows
        ],
    }


# ---------------------------------------------------------------------------
# 2. 每月两轮增减员任务 + 回执驱动状态机 + 倒数第 3 个工作日停保提醒
# ---------------------------------------------------------------------------


def _salary_profiles_at(day, person_ids=None):
    # 未建立任何版本的历史主档仍可用。已有版本但当期无效时不回退到未来主体。
    result = latest_effective_profile_versions(person_ids, as_of=day)
    legacy = PayrollPersonProfile.objects.filter(versions__isnull=True).select_related(
        "payroll_entity"
    )
    if person_ids is not None:
        legacy = legacy.filter(person_id__in=person_ids)
    result.update((profile.person_id, profile) for profile in legacy)
    return result


def sync_social_change_tasks(actor, *, month: str, entity_id: int | None = None) -> dict:
    """幂等扫描当月入职/转全职/离职/转主体事件，生成两轮增减员待办。

    重要红线：绝不根据入离职自动把档案置为 INSURED 或 STOPPED，必须由回执确认驱动！
    """
    user = require_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)
    month_start, month_end, month_label = _month_bounds(month)
    next_m = _next_month(month_start)

    default_entity = (
        PayrollEntity.objects.filter(pk=entity_id, is_enabled=True).first()
        if entity_id
        else PayrollEntity.objects.filter(is_enabled=True).order_by("id").first()
    )
    if entity_id and default_entity is None:
        raise HttpError(404, "指定的发薪主体不存在或已停用")

    created_count = 0
    existing_count = 0
    first_half_created = 0
    second_half_created = 0
    remove_created = 0
    entity_transfer_created = 0

    with transaction.atomic():
        # 下半月增员和次月上半月共用同一生效月，跨月同步与合并需串行判重。
        _acquire_advisory_xact_lock("sync-tasks")

        # 主档投影可能已经指向下月版本。办理月份按当月最后一天的有效版本判定。
        salary_profiles = _salary_profiles_at(month_end)
        social_profiles = {
            row.person_id: row
            for row in PayrollSocialSecurityProfile.objects.select_for_update(of=("self",))
            .select_related("person", "payroll_entity")
            .all()
        }

        # (A) 全职新入职 / 实习生转全职 / 未参保 / 手动纳管人员 -> 增员待办（按 15 日切分两轮）
        conversion_dates: dict[int, date] = {}
        for pid, eff_d in (
            PayrollProfileVersion.objects.filter(
                change_type__in=[
                    PayrollProfileVersion.ChangeType.CONVERSION,
                    PayrollProfileVersion.ChangeType.INTERN_RETENTION,
                ],
                status=PayrollProfileVersion.Status.EFFECTIVE,
                effective_from__gte=month_start,
                effective_from__lte=month_end,
            )
            .order_by("effective_from", "version_no")
            .values_list("profile__person_id", "effective_from")
        ):
            if pid is not None and eff_d is not None:
                conversion_dates[pid] = eff_d
        for pid, conv_d in (
            ProbationConversion.objects.filter(
                person_id__isnull=False,
                conversion_date__gte=month_start,
                conversion_date__lte=month_end,
            )
            .exclude(status__in=["CANCELLED", "VOIDED"])
            .order_by("conversion_date", "id")
            .values_list("person_id", "conversion_date")
        ):
            if pid is not None and conv_d is not None:
                conversion_dates.setdefault(pid, conv_d)

        candidate_people = list(
            Person.objects.filter(
                Q(employment_type="FULL_TIME", employment_status="EMPLOYED")
                | Q(
                    person_id__in=[
                        pid for pid, prof in social_profiles.items() if prof.manual_enrolled
                    ]
                )
                | Q(person_id__in=list(conversion_dates.keys()))
            ).order_by("person_id")
        )
        existing_adds = set(
            PayrollSocialChangeTask.objects.filter(
                task_type=PayrollSocialChangeTask.TaskType.ADD,
                effective_month__in=[month_start, next_m],
            )
            .exclude(batch_round=PayrollSocialChangeTask.BatchRound.MERGED_NEXT_FIRST_HALF)
            .values_list("person_id", "payroll_entity_id", "effective_month")
        )
        for p in candidate_people:
            if p.employment_status in {"LEAVING", "LEFT"}:
                continue
            prof = social_profiles.get(p.pk)
            if prof is not None and prof.status in {
                PayrollSocialSecurityProfile.Status.INSURED,
                PayrollSocialSecurityProfile.Status.STOPPED,
                PayrollSocialSecurityProfile.Status.DEFERRED,
                PayrollSocialSecurityProfile.Status.PENDING_REMOVE,
                PayrollSocialSecurityProfile.Status.EXCEPTION,
            }:
                continue
            conv_date = conversion_dates.get(p.pk)
            hire = p.hire_date or p.probation_start_date
            if conv_date is not None and (not hire or conv_date >= hire):
                event_date: date | None = conv_date
                trigger_source = PayrollSocialChangeTask.TriggerSource.CONVERSION
            else:
                # 仅对当月入职，或已有待增员/未参保档案的全职员工生成增员待办
                if hire is not None and hire > month_end:
                    continue
                if prof is None and (hire is None or hire < month_start):
                    continue
                event_date = hire
                trigger_source = (
                    PayrollSocialChangeTask.TriggerSource.ONBOARDING
                    if hire and month_start <= hire <= month_end
                    else PayrollSocialChangeTask.TriggerSource.MANUAL
                )

            sal_prof = salary_profiles.get(p.pk)
            sal_entity = sal_prof.payroll_entity if sal_prof is not None else None
            target_entity = (
                prof.payroll_entity if prof is not None else (sal_entity or default_entity)
            )
            if target_entity is None:
                continue
            if entity_id and target_entity.pk != entity_id:
                continue

            if prof is None:
                prof = PayrollSocialSecurityProfile.objects.create(
                    person=p,
                    payroll_entity=target_entity,
                    city=_default_city_for_entity(target_entity),
                    status=PayrollSocialSecurityProfile.Status.PENDING_ADD,
                    updated_by=user,
                )
                social_profiles[p.pk] = prof
            elif prof.status == PayrollSocialSecurityProfile.Status.UNINSURED:
                prof.status = PayrollSocialSecurityProfile.Status.PENDING_ADD
                prof.version += 1
                prof.updated_by = user
                prof.save(update_fields=["status", "version", "updated_by", "updated_at"])

            if (
                event_date is not None
                and month_start <= event_date <= month_end
                and event_date.day > 15
            ):
                batch_round = PayrollSocialChangeTask.BatchRound.SECOND_HALF_NEXT_MONTH
                eff_m = next_m
            else:
                batch_round = PayrollSocialChangeTask.BatchRound.FIRST_HALF
                eff_m = month_start

            if (p.pk, target_entity.pk, eff_m) in existing_adds:
                existing_count += 1
                continue
            task, created = PayrollSocialChangeTask.objects.get_or_create(
                person=p,
                month=month_start,
                task_type=PayrollSocialChangeTask.TaskType.ADD,
                defaults={
                    "profile": prof,
                    "payroll_entity": target_entity,
                    "batch_round": batch_round,
                    "status": PayrollSocialChangeTask.Status.PENDING,
                    "trigger_source": trigger_source,
                    "trigger_date": event_date,
                    "effective_month": eff_m,
                },
            )
            if created:
                created_count += 1
                if batch_round == PayrollSocialChangeTask.BatchRound.SECOND_HALF_NEXT_MONTH:
                    second_half_created += 1
                else:
                    first_half_created += 1
            else:
                existing_count += 1

        # (B) 当月离职人员（且处于在保/暂缓/待减员/异常）-> 减员待办
        resignations = list(
            Resignation.objects.filter(
                last_working_date__gte=month_start,
                last_working_date__lte=month_end,
            )
            .exclude(status__in=["CANCELLED", "VOIDED"])
            .select_related("person")
            .order_by("person_id", "-last_working_date")
        )
        seen_resign_pids: set[int] = set()
        for res in resignations:
            if res.person_id is None or res.person_id in seen_resign_pids:
                continue
            seen_resign_pids.add(res.person_id)
            prof = social_profiles.get(res.person_id)
            if prof is None:
                continue
            hire = res.person.hire_date or res.person.probation_start_date
            if (hire and res.last_working_date < hire) or (
                prof.start_month and prof.start_month > month_start
            ):
                continue
            if entity_id and prof.payroll_entity_id != entity_id:
                continue
            if prof.status not in {
                PayrollSocialSecurityProfile.Status.INSURED,
                PayrollSocialSecurityProfile.Status.PENDING_REMOVE,
                PayrollSocialSecurityProfile.Status.DEFERRED,
                PayrollSocialSecurityProfile.Status.EXCEPTION,
            }:
                continue
            if prof.status == PayrollSocialSecurityProfile.Status.INSURED:
                prof.status = PayrollSocialSecurityProfile.Status.PENDING_REMOVE
                prof.version += 1
                prof.updated_by = user
                prof.save(update_fields=["status", "version", "updated_by", "updated_at"])
            _, created = PayrollSocialChangeTask.objects.get_or_create(
                person=res.person,
                month=month_start,
                task_type=PayrollSocialChangeTask.TaskType.REMOVE,
                defaults={
                    "profile": prof,
                    "payroll_entity": prof.payroll_entity,
                    "batch_round": PayrollSocialChangeTask.BatchRound.MONTHLY_REMOVE,
                    "status": PayrollSocialChangeTask.Status.PENDING,
                    "trigger_source": PayrollSocialChangeTask.TriggerSource.RESIGNATION,
                    "trigger_date": res.last_working_date,
                    "effective_month": month_start,
                },
            )
            if created:
                created_count += 1
                remove_created += 1
            else:
                existing_count += 1

        # (C) 薪资档案发薪主体与在保主体不一致 -> 转主体待办
        retargeted = []
        for pid, prof in social_profiles.items():
            if prof.status != PayrollSocialSecurityProfile.Status.INSURED:
                continue
            hire = prof.person.hire_date or prof.person.probation_start_date
            if (hire and hire > month_end) or (prof.start_month and prof.start_month > month_start):
                continue
            sal_prof = salary_profiles.get(pid)
            if (
                sal_prof is None
                or not sal_prof.payroll_entity_id
                or sal_prof.payroll_entity_id == prof.payroll_entity_id
            ):
                continue
            if entity_id and sal_prof.payroll_entity_id != entity_id:
                continue
            note = f"原主体「{prof.payroll_entity.name}」转入「{sal_prof.payroll_entity.name}」"
            task, created = PayrollSocialChangeTask.objects.get_or_create(
                person=prof.person,
                month=month_start,
                task_type=PayrollSocialChangeTask.TaskType.ENTITY_TRANSFER,
                defaults={
                    "profile": prof,
                    "payroll_entity": sal_prof.payroll_entity,
                    "batch_round": PayrollSocialChangeTask.BatchRound.FIRST_HALF,
                    "status": PayrollSocialChangeTask.Status.PENDING,
                    "trigger_source": PayrollSocialChangeTask.TriggerSource.ENTITY_CHANGE,
                    "trigger_date": month_start,
                    "effective_month": month_start,
                    "note": note,
                },
            )
            if created:
                created_count += 1
                entity_transfer_created += 1
            else:
                existing_count += 1
                # 人事更正当月主体后仅更新未提交的任务。版本条件防止覆盖并发提交。
                if (
                    task.payroll_entity_id != sal_prof.payroll_entity_id
                    and task.status == "PENDING"
                ):
                    changed = PayrollSocialChangeTask.objects.filter(
                        pk=task.pk, version=task.version, status="PENDING"
                    ).update(
                        payroll_entity=sal_prof.payroll_entity,
                        note=note,
                        version=task.version + 1,
                        updated_at=timezone.now(),
                    )
                    if changed:
                        retargeted.append(
                            {
                                "task_id": task.pk,
                                "from_entity": task.payroll_entity_id,
                                "to_entity": sal_prof.payroll_entity_id,
                            }
                        )

        record_payroll_sensitive_audit(
            actor=user,
            action="payroll_social.tasks_synced",
            object_type="payroll_social_change_task",
            object_id=month_label,
            reason=f"同步生成 {month_label} 五险两轮增减员待办",
            detail={
                "month": month_label,
                "entity_id": entity_id,
                "created_count": created_count,
                "existing_count": existing_count,
                "retargeted": retargeted,
            },
            public_action="payroll_social.tasks_synced",
            public_object_type="payroll_social_security",
            public_after={
                "month": month_label,
                "entity_id": entity_id,
                "row_count": created_count,
            },
        )

    return {
        "month": month_label,
        "created_count": created_count,
        "existing_count": existing_count,
        "first_half_created": first_half_created,
        "second_half_created": second_half_created,
        "remove_created": remove_created,
        "entity_transfer_created": entity_transfer_created,
    }


def list_social_change_tasks(
    actor,
    *,
    month: str,
    entity_id: int | None = None,
    batch_round: str | None = None,
    task_type: str | None = None,
    status: str | None = None,
) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    month_start, _, month_label = _month_bounds(month)
    qs = PayrollSocialChangeTask.objects.filter(month=month_start).select_related(
        "person", "profile", "payroll_entity", "receipt_file"
    )
    if entity_id:
        qs = qs.filter(payroll_entity_id=entity_id)
    if batch_round and batch_round.strip():
        qs = qs.filter(batch_round=batch_round.strip())
    if task_type and task_type.strip():
        qs = qs.filter(task_type=task_type.strip())
    if status and status.strip():
        qs = qs.filter(status=status.strip())
    tasks = list(qs.order_by("batch_round", "task_type", "person__employee_no", "id"))
    person_ids = {t.person_id for t in tasks}
    user_names = _collect_user_names({t.handled_by_id for t in tasks if t.handled_by_id})
    id_masked = _id_masked_map(person_ids)
    items = [
        _serialize_task(t, id_masked_by_person=id_masked, user_names=user_names) for t in tasks
    ]
    return {
        "month": month_label,
        "total": len(items),
        "first_half_count": sum(
            1 for t in tasks if t.batch_round == PayrollSocialChangeTask.BatchRound.FIRST_HALF
        ),
        "second_half_count": sum(
            1
            for t in tasks
            if t.batch_round
            in {
                PayrollSocialChangeTask.BatchRound.SECOND_HALF_NEXT_MONTH,
                PayrollSocialChangeTask.BatchRound.MERGED_NEXT_FIRST_HALF,
            }
        ),
        "remove_count": sum(
            1 for t in tasks if t.task_type == PayrollSocialChangeTask.TaskType.REMOVE
        ),
        "items": items,
    }


def get_social_change_task(actor, task_id: int) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    task = get_object_or_404(
        PayrollSocialChangeTask.objects.select_related(
            "person", "profile", "payroll_entity", "receipt_file"
        ),
        pk=task_id,
    )
    user_names = _collect_user_names({task.handled_by_id} if task.handled_by_id else set())
    return _serialize_task(
        task, id_masked_by_person=_id_masked_map({task.person_id}), user_names=user_names
    )


def merge_second_half_tasks_to_next_month(
    actor, *, month: str, task_ids: list[int] | None = None
) -> dict:
    """将当月下半月（15 日后）待办一键合并进入次月上半月增员批次。"""
    user = require_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)
    month_start, _, month_label = _month_bounds(month)
    target_month = _next_month(month_start)
    target_label = _fmt_month(target_month) or ""

    merged_ids: list[int] = []
    skipped = 0
    with transaction.atomic():
        _acquire_advisory_xact_lock("sync-tasks")
        qs = PayrollSocialChangeTask.objects.select_for_update(of=("self",)).filter(
            month=month_start,
            task_type=PayrollSocialChangeTask.TaskType.ADD,
            batch_round=PayrollSocialChangeTask.BatchRound.SECOND_HALF_NEXT_MONTH,
            status=PayrollSocialChangeTask.Status.PENDING,
        )
        if task_ids:
            qs = qs.filter(pk__in=task_ids)
        rows = list(qs.select_related("person", "profile", "payroll_entity"))
        for row in rows:
            next_task, created = PayrollSocialChangeTask.objects.select_for_update().get_or_create(
                person=row.person,
                month=target_month,
                task_type=PayrollSocialChangeTask.TaskType.ADD,
                defaults={
                    "profile": row.profile,
                    "payroll_entity": row.payroll_entity,
                    "batch_round": PayrollSocialChangeTask.BatchRound.FIRST_HALF,
                    "status": PayrollSocialChangeTask.Status.PENDING,
                    "trigger_source": row.trigger_source,
                    "trigger_date": row.trigger_date,
                    "effective_month": target_month,
                    "note": f"由 {month_label} 下半月批次任务#{row.pk} 合并转入",
                },
            )
            if created or (
                next_task.payroll_entity_id == row.payroll_entity_id
                and next_task.effective_month == target_month
                and next_task.batch_round == PayrollSocialChangeTask.BatchRound.FIRST_HALF
            ):
                row.batch_round = PayrollSocialChangeTask.BatchRound.MERGED_NEXT_FIRST_HALF
                row.merged_into_month = target_month
                prefix = f"{row.note}；" if row.note else ""
                row.note = (f"{prefix}已合并至 {target_label} 上半月（任务#{next_task.pk}）")[:500]
                row.version += 1
                row.handled_by = user
                row.handled_at = timezone.now()
                row.save(
                    update_fields=[
                        "batch_round",
                        "merged_into_month",
                        "note",
                        "version",
                        "handled_by",
                        "handled_at",
                        "updated_at",
                    ]
                )
                merged_ids.append(row.pk)
            else:
                skipped += 1

        record_payroll_sensitive_audit(
            actor=user,
            action="payroll_social.tasks_merged",
            object_type="payroll_social_change_task",
            object_id=month_label,
            reason=f"合并 {month_label} 下半月增员待办至 {target_label} 上半月",
            detail={
                "source_month": month_label,
                "target_month": target_label,
                "merged_task_ids": merged_ids,
            },
            public_action="payroll_social.tasks_merged",
            public_object_type="payroll_social_security",
            public_after={
                "month": month_label,
                "row_count": len(merged_ids),
            },
        )

    return {
        "source_month": month_label,
        "target_month": target_label,
        "merged_count": len(merged_ids),
        "skipped_count": skipped,
        "merged_task_ids": merged_ids,
    }


def submit_social_change_task(actor, *, task_id: int, version: int, note: str = "") -> dict:
    """将待办理/办理失败任务标记为「已提交社保系统」（不改变在保/停保状态）。"""
    user = require_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)
    with transaction.atomic():
        task = get_object_or_404(
            PayrollSocialChangeTask.objects.select_for_update(of=("self", "person")).select_related(
                "person", "profile", "payroll_entity", "receipt_file"
            ),
            pk=task_id,
        )
        if task.batch_round == PayrollSocialChangeTask.BatchRound.MERGED_NEXT_FIRST_HALF:
            raise HttpError(409, "该任务已合并转入次月上半月批次，请前往次月对应任务办理")
        if task.status == PayrollSocialChangeTask.Status.SUCCEEDED:
            raise HttpError(409, "该增减员任务已回执办结并锁定，不可再次提交")
        if task.version != version:
            raise HttpError(409, "该增减员任务已被他人更新，请刷新后重试")
        if task.task_type == PayrollSocialChangeTask.TaskType.ADD:
            # 旧数据可能已有跨批次重复增员。锁定同一人员后确认没有另一条在办或已办记录。
            duplicate = PayrollSocialChangeTask.objects.filter(
                person_id=task.person_id,
                payroll_entity_id=task.payroll_entity_id,
                task_type=task.task_type,
                effective_month=task.effective_month or task.month,
                status__in=[
                    PayrollSocialChangeTask.Status.SUBMITTED,
                    PayrollSocialChangeTask.Status.SUCCEEDED,
                ],
            ).exclude(pk=task.pk)
            if duplicate.exists():
                raise HttpError(409, "同主体同生效月的增员已提交或办结，请核对并合并任务")
        _check_social_task_period(task, task.effective_month or task.month, task.profile)
        task.status = PayrollSocialChangeTask.Status.SUBMITTED
        task.failure_reason = ""
        if note and note.strip():
            task.note = note.strip()[:500]
        task.handled_by = user
        task.handled_at = timezone.now()
        task.version += 1
        task.save(
            update_fields=[
                "status",
                "failure_reason",
                "note",
                "handled_by",
                "handled_at",
                "version",
                "updated_at",
            ]
        )
        record_payroll_sensitive_audit(
            actor=user,
            action="payroll_social.task_submitted",
            object_type="payroll_social_change_task",
            object_id=task.pk,
            person_id=task.person_id,
            reason=(note or "").strip() or "已提交社保申报系统",
            detail={"task_id": task.pk, "task_type": task.task_type, "version": task.version},
            public_action="payroll_social.task_submitted",
            public_object_type="payroll_social_security",
            public_after={
                "task_id": task.pk,
                "person_id": task.person_id,
                "status": task.status,
                "task_type": task.task_type,
                "version": task.version,
            },
        )
    return get_social_change_task(user, task_id)


def _check_social_receipt(task, version):
    if task.batch_round == PayrollSocialChangeTask.BatchRound.MERGED_NEXT_FIRST_HALF:
        raise HttpError(409, "该任务已合并转入次月上半月批次，请前往次月对应任务上传回执")
    if task.status != PayrollSocialChangeTask.Status.SUBMITTED:
        raise HttpError(409, "仅已提交的任务可上传回执办结，办理失败后请重新提交")
    if task.version != version:
        raise HttpError(409, "该任务已被他人更新，请刷新后重试")


def _check_social_task_period(task, effective_month, profile):
    cutoff = min(task.effective_month or task.month, effective_month)
    hire = task.person.hire_date or task.person.probation_start_date
    trigger = task.trigger_date
    # 转主体按月同步，月初只标识该批次。入离职等真实事件仍按日核对。
    if task.task_type == PayrollSocialChangeTask.TaskType.ENTITY_TRANSFER and trigger == task.month:
        trigger = _month_end(task.month)
    if hire and (hire > _month_end(cutoff) or (trigger and trigger < hire)):
        raise HttpError(409, "该任务早于员工当前入职时间，请核对任职段")
    if task.task_type == PayrollSocialChangeTask.TaskType.ENTITY_TRANSFER:
        version = _salary_profiles_at(_month_end(effective_month), [task.person_id]).get(
            task.person_id
        )
        if not version or version.payroll_entity_id != task.payroll_entity_id:
            raise HttpError(409, "转主体与该月生效的薪资档案不一致，请核对")
    if task.task_type != PayrollSocialChangeTask.TaskType.REMOVE:
        # 之前排队的次月增员不得在本段已离职、停保后恢复在保。
        last_days = Resignation.objects.filter(person_id=task.person_id, status="APPLIED")
        if hire:
            last_days = last_days.filter(last_working_date__gte=hire)
        if last_days.filter(last_working_date__lt=effective_month).exists() or (
            task.person.employment_status == Person.EmploymentStatus.LEFT
            and profile
            and profile.stop_month
        ):
            raise HttpError(409, "该任务与本次任职的离职或停保记录冲突，请核对")
    if profile and (
        (profile.start_month and profile.start_month > cutoff)
        or (profile.stop_month and profile.stop_month >= cutoff)
    ):
        raise HttpError(409, "该任务与档案中的参保起止月份冲突，请先核对")
    if task.task_type in {
        PayrollSocialChangeTask.TaskType.ADD,
        PayrollSocialChangeTask.TaskType.ENTITY_TRANSFER,
    }:
        person = task.person
        latest_resign = (
            Resignation.objects.filter(person_id=task.person_id)
            .exclude(status__in=["CANCELLED", "VOIDED"])
            .order_by("-last_working_date", "-id")
            .first()
        )
        resign_date = latest_resign.last_working_date if latest_resign else None
        rehired_after_resign = bool(
            person.employment_status != Person.EmploymentStatus.LEFT
            and hire is not None
            and resign_date is not None
            and hire > resign_date
        )
        if profile is not None and profile.status == PayrollSocialSecurityProfile.Status.STOPPED:
            rehired_after_stop = bool(
                person.employment_status != Person.EmploymentStatus.LEFT
                and hire is not None
                and profile.stop_month is not None
                and hire > _month_end(profile.stop_month)
                and cutoff >= hire.replace(day=1)
                and (trigger is None or trigger >= hire)
            )
            if not rehired_after_stop:
                raise HttpError(409, "该员工当前已停保且未形成后续复聘，失效任务不可办理，请核对")
        if person.employment_status == Person.EmploymentStatus.LEFT:
            if (
                (profile is not None and profile.stop_month is not None)
                or resign_date is None
                or effective_month > resign_date.replace(day=1)
            ):
                raise HttpError(409, "该员工已离职，失效增员或转主体任务不可继续办理，请核对")
        elif (
            resign_date is not None
            and not rehired_after_resign
            and effective_month > resign_date.replace(day=1)
        ):
            raise HttpError(409, "该员工已登记早于生效月的离职记录，任务已失效，请核对")
        if task.task_type == PayrollSocialChangeTask.TaskType.ENTITY_TRANSFER:
            has_versions = PayrollProfileVersion.objects.filter(
                profile__person_id=task.person_id,
                status=PayrollProfileVersion.Status.EFFECTIVE,
            ).exists()
            if has_versions:
                eff_ver = (
                    PayrollProfileVersion.objects.filter(
                        profile__person_id=task.person_id,
                        status=PayrollProfileVersion.Status.EFFECTIVE,
                        effective_from__lte=_month_end(effective_month),
                    )
                    .order_by("-effective_from", "-sort_order", "-version_no")
                    .first()
                )
                if eff_ver is None or eff_ver.payroll_entity_id != task.payroll_entity_id:
                    raise HttpError(409, "目标发薪主体在所选生效月尚未生效，请核对薪资版本生效日期")
    # 同月先增后减合法。已生效的同事项或更晚期间回执不能被较早任务覆盖。
    succeeded = PayrollSocialChangeTask.objects.filter(
        person_id=task.person_id, status=PayrollSocialChangeTask.Status.SUCCEEDED
    )
    conflicts = Q(effective_month__gt=cutoff) | Q(
        effective_month=effective_month, task_type=task.task_type
    )
    if task.task_type != PayrollSocialChangeTask.TaskType.REMOVE:
        conflicts |= Q(effective_month=cutoff, task_type=PayrollSocialChangeTask.TaskType.REMOVE)
    if succeeded.filter(conflicts).exists():
        raise HttpError(409, "该员工已有同月同事项或后续生效的五险回执，请先核对")


def complete_social_change_task(
    actor,
    *,
    task_id: int,
    version: int,
    upload,
    effective_month: str | None = None,
    note: str = "",
) -> dict:
    """上传受控回执凭证并确认办结，真实驱动五险参保档案状态变更（回执驱动红线）。"""
    user = require_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)
    if upload is None:
        raise HttpError(422, "必须上传社保办理回执凭证（PDF/图片）后才能确认办理成功")
    eff_m = _parse_optional_month(effective_month)

    # 先在事务外做快速预检，再通过受控文件服务持久化回执（file_uploads 使用 durable=True）
    snapshot = get_object_or_404(
        PayrollSocialChangeTask.objects.select_related("person", "profile"), pk=task_id
    )
    _check_social_receipt(snapshot, version)
    _check_social_task_period(
        snapshot, eff_m or snapshot.effective_month or snapshot.month, snapshot.profile
    )

    receipt_file = upload_social_security_receipt(user, task_id, upload)

    with transaction.atomic():
        task = get_object_or_404(
            PayrollSocialChangeTask.objects.select_for_update(of=("self", "person")).select_related(
                "person", "profile", "payroll_entity"
            ),
            pk=task_id,
        )
        _check_social_receipt(task, version)
        now = timezone.now()
        target_eff = eff_m or task.effective_month or task.month
        profile = (
            PayrollSocialSecurityProfile.objects.select_for_update(of=("self",))
            .filter(person_id=task.person_id)
            .first()
        )
        if profile is None:
            profile = PayrollSocialSecurityProfile.objects.create(
                person=task.person,
                payroll_entity=task.payroll_entity,
                city=_default_city_for_entity(task.payroll_entity),
                status=PayrollSocialSecurityProfile.Status.UNINSURED,
                updated_by=user,
            )

        _check_social_task_period(task, target_eff, profile)
        if task.task_type == PayrollSocialChangeTask.TaskType.ADD:
            profile.payroll_entity = task.payroll_entity
            profile.status = PayrollSocialSecurityProfile.Status.INSURED
            profile.start_month = target_eff
            profile.stop_month = None
        elif task.task_type == PayrollSocialChangeTask.TaskType.REMOVE:
            profile.status = PayrollSocialSecurityProfile.Status.STOPPED
            profile.stop_month = target_eff
        elif task.task_type == PayrollSocialChangeTask.TaskType.ENTITY_TRANSFER:
            profile.payroll_entity = task.payroll_entity
            profile.status = PayrollSocialSecurityProfile.Status.INSURED
        profile.version += 1
        profile.updated_by = user
        profile.save()

        task.profile = profile
        task.receipt_file = receipt_file
        task.receipt_uploaded_at = now
        task.effective_month = target_eff
        task.status = PayrollSocialChangeTask.Status.SUCCEEDED
        task.failure_reason = ""
        if note and note.strip():
            task.note = note.strip()[:500]
        task.handled_by = user
        task.handled_at = now
        task.version += 1
        task.save()

        record_payroll_sensitive_audit(
            actor=user,
            action="payroll_social.task_completed",
            object_type="payroll_social_change_task",
            object_id=task.pk,
            person_id=task.person_id,
            reason=(note or "").strip() or "上传社保回执凭证确认办结",
            detail={
                "task_id": task.pk,
                "task_type": task.task_type,
                "receipt_file_id": receipt_file.pk,
                "effective_month": _fmt_month(target_eff),
                "profile_status": profile.status,
            },
            public_action="payroll_social.task_completed",
            public_object_type="payroll_social_security",
            public_after={
                "task_id": task.pk,
                "person_id": task.person_id,
                "profile_id": profile.pk,
                "file_id": receipt_file.pk,
                "status": task.status,
                "task_type": task.task_type,
                "version": task.version,
            },
        )
    return get_social_change_task(user, task_id)


def fail_social_change_task(
    actor, *, task_id: int, version: int, failure_reason: str, note: str = ""
) -> dict:
    """登记办理失败原因并将参保档案置为「异常」（已办结成功任务不可回退）。"""
    user = require_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)
    reason_clean = (failure_reason or "").strip()
    if not reason_clean:
        raise HttpError(422, "标记办理失败时必须填写失败原因")

    with transaction.atomic():
        task = get_object_or_404(
            PayrollSocialChangeTask.objects.select_for_update(of=("self", "person")).select_related(
                "person", "profile", "payroll_entity"
            ),
            pk=task_id,
        )
        if task.batch_round == PayrollSocialChangeTask.BatchRound.MERGED_NEXT_FIRST_HALF:
            raise HttpError(409, "该任务已合并转入次月上半月批次，请前往次月对应任务办理")
        if task.status == PayrollSocialChangeTask.Status.SUCCEEDED:
            raise HttpError(409, "该任务已回执办结锁定，不可标记为失败")
        if task.version != version:
            raise HttpError(409, "该任务已被他人更新，请刷新后重试")

        task.status = PayrollSocialChangeTask.Status.FAILED
        task.failure_reason = reason_clean[:500]
        if note and note.strip():
            task.note = note.strip()[:500]
        task.handled_by = user
        task.handled_at = timezone.now()
        task.version += 1
        task.save()

        if task.profile_id:
            profile = PayrollSocialSecurityProfile.objects.select_for_update().get(
                pk=task.profile_id
            )
            _check_social_task_period(task, task.effective_month or task.month, profile)
            profile.status = PayrollSocialSecurityProfile.Status.EXCEPTION
            profile.version += 1
            profile.updated_by = user
            profile.save(update_fields=["status", "version", "updated_by", "updated_at"])

        record_payroll_sensitive_audit(
            actor=user,
            action="payroll_social.task_failed",
            object_type="payroll_social_change_task",
            object_id=task.pk,
            person_id=task.person_id,
            reason=reason_clean[:500],
            detail={"task_id": task.pk, "task_type": task.task_type, "version": task.version},
            public_action="payroll_social.task_failed",
            public_object_type="payroll_social_security",
            public_after={
                "task_id": task.pk,
                "person_id": task.person_id,
                "status": task.status,
                "task_type": task.task_type,
                "version": task.version,
            },
        )
    return get_social_change_task(user, task_id)


@sensitive_variables()
def export_social_change_tasks_csv(
    actor,
    *,
    month: str,
    entity_id: int | None = None,
    batch_round: str | None = None,
    task_type: str | None = None,
    include_plaintext_id: bool = False,
    reason: str = "",
) -> dict:
    """导出标准增减员申报底表（CSV UTF-8 BOM + 防公式注入）。

    默认仅导出脱敏身份证；仅当 include_plaintext_id=True 且持有 payroll.export_sensitive_payroll
    权限时解密输出完整身份证，并强制写敏感导出审计。
    """
    user = require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    if include_plaintext_id and not has_payroll_permission(user, PERM_EXPORT_SENSITIVE):
        raise PermissionDenied(
            "导出明文身份证号需要独立敏感导出权限（payroll.export_sensitive_payroll）"
        )

    data = list_social_change_tasks(
        user, month=month, entity_id=entity_id, batch_round=batch_round, task_type=task_type
    )
    export_items = (
        data["items"]
        if (batch_round and batch_round.strip())
        else [
            item
            for item in data["items"]
            if item["batch_round"] != PayrollSocialChangeTask.BatchRound.MERGED_NEXT_FIRST_HALF
        ]
    )
    person_ids = {item["person_id"] for item in export_items}
    plain_ids: dict[int, str] = {}
    if include_plaintext_id and person_ids:
        for ident in PayrollPersonIdentity.objects.filter(person_id__in=person_ids):
            plain_ids[ident.person_id] = decrypt_id_number(ident)

    headers = [
        "月份",
        "批次",
        "任务类型",
        "任务状态",
        "参保主体",
        "参保城市",
        "员工编号",
        "员工姓名",
        "身份证号" if include_plaintext_id else "身份证号（脱敏）",
        "缴费基数(元)",
        "生效月份",
        "触发来源",
        "触发日期",
        "备注",
    ]
    rows = [
        [
            item["month"],
            item["batch_round_label"],
            item["task_type_label"],
            item["status_label"],
            item["payroll_entity_name"],
            item["city"],
            item["employee_no"],
            item["person_name"],
            (
                _ExcelTextNumber(plain_ids.get(item["person_id"], ""))
                if include_plaintext_id
                else item["id_number_masked"]
            ),
            item["contribution_base"],
            item["effective_month"] or "",
            item["trigger_source_label"],
            item["trigger_date"] or "",
            item["note"],
        ]
        for item in export_items
    ]
    content_csv, sha = _build_csv(headers, rows)
    filename = f"social-security-declaration-{data['month']}.csv"
    log = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_social.tasks_exported",
        object_type="payroll_social_task_export",
        object_id=data["month"],
        reason=(reason or "").strip() or f"导出 {data['month']} 五险增减员申报名单",
        export_sha256=sha,
        detail={
            "filename": filename,
            "month": data["month"],
            "entity_id": entity_id,
            "row_count": len(rows),
            "include_plaintext_id": bool(include_plaintext_id),
        },
        public_action="payroll_social.tasks_exported",
        public_object_type="payroll_social_security",
        public_after={
            "month": data["month"],
            "entity_id": entity_id,
            "row_count": len(rows),
            "export_sha256": sha,
            "include_plaintext_id": bool(include_plaintext_id),
        },
    )
    return {
        "filename": filename,
        "content_csv": content_csv,
        "row_count": len(rows),
        "export_sha256": sha,
        "audit_log_id": log.pk,
    }


def _resolve_third_last_working_day(
    month_start: date, month_end: date, month_label: str
) -> tuple[date, int]:
    """严格基于企业工作日历计算当月倒数第 3 个工作日（fail-closed，缺日历 422 阻断）。"""
    company_id = sole_calendar_company_id()
    if company_id is None:
        raise HttpError(422, "未定位到唯一有效的公司工作日历主体，请先配置企业工作日历")
    projection = company_calendar_projection(company_id, month_start, month_end)
    missing = projection.get("missing_days") or []
    if missing:
        raise HttpError(
            422,
            f"{month_label} 企业工作日历尚缺 {len(missing)} 天"
            f"（如 {missing[0].isoformat()}），无法计算停保提醒日",
        )
    working_days = sorted(day for day, is_work in projection["days"].items() if is_work)
    if len(working_days) < 3:
        raise HttpError(
            422, f"{month_label} 企业工作日历工作天数不足 3 天，无法计算倒数第 3 个工作日"
        )
    return working_days[-3], len(working_days)


def get_stop_insurance_reminders(actor, *, month: str) -> dict:
    """检查当月离职但五险尚未停保的人员（附倒数第 3 个工作日提醒节点）。"""
    require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    month_start, month_end, month_label = _month_bounds(month)
    reminder_day, total_workdays = _resolve_third_last_working_day(
        month_start, month_end, month_label
    )
    today = timezone.localtime(timezone.now(), SHANGHAI).date()

    resignations = list(
        Resignation.objects.filter(
            last_working_date__gte=month_start, last_working_date__lte=month_end
        )
        .exclude(status__in=["CANCELLED", "VOIDED"])
        .select_related("person")
        .order_by("person_id", "-last_working_date")
    )
    resign_by_pid: dict[int, Resignation] = {}
    for res in resignations:
        if res.person_id is not None and res.person_id not in resign_by_pid:
            resign_by_pid[res.person_id] = res

    pids = set(resign_by_pid.keys())
    profiles = {
        row.person_id: row
        for row in PayrollSocialSecurityProfile.objects.filter(person_id__in=pids).select_related(
            "payroll_entity"
        )
    }
    remove_tasks = {
        row.person_id: row
        for row in PayrollSocialChangeTask.objects.filter(
            person_id__in=pids,
            month=month_start,
            task_type=PayrollSocialChangeTask.TaskType.REMOVE,
        )
    }

    items = []
    for pid, res in resign_by_pid.items():
        prof = profiles.get(pid)
        if prof is None:
            continue
        if prof.status in {
            PayrollSocialSecurityProfile.Status.STOPPED,
            PayrollSocialSecurityProfile.Status.UNINSURED,
            PayrollSocialSecurityProfile.Status.PENDING_ADD,
        }:
            continue
        task = remove_tasks.get(pid)
        items.append(
            {
                "person_id": pid,
                "employee_no": res.person.employee_no or "",
                "person_name": res.person.name or "",
                "payroll_entity_id": prof.payroll_entity_id,
                "payroll_entity_name": prof.payroll_entity.name if prof.payroll_entity_id else "",
                "profile_status": prof.status,
                "profile_status_label": PROFILE_STATUS_LABELS.get(prof.status, prof.status),
                "last_working_date": res.last_working_date.isoformat(),
                "has_remove_task": task is not None,
                "remove_task_status": task.status if task else "",
                "remove_task_status_label": TASK_STATUS_LABELS.get(task.status, "")
                if task
                else "尚未生成减员任务",
            }
        )
    items.sort(key=lambda x: (x["last_working_date"], x["employee_no"]))
    return {
        "month": month_label,
        "third_last_working_day": reminder_day.isoformat(),
        "month_working_days": total_workdays,
        "is_due_or_past": today >= reminder_day,
        "pending_count": len(items),
        "items": items,
    }


def push_stop_insurance_reminders(actor, *, month: str) -> dict:
    """向具备五险办理权限的负责人推送倒数第 3 个工作日停保强预警（接入统一通知中心）。"""
    user = require_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)
    reminder = get_stop_insurance_reminders(user, month=month)
    if reminder["pending_count"] == 0:
        raise HttpError(409, f"{reminder['month']} 当前没有未完成停保的离职员工，无需推送提醒")
    recipients = _resolve_social_notice_recipients(user)
    month_start, _, month_label = _month_bounds(month)
    sample = "、".join(item["person_name"] or item["employee_no"] for item in reminder["items"][:5])
    title = f"{month_label} 离职停保强预警（{reminder['pending_count']} 人未停保）"
    reason = (
        f"倒数第 3 个工作日为 {reminder['third_last_working_day']}，当前仍有 "
        f"{reminder['pending_count']} 名当月离职员工（如：{sample}）"
        "尚未完成五险停保回执确认，请尽快办理防止公司承担逾期费用。"
    )[:500]
    target_url = f"/payroll/social-security?month={month_label}&tab=tasks"

    with transaction.atomic():
        notices = PayrollSocialSecurityNotice.objects.bulk_create(
            [
                PayrollSocialSecurityNotice(
                    recipient_id=uid,
                    month=month_start,
                    notice_kind="STOP_REMINDER",
                    title=title[:200],
                    reason=reason,
                    severity="warning",
                    target_url=target_url,
                )
                for uid in recipients
            ]
        )
        notice_ids = [n.pk for n in notices]
        record_payroll_sensitive_audit(
            actor=user,
            action="payroll_social.stop_reminders_pushed",
            object_type="payroll_social_security_notice",
            object_id=month_label,
            reason=f"推送 {month_label} 离职停保强预警",
            detail={
                "month": month_label,
                "third_last_working_day": reminder["third_last_working_day"],
                "pending_count": reminder["pending_count"],
                "recipient_count": len(recipients),
            },
            public_action="payroll_social.stop_reminders_pushed",
            public_object_type="payroll_social_security",
            public_after={
                "month": month_label,
                "row_count": reminder["pending_count"],
                "recipient_count": len(recipients),
            },
        )
    return {
        "month": month_label,
        "third_last_working_day": reminder["third_last_working_day"],
        "pending_count": reminder["pending_count"],
        "recipient_count": len(recipients),
        "notice_ids": notice_ids,
    }


# ---------------------------------------------------------------------------
# 3. 重庆 16+10 列（.xls/.xlsx）与成都 7 列（.xlsx/.xls）混合批量解析引擎
# ---------------------------------------------------------------------------


def _read_spreadsheet_rows(filename: str, raw_bytes: bytes) -> list[tuple[int, list[object]]]:
    if not raw_bytes:
        raise HttpError(422, f"文件「{filename}」为空，请检查后重新上传")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise HttpError(422, f"文件「{filename}」超过 15MB 限制，请拆分后上传")
    ext = PurePath(filename.replace("\\", "/")).suffix.lower()
    if ext == ".xls":
        try:
            wb = xlrd.open_workbook(file_contents=raw_bytes)
            if wb.nsheets <= 0:
                raise HttpError(422, f"文件「{filename}」不包含有效工作表")
            sheet = wb.sheet_by_index(0)
            rows: list[tuple[int, list[object]]] = []
            for r_idx in range(sheet.nrows):
                vals: list[object] = []
                for c_idx in range(sheet.ncols):
                    cell = sheet.cell(r_idx, c_idx)
                    if cell.ctype == xlrd.XL_CELL_ERROR:
                        err_code = cell.value if isinstance(cell.value, int) else -1
                        vals.append(xlrd.error_text_from_code.get(err_code, "#ERROR!"))
                    elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                        vals.append(bool(cell.value))
                    elif cell.ctype == xlrd.XL_CELL_DATE:
                        try:
                            vals.append(xlrd.xldate_as_datetime(cell.value, wb.datemode))
                        except Exception:
                            vals.append(cell.value)
                    elif cell.ctype == xlrd.XL_CELL_NUMBER:
                        if isinstance(cell.value, float) and cell.value.is_integer():
                            vals.append(int(cell.value))
                        else:
                            vals.append(cell.value)
                    else:
                        vals.append(cell.value)
                rows.append((r_idx + 1, vals))
            return rows
        except HttpError:
            raise
        except Exception:
            raise HttpError(
                422, f"文件「{filename}」无法作为有效的 .xls 表格解析，请检查文件完整性"
            ) from None
    elif ext == ".xlsx":
        wb = None
        try:
            with ZipFile(io.BytesIO(raw_bytes)) as zf:
                uncompressed_total = sum(info.file_size for info in zf.infolist())
                if uncompressed_total > MAX_XLSX_UNCOMPRESSED_BYTES:
                    raise HttpError(
                        422, f"文件「{filename}」解压体积超过 50MB 安全上限，已拒绝解析"
                    )
            wb = load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
            if not wb.sheetnames:
                raise HttpError(422, f"文件「{filename}」不包含有效工作表")
            ws = wb[wb.sheetnames[0]]
            return [(idx, list(r)) for idx, r in enumerate(ws.iter_rows(values_only=True), start=1)]
        except HttpError:
            raise
        except (
            BadZipFile,
            InvalidFileException,
            OSError,
            KeyError,
            ValueError,
            SyntaxError,
            ET.ParseError,
            zlib.error,
            EOFError,
        ):
            raise HttpError(
                422, f"文件「{filename}」无法作为有效的 .xlsx 表格解析，请检查文件完整性"
            ) from None
        finally:
            if wb is not None:
                with contextlib.suppress(Exception):
                    wb.close()
    else:
        raise HttpError(422, f"文件「{filename}」格式不支持，仅支持 .xls 或 .xlsx")


def _classify_insurance_item(text: str) -> tuple[str | None, str | None, bool]:
    """根据征收品目/文件名文本识别 (insurance_type, payer_side, is_housing_fund)。"""
    raw = (text or "").strip()
    if "公积金" in raw:
        return None, None, True

    ins: str | None = None
    if "大额" in raw or "大病" in raw or "互助" in raw:
        ins = PayrollSocialPaymentDetail.InsuranceType.LARGE_MEDICAL
    elif "医疗" in raw or "医保" in raw or "生育" in raw:
        ins = PayrollSocialPaymentDetail.InsuranceType.MEDICAL
    elif "养老" in raw:
        ins = PayrollSocialPaymentDetail.InsuranceType.PENSION
    elif "失业" in raw:
        ins = PayrollSocialPaymentDetail.InsuranceType.UNEMPLOYMENT
    elif "工伤" in raw:
        ins = PayrollSocialPaymentDetail.InsuranceType.INJURY

    side: str | None = None
    if "个人" in raw:
        side = PayrollSocialPaymentDetail.PayerSide.PERSONAL
    elif "单位" in raw or "公司" in raw or "企业缴纳" in raw or "企业部分" in raw or "雇主" in raw:
        side = PayrollSocialPaymentDetail.PayerSide.COMPANY
    elif ins == PayrollSocialPaymentDetail.InsuranceType.INJURY:
        # 工伤保险法定仅由单位缴纳
        side = PayrollSocialPaymentDetail.PayerSide.COMPANY

    return ins, side, False


def _parse_chengdu_filename(filename: str) -> tuple[date | None, str | None, str | None, bool]:
    """解析成都文件名，如 `2026-11——养老（个人）.xlsx`、`2026年1月_基本医疗(单位).xlsx`。"""
    stem = PurePath(filename.replace("\\", "/")).stem
    detected_month: date | None = None
    m = re.search(r"(20\d{2})\s*[-_年./]?\s*(1[0-2]|0?[1-9])(?:月|$|[^\d])", stem)
    if m:
        detected_month = date(int(m.group(1)), int(m.group(2)), 1)
    ins, side, is_hf = _classify_insurance_item(stem)
    return detected_month, ins, side, is_hf


def _find_col(
    headers_norm: list[str], keywords: tuple[str, ...], *, exclude: tuple[str, ...] = ()
) -> int | None:
    norm_excludes = [_normalize_header(e) for e in exclude]
    for kw in keywords:
        nkw = _normalize_header(kw)
        for idx, h in enumerate(headers_norm):
            if not h:
                continue
            if any(ex and ex in h for ex in norm_excludes):
                continue
            if h == nkw:
                return idx
    for kw in keywords:
        nkw = _normalize_header(kw)
        for idx, h in enumerate(headers_norm):
            if not h:
                continue
            if any(ex and ex in h for ex in norm_excludes):
                continue
            if nkw in h:
                return idx
    return None


def _detect_template_and_header(
    rows: list[tuple[int, list[object]]],
) -> tuple[str, int, list[str]]:
    """自动识别重庆 10 列税票 / 重庆 16 列明细 / 成都 7 列明细并定位表头行。"""
    for idx, (_row_no, cells) in enumerate(rows[:15]):
        norms = [_normalize_header(_cell_to_exact_text(c)) for c in cells]
        joined = "|".join(norms)
        if not any(norms):
            continue
        # 1) 重庆 10 列已缴费税票汇总表
        if ("电子税票号码" in joined or "税票号码" in joined) and (
            "已缴费费额" in joined
            or "实缴金额" in joined
            or "缴款金额" in joined
            or "征收品目" in joined
        ):
            return "CQ_10_TAX_RECEIPT", idx, norms
        # 2) 重庆 16 列申报明细（姓名、证件号、参保费种/征收品目/子目、所属日期/所属期）
        has_name = any(n in {"姓名", "参保人姓名", "职工姓名"} or "姓名" in n for n in norms)
        has_id = any("证件号码" in n or "身份证" in n for n in norms)
        has_item = any(
            "征收品目" in n or "征收项目" in n or "参保费种" in n or "征收子目" in n or "险种" in n
            for n in norms
        )
        has_period = any(
            "费款所属日期起" in n
            or "费款所属日期" in n
            or "所属日期起" in n
            or "所属期起" in n
            or "费款所属期" in n
            for n in norms
        )
        has_amt = any(
            "本期应缴费额" in n
            or "应缴费额" in n
            or "应缴金额" in n
            or "实缴金额" in n
            or "缴费金额" in n
            for n in norms
        )
        if has_name and has_id and has_item and (has_period or has_amt):
            return "CQ_16", idx, norms
        # 3) 成都 7 列单险种明细（姓名、证件号码、缴费工资/基数、费率、应缴费额）
        has_base = any("缴费基数" in n or "缴费工资" in n for n in norms)
        if has_name and has_id and (has_base or has_amt):
            return "CD_7", idx, norms
    return "UNKNOWN", -1, []


def _parse_file_overrides(overrides_json: str | None) -> dict[str, dict]:
    if not overrides_json or not str(overrides_json).strip():
        return {}
    try:
        parsed = json.loads(overrides_json)
    except (TypeError, ValueError):
        raise HttpError(422, "文件标签覆盖配置（file_overrides_json）不是有效的 JSON") from None
    if not isinstance(parsed, dict):
        raise HttpError(422, "文件标签覆盖配置必须为按文件名索引的 JSON 对象")
    validated: dict[str, dict] = {}
    for raw_k, raw_v in parsed.items():
        fname = str(raw_k)
        if not isinstance(raw_v, dict):
            raise HttpError(422, f"文件「{fname}」的标签覆盖配置必须为 JSON 对象")
        cleaned: dict[str, object] = {}
        tpl = raw_v.get("template_type")
        if tpl not in (None, ""):
            if tpl not in {"CQ_16", "CQ_10_TAX_RECEIPT", "CD_7"}:
                raise HttpError(422, f"文件「{fname}」的 template_type 非法：{tpl}")
            cleaned["template_type"] = tpl
        fm = raw_v.get("fee_month")
        if fm not in (None, ""):
            _parse_optional_month(str(fm))
            cleaned["fee_month"] = str(fm).strip()
        ins = raw_v.get("insurance_type")
        if ins not in (None, ""):
            if ins not in INSURANCE_LABELS:
                raise HttpError(422, f"文件「{fname}」的险种（insurance_type）非法：{ins}")
            cleaned["insurance_type"] = ins
        side = raw_v.get("payer_side")
        if side not in (None, ""):
            if side not in PAYER_SIDE_LABELS:
                raise HttpError(422, f"文件「{fname}」的缴纳方（payer_side）非法：{side}")
            cleaned["payer_side"] = side
        if (
            cleaned.get("insurance_type") == PayrollSocialPaymentDetail.InsuranceType.INJURY
            and cleaned.get("payer_side") == PayrollSocialPaymentDetail.PayerSide.PERSONAL
        ):
            raise HttpError(
                422, f"文件「{fname}」配置非法：工伤保险依法仅由单位缴纳，不允许选择「个人」"
            )
        validated[fname] = cleaned
    return validated


def _find_excel_error_in_row(cells: list[object]) -> str | None:
    for cell in cells:
        txt = _cell_to_exact_text(cell)
        if _is_excel_error_text(txt):
            return txt
    return None


@sensitive_variables()
def _parse_import_files(
    *,
    entity: PayrollEntity,
    default_month: date,
    files: list[tuple[str, bytes]],
    overrides: dict[str, dict],
) -> dict:
    if not files:
        raise HttpError(422, "请至少上传 1 个 .xls 或 .xlsx 实缴明细文件")
    if len(files) > MAX_BATCH_FILES:
        raise HttpError(422, f"单次最多同时上传 {MAX_BATCH_FILES} 个文件")

    parsed_details: list[dict] = []
    parsed_receipts: list[dict] = []
    errors: list[dict] = []
    file_summaries: list[dict] = []

    seen_detail_hashes: set[str] = set()
    seen_receipt_hashes: set[str] = set()
    legacy_detail_hashes: dict[str, str] = {}
    candidate_receipt_hashes: set[str] = set()

    # 先解析所有文件，再统一查库去重（避免 N+1 查询）
    raw_file_entries: list[dict] = []

    for filename, raw_bytes in files:
        safe_name = PurePath(filename.replace("\\", "/")).name or "upload.xlsx"
        override = overrides.get(safe_name) or overrides.get(filename) or {}
        try:
            rows = _read_spreadsheet_rows(safe_name, raw_bytes)
        except HttpError as exc:
            errors.append(
                {
                    "filename": safe_name,
                    "row_no": 0,
                    "field": "file",
                    "message": str(exc.message),
                }
            )
            file_summaries.append(
                {
                    "filename": safe_name,
                    "template_type": "UNKNOWN",
                    "template_label": TEMPLATE_LABELS["UNKNOWN"],
                    "detected_month": None,
                    "detected_insurance_type": None,
                    "detected_payer_side": None,
                    "needs_label_confirmation": False,
                    "row_count": 0,
                    "valid_count": 0,
                    "duplicate_count": 0,
                    "backpay_count": 0,
                    "tax_receipt_count": 0,
                    "error_count": 1,
                    "personal_total": "0.00",
                    "company_total": "0.00",
                    "tax_receipt_total": "0.00",
                    "warnings": [],
                }
            )
            continue

        template_type, header_idx, header_norms = _detect_template_and_header(rows)
        if override.get("template_type") in {"CQ_16", "CQ_10_TAX_RECEIPT", "CD_7"}:
            template_type = override["template_type"]

        if template_type == "UNKNOWN" or header_idx < 0:
            errors.append(
                {
                    "filename": safe_name,
                    "row_no": 1,
                    "field": "header",
                    "message": "无法自动识别为重庆16列、重庆10列税票或成都7列模板，请核对表头",
                }
            )
            file_summaries.append(
                {
                    "filename": safe_name,
                    "template_type": "UNKNOWN",
                    "template_label": TEMPLATE_LABELS["UNKNOWN"],
                    "detected_month": None,
                    "detected_insurance_type": None,
                    "detected_payer_side": None,
                    "needs_label_confirmation": False,
                    "row_count": len(rows),
                    "valid_count": 0,
                    "duplicate_count": 0,
                    "backpay_count": 0,
                    "tax_receipt_count": 0,
                    "error_count": 1,
                    "personal_total": "0.00",
                    "company_total": "0.00",
                    "tax_receipt_total": "0.00",
                    "warnings": [],
                }
            )
            continue

        data_rows = rows[header_idx + 1 :]
        file_entry = {
            "filename": safe_name,
            "template_type": template_type,
            "detected_month": None,
            "detected_insurance_type": None,
            "detected_payer_side": None,
            "needs_label_confirmation": False,
            "row_count": 0,
            "error_count": 0,
            "warnings": [],
            "details": [],
            "receipts": [],
        }

        if template_type == "CQ_10_TAX_RECEIPT":
            c_no = _find_col(header_norms, ("电子税票号码", "税票号码", "票号"))
            c_proj = _find_col(header_norms, ("征收项目", "参保费种"))
            c_item = _find_col(header_norms, ("征收品目", "险种"))
            c_amt = _find_col(header_norms, ("已缴费费额", "实缴金额", "缴款金额", "金额"))
            c_start = _find_col(
                header_norms, ("费款所属日期起", "费款所属期起", "所属日期起", "所属期起")
            )
            c_end = _find_col(
                header_norms, ("费款所属日期止", "费款所属期止", "所属日期止", "所属期止")
            )
            c_entry = _find_col(header_norms, ("入库日期",))
            c_pay = _find_col(header_norms, ("缴款日期", "实缴日期"))
            c_inv = _find_col(header_norms, ("开票日期", "填发日期"))
            c_agency = _find_col(header_norms, ("经办机构", "税务机关", "征收机关"))

            for row_no, cells in data_rows:
                first_txt = _cell_to_exact_text(cells[0]) if cells else ""
                if not any(_cell_to_exact_text(c) for c in cells):
                    continue
                if _is_summary_row_text(first_txt) or any(
                    _is_summary_row_text(_cell_to_exact_text(c)) for c in cells[:2]
                ):
                    continue
                file_entry["row_count"] += 1
                err_val = _find_excel_error_in_row(cells)
                if err_val is not None:
                    file_entry["error_count"] += 1
                    errors.append(
                        {
                            "filename": safe_name,
                            "row_no": row_no,
                            "field": "formula_error",
                            "message": (
                                f"检测到 Excel 公式错误值「{err_val}」，"
                                "已阻断该行导入，请修正原表后重传"
                            ),
                        }
                    )
                    continue
                receipt_no = (
                    _cell_to_exact_text(cells[c_no])
                    if c_no is not None and c_no < len(cells)
                    else ""
                )
                levy_project = (
                    _cell_to_exact_text(cells[c_proj])
                    if c_proj is not None and c_proj < len(cells)
                    else ""
                )
                levy_item = (
                    _cell_to_exact_text(cells[c_item])
                    if c_item is not None and c_item < len(cells)
                    else ""
                )
                if "公积金" in levy_project or "公积金" in levy_item:
                    file_entry["error_count"] += 1
                    errors.append(
                        {
                            "filename": safe_name,
                            "row_no": row_no,
                            "field": "levy_item",
                            "message": "本台账严格限定五险，严禁导入公积金税票",
                        }
                    )
                    continue
                paid_amt = _parse_money_cell(
                    cells[c_amt] if c_amt is not None and c_amt < len(cells) else None
                )
                if not receipt_no or paid_amt is None:
                    file_entry["error_count"] += 1
                    errors.append(
                        {
                            "filename": safe_name,
                            "row_no": row_no,
                            "field": "tax_receipt",
                            "message": "税票号码或已缴费费额/实缴金额缺失/格式无效",
                        }
                    )
                    continue
                try:
                    p_start, p_end, fee_m = _payment_period(
                        cells[c_start] if c_start is not None and c_start < len(cells) else None,
                        cells[c_end] if c_end is not None and c_end < len(cells) else None,
                        default_month,
                    )
                except ValueError as exc:
                    file_entry["error_count"] += 1
                    errors.append(
                        {
                            "filename": safe_name,
                            "row_no": row_no,
                            "field": "period",
                            "message": str(exc),
                        }
                    )
                    continue
                dedup_src = (
                    f"tax|{entity.pk}|{receipt_no}|{levy_item or levy_project}|"
                    f"{p_start.isoformat()}|{p_end.isoformat()}|{paid_amt:.2f}"
                )
                d_hash = hashlib.sha256(dedup_src.encode("utf-8")).hexdigest()
                candidate_receipt_hashes.add(d_hash)
                file_entry["receipts"].append(
                    {
                        "fee_month": fee_m,
                        "tax_receipt_no": receipt_no[:128],
                        "levy_project": levy_project[:128],
                        "levy_item": (levy_item or levy_project or "五险汇总")[:128],
                        "paid_amount": paid_amt,
                        "period_start": p_start,
                        "period_end": p_end,
                        "entry_date": _parse_date_cell(cells[c_entry])
                        if c_entry is not None and c_entry < len(cells)
                        else None,
                        "payment_date": _parse_date_cell(cells[c_pay])
                        if c_pay is not None and c_pay < len(cells)
                        else None,
                        "invoice_date": _parse_date_cell(cells[c_inv])
                        if c_inv is not None and c_inv < len(cells)
                        else None,
                        "agency": (
                            _cell_to_exact_text(cells[c_agency])
                            if c_agency is not None and c_agency < len(cells)
                            else ""
                        )[:128],
                        "source_filename": safe_name[:255],
                        "dedup_hash": d_hash,
                    }
                )
            file_entry["warnings"].append(
                "重庆10列税票汇总表仅用于主体总额交叉核验，不重复计入按人扣款"
            )

        elif template_type == "CQ_16":
            c_name = _find_col(header_norms, ("姓名", "参保人姓名", "职工姓名"))
            c_id_type = _find_col(header_norms, ("身份证件类型", "证件类型"))
            c_id = _find_col(header_norms, ("身份证件号码", "证件号码", "身份证号码", "身份证号"))
            c_agency = _find_col(header_norms, ("社保经办机构", "经办机构", "参保机构"))
            c_proj = _find_col(header_norms, ("参保费种", "征收项目"))
            c_item = _find_col(header_norms, ("征收品目", "险种名称", "险种"))
            c_sub_item = _find_col(header_norms, ("征收子目",))
            c_side = _find_col(
                header_norms, ("缴纳方", "缴费主体", "缴费方", "费款性质", "征收类型")
            )
            c_start = _find_col(
                header_norms, ("费款所属日期起", "费款所属期起", "所属日期起", "所属期起")
            )
            c_end = _find_col(
                header_norms, ("费款所属日期止", "费款所属期止", "所属日期止", "所属期止")
            )
            c_wage = _find_col(header_norms, ("职工工资", "缴费工资", "工资基数"))
            c_base = _find_col(header_norms, ("缴费基数", "计费依据"))
            c_rate = _find_col(header_norms, ("费率", "缴费比例"))
            c_amt = _find_col(
                header_norms, ("本期应缴费额", "应缴费额", "应缴金额", "实缴金额", "缴费金额")
            )

            for row_no, cells in data_rows:
                if not any(_cell_to_exact_text(c) for c in cells):
                    continue
                name_raw = (
                    _cell_to_exact_text(cells[c_name])
                    if c_name is not None and c_name < len(cells)
                    else ""
                )
                first_txt = _cell_to_exact_text(cells[0]) if cells else ""
                if _is_summary_row_text(name_raw) or _is_summary_row_text(first_txt):
                    continue
                file_entry["row_count"] += 1
                err_val = _find_excel_error_in_row(cells)
                if err_val is not None:
                    file_entry["error_count"] += 1
                    errors.append(
                        {
                            "filename": safe_name,
                            "row_no": row_no,
                            "field": "formula_error",
                            "message": (
                                f"检测到 Excel 公式错误值「{err_val}」，"
                                "已阻断该行导入，请修正原表后重传"
                            ),
                        }
                    )
                    continue
                id_raw = (
                    _cell_to_exact_text(cells[c_id])
                    if c_id is not None and c_id < len(cells)
                    else ""
                )
                if not name_raw or not id_raw:
                    file_entry["error_count"] += 1
                    errors.append(
                        {
                            "filename": safe_name,
                            "row_no": row_no,
                            "field": "identity",
                            "message": "姓名或证件号码缺失",
                        }
                    )
                    continue
                levy_proj = (
                    _cell_to_exact_text(cells[c_proj])
                    if c_proj is not None and c_proj < len(cells)
                    else ""
                )
                levy_item = (
                    _cell_to_exact_text(cells[c_item])
                    if c_item is not None and c_item < len(cells)
                    else ""
                )
                levy_sub_item = (
                    _cell_to_exact_text(cells[c_sub_item])
                    if c_sub_item is not None and c_sub_item < len(cells)
                    else ""
                )
                side_raw = (
                    _cell_to_exact_text(cells[c_side])
                    if c_side is not None and c_side < len(cells)
                    else ""
                )
                combined_label = " ".join(
                    part for part in (levy_proj, levy_item, levy_sub_item, side_raw) if part
                ).strip()
                ins_type, payer_side, is_hf = _classify_insurance_item(combined_label)
                if is_hf:
                    file_entry["error_count"] += 1
                    errors.append(
                        {
                            "filename": safe_name,
                            "row_no": row_no,
                            "field": "levy_item",
                            "message": "本台账严格限定五险，严禁导入公积金明细",
                        }
                    )
                    continue
                if ins_type is None or payer_side is None:
                    file_entry["error_count"] += 1
                    errors.append(
                        {
                            "filename": safe_name,
                            "row_no": row_no,
                            "field": "levy_item",
                            "message": (
                                f"无法从「{combined_label}」识别五险险种或缴纳方（个人/单位）"
                            ),
                        }
                    )
                    continue
                if (
                    ins_type == PayrollSocialPaymentDetail.InsuranceType.INJURY
                    and payer_side == PayrollSocialPaymentDetail.PayerSide.PERSONAL
                ):
                    file_entry["error_count"] += 1
                    errors.append(
                        {
                            "filename": safe_name,
                            "row_no": row_no,
                            "field": "levy_item",
                            "message": (
                                f"品目「{combined_label}」非法：工伤保险依法仅由单位缴纳，"
                                "不允许导入「个人」缴纳方"
                            ),
                        }
                    )
                    continue
                amt = _parse_money_cell(
                    cells[c_amt] if c_amt is not None and c_amt < len(cells) else None, detail=True
                )
                if amt is None:
                    file_entry["error_count"] += 1
                    errors.append(
                        {
                            "filename": safe_name,
                            "row_no": row_no,
                            "field": "payable_amount",
                            "message": "本期应缴费额缺失或为无效/负数金额",
                        }
                    )
                    continue
                try:
                    p_start, p_end, fee_m = _payment_period(
                        cells[c_start] if c_start is not None and c_start < len(cells) else None,
                        cells[c_end] if c_end is not None and c_end < len(cells) else None,
                        default_month,
                    )
                except ValueError as exc:
                    file_entry["error_count"] += 1
                    errors.append(
                        {
                            "filename": safe_name,
                            "row_no": row_no,
                            "field": "period",
                            "message": str(exc),
                        }
                    )
                    continue
                is_backpay = (fee_m != default_month) or (
                    p_start.year != p_end.year or p_start.month != p_end.month
                )
                id_digest, id_masked, id_valid = _compute_id_digest(id_raw)
                maternity_tag = "|MATERNITY" if "生育" in combined_label else ""
                d_hash, legacy_hash = _detail_hashes(
                    f"{entity.pk}|{id_digest}|{ins_type}{maternity_tag}|{payer_side}|{p_start}|{p_end}",
                    amt,
                )
                legacy_detail_hashes[d_hash] = legacy_hash
                wage_val = _parse_money_cell(
                    cells[c_wage] if c_wage is not None and c_wage < len(cells) else None
                ) or Decimal("0.00")
                base_val = _parse_money_cell(
                    cells[c_base] if c_base is not None and c_base < len(cells) else None
                ) or Decimal("0.00")
                rate_val = _parse_rate_cell(
                    cells[c_rate] if c_rate is not None and c_rate < len(cells) else None
                )
                file_entry["details"].append(
                    {
                        "fee_month": fee_m,
                        "import_month": default_month,
                        "is_backpay": is_backpay,
                        "template_type": PayrollSocialPaymentDetail.TemplateType.CQ_16,
                        "source_filename": safe_name[:255],
                        "source_row_no": row_no,
                        "person_name_raw": name_raw[:128],
                        "id_type": (
                            _cell_to_exact_text(cells[c_id_type])
                            if c_id_type is not None and c_id_type < len(cells)
                            else "居民身份证"
                        )[:64],
                        "id_number_masked": id_masked[:64],
                        "id_number_digest": id_digest,
                        "id_number_valid": id_valid,
                        "agency": (
                            _cell_to_exact_text(cells[c_agency])
                            if c_agency is not None and c_agency < len(cells)
                            else ""
                        )[:128],
                        "insurance_type": ins_type,
                        "payer_side": payer_side,
                        "levy_item_raw": (combined_label or levy_sub_item or levy_item)[:128],
                        "period_start": p_start,
                        "period_end": p_end,
                        "wage_base": wage_val,
                        "contribution_base": base_val,
                        "rate": rate_val,
                        "payable_amount": amt,
                        "dedup_hash": d_hash,
                    }
                )

        elif template_type == "CD_7":
            fn_month, fn_ins, fn_side, fn_is_hf = _parse_chengdu_filename(safe_name)
            if fn_is_hf:
                file_entry["error_count"] += 1
                errors.append(
                    {
                        "filename": safe_name,
                        "row_no": 0,
                        "field": "filename",
                        "message": "文件名含「公积金」，本台账严格限定五险，禁止导入公积金文件",
                    }
                )
            ov_month = (
                _parse_optional_month(override.get("fee_month"))
                if override.get("fee_month")
                else None
            )
            ov_ins = override.get("insurance_type")
            ov_side = override.get("payer_side")

            resolved_month = ov_month or fn_month or default_month
            resolved_ins = ov_ins or fn_ins
            resolved_side = ov_side or fn_side
            if (
                resolved_ins == PayrollSocialPaymentDetail.InsuranceType.INJURY
                and not resolved_side
            ):
                resolved_side = PayrollSocialPaymentDetail.PayerSide.COMPANY

            file_entry["detected_month"] = _fmt_month(resolved_month)
            file_entry["detected_insurance_type"] = resolved_ins
            file_entry["detected_payer_side"] = resolved_side

            if not fn_is_hf and (
                resolved_ins == PayrollSocialPaymentDetail.InsuranceType.INJURY
                and resolved_side == PayrollSocialPaymentDetail.PayerSide.PERSONAL
            ):
                file_entry["needs_label_confirmation"] = True
                file_entry["error_count"] += 1
                errors.append(
                    {
                        "filename": safe_name,
                        "row_no": 0,
                        "field": "filename_label",
                        "message": "工伤保险依法仅由单位缴纳，不允许配置或导入「个人」缴纳方",
                    }
                )
            elif not fn_is_hf and (resolved_ins is None or resolved_side is None):
                file_entry["needs_label_confirmation"] = True
                file_entry["error_count"] += 1
                errors.append(
                    {
                        "filename": safe_name,
                        "row_no": 0,
                        "field": "filename_label",
                        "message": (
                            "成都7列文件名未能完整解析「险种」或「个人/单位」，"
                            "请在预览区手动选择确认后再导入"
                        ),
                    }
                )
            elif not fn_is_hf:
                c_name = _find_col(header_norms, ("姓名", "参保人姓名", "职工姓名"))
                c_id_type = _find_col(header_norms, ("身份证件类型", "证件类型"))
                c_id = _find_col(
                    header_norms, ("身份证件号码", "证件号码", "身份证号码", "身份证号")
                )
                c_wage = _find_col(header_norms, ("职工工资", "缴费工资", "申报工资"))
                c_base = _find_col(header_norms, ("缴费基数",))
                c_rate = _find_col(header_norms, ("费率", "缴费比例"))
                c_amt = _find_col(
                    header_norms, ("本期应缴费额", "应缴费额", "应缴金额", "实缴金额", "缴费金额")
                )

                p_start = resolved_month
                p_end = _month_end(resolved_month)
                is_backpay = resolved_month != default_month
                for row_no, cells in data_rows:
                    if not any(_cell_to_exact_text(c) for c in cells):
                        continue
                    name_raw = (
                        _cell_to_exact_text(cells[c_name])
                        if c_name is not None and c_name < len(cells)
                        else ""
                    )
                    first_txt = _cell_to_exact_text(cells[0]) if cells else ""
                    if _is_summary_row_text(name_raw) or _is_summary_row_text(first_txt):
                        continue
                    file_entry["row_count"] += 1
                    err_val = _find_excel_error_in_row(cells)
                    if err_val is not None:
                        file_entry["error_count"] += 1
                        errors.append(
                            {
                                "filename": safe_name,
                                "row_no": row_no,
                                "field": "formula_error",
                                "message": (
                                    f"检测到 Excel 公式错误值「{err_val}」，"
                                    "已阻断该行导入，请修正原表后重传"
                                ),
                            }
                        )
                        continue
                    id_raw = (
                        _cell_to_exact_text(cells[c_id])
                        if c_id is not None and c_id < len(cells)
                        else ""
                    )
                    if not name_raw or not id_raw:
                        file_entry["error_count"] += 1
                        errors.append(
                            {
                                "filename": safe_name,
                                "row_no": row_no,
                                "field": "identity",
                                "message": "姓名或证件号码缺失",
                            }
                        )
                        continue
                    amt = _parse_money_cell(
                        cells[c_amt] if c_amt is not None and c_amt < len(cells) else None,
                        detail=True,
                    )
                    if amt is None:
                        file_entry["error_count"] += 1
                        errors.append(
                            {
                                "filename": safe_name,
                                "row_no": row_no,
                                "field": "payable_amount",
                                "message": "应缴费额缺失或为无效/负数金额",
                            }
                        )
                        continue
                    id_digest, id_masked, id_valid = _compute_id_digest(id_raw)
                    d_hash, legacy_hash = _detail_hashes(
                        f"{entity.pk}|{id_digest}|{resolved_ins}|{resolved_side}|{p_start}|{p_end}",
                        amt,
                    )
                    legacy_detail_hashes[d_hash] = legacy_hash
                    wage_val = _parse_money_cell(
                        cells[c_wage] if c_wage is not None and c_wage < len(cells) else None
                    ) or Decimal("0.00")
                    base_val = _parse_money_cell(
                        cells[c_base] if c_base is not None and c_base < len(cells) else None
                    ) or Decimal("0.00")
                    rate_val = _parse_rate_cell(
                        cells[c_rate] if c_rate is not None and c_rate < len(cells) else None
                    )
                    file_entry["details"].append(
                        {
                            "fee_month": resolved_month,
                            "import_month": default_month,
                            "is_backpay": is_backpay,
                            "template_type": PayrollSocialPaymentDetail.TemplateType.CD_7,
                            "source_filename": safe_name[:255],
                            "source_row_no": row_no,
                            "person_name_raw": name_raw[:128],
                            "id_type": (
                                _cell_to_exact_text(cells[c_id_type])
                                if c_id_type is not None and c_id_type < len(cells)
                                else "居民身份证"
                            )[:64],
                            "id_number_masked": id_masked[:64],
                            "id_number_digest": id_digest,
                            "id_number_valid": id_valid,
                            "agency": "成都社保",
                            "insurance_type": resolved_ins,
                            "payer_side": resolved_side,
                            "levy_item_raw": (
                                f"{INSURANCE_LABELS.get(resolved_ins, resolved_ins)}"
                                f"（{PAYER_SIDE_LABELS.get(resolved_side, resolved_side)}）"
                            )[:128],
                            "period_start": p_start,
                            "period_end": p_end,
                            "wage_base": wage_val,
                            "contribution_base": base_val,
                            "rate": rate_val,
                            "payable_amount": amt,
                            "dedup_hash": d_hash,
                        }
                    )

        raw_file_entries.append(file_entry)

    existing_detail_hashes = (
        set(
            PayrollSocialPaymentDetail.objects.filter(
                dedup_hash__in=set(legacy_detail_hashes).union(legacy_detail_hashes.values())
            ).values_list("dedup_hash", flat=True)
        )
        if legacy_detail_hashes
        else set()
    )
    existing_receipt_hashes = (
        set(
            PayrollSocialTaxReceipt.objects.filter(
                dedup_hash__in=candidate_receipt_hashes
            ).values_list("dedup_hash", flat=True)
        )
        if candidate_receipt_hashes
        else set()
    )

    total_detail_rows = 0
    new_detail_rows = 0
    skipped_dup_rows = 0
    backpay_rows = 0
    tax_receipt_count = 0
    grand_personal = Decimal("0.00")
    grand_company = Decimal("0.00")
    grand_tax = Decimal("0.00")

    for fe in raw_file_entries:
        f_valid = 0
        f_dup = 0
        f_backpay = 0
        f_tax = 0
        f_personal = Decimal("0.00")
        f_company = Decimal("0.00")
        f_tax_total = Decimal("0.00")

        for item in fe["details"]:
            total_detail_rows += 1
            h = item["dedup_hash"]
            legacy_match = legacy_detail_hashes[h] in existing_detail_hashes
            if legacy_match and item["payable_amount"] != _quantize_money(item["payable_amount"]):
                fe["error_count"] += 1
                errors.append(
                    {
                        "filename": fe["filename"],
                        "row_no": item["source_row_no"],
                        "field": "payable_amount",
                        "message": "已有按分记录的历史缴费，无法区分分以下金额，请核对原批次",
                    }
                )
                continue
            if legacy_match or h in existing_detail_hashes or h in seen_detail_hashes:
                f_dup += 1
                skipped_dup_rows += 1
                continue
            seen_detail_hashes.add(h)
            parsed_details.append(item)
            f_valid += 1
            new_detail_rows += 1
            if item["is_backpay"]:
                f_backpay += 1
                backpay_rows += 1
            if item["payer_side"] == PayrollSocialPaymentDetail.PayerSide.PERSONAL:
                f_personal += item["payable_amount"]
                grand_personal += item["payable_amount"]
            else:
                f_company += item["payable_amount"]
                grand_company += item["payable_amount"]

        for rcpt in fe["receipts"]:
            h = rcpt["dedup_hash"]
            if h in existing_receipt_hashes or h in seen_receipt_hashes:
                f_dup += 1
                skipped_dup_rows += 1
                continue
            seen_receipt_hashes.add(h)
            parsed_receipts.append(rcpt)
            f_tax += 1
            tax_receipt_count += 1
            f_tax_total += rcpt["paid_amount"]
            grand_tax += rcpt["paid_amount"]

        file_summaries.append(
            {
                "filename": fe["filename"],
                "template_type": fe["template_type"],
                "template_label": TEMPLATE_LABELS.get(fe["template_type"], fe["template_type"]),
                "detected_month": fe["detected_month"],
                "detected_insurance_type": fe["detected_insurance_type"],
                "detected_payer_side": fe["detected_payer_side"],
                "needs_label_confirmation": fe["needs_label_confirmation"],
                "row_count": fe["row_count"],
                "valid_count": f_valid,
                "duplicate_count": f_dup,
                "backpay_count": f_backpay,
                "tax_receipt_count": f_tax,
                "error_count": fe["error_count"],
                "personal_total": _money_str(f_personal),
                "company_total": _money_str(f_company),
                "tax_receipt_total": _money_str(f_tax_total),
                "warnings": fe["warnings"],
            }
        )

    can_confirm = len(errors) == 0 and (len(parsed_details) > 0 or len(parsed_receipts) > 0)
    return {
        "preview": {
            "payroll_entity_id": entity.pk,
            "payroll_entity_name": entity.name,
            "default_month": _fmt_month(default_month) or "",
            "file_count": len(files),
            "total_detail_rows": total_detail_rows,
            "new_detail_rows": new_detail_rows,
            "skipped_duplicate_rows": skipped_dup_rows,
            "backpay_row_count": backpay_rows,
            "tax_receipt_count": tax_receipt_count,
            "error_count": len(errors),
            "can_confirm": can_confirm,
            "personal_total": _money_str(grand_personal),
            "company_total": _money_str(grand_company),
            "tax_receipt_total": _money_str(grand_tax),
            "files": file_summaries,
            "errors": errors,
        },
        "details": parsed_details,
        "receipts": parsed_receipts,
        "personal_total_dec": _quantize_money(grand_personal),
        "company_total_dec": _quantize_money(grand_company),
    }


@sensitive_variables()
def preview_social_payment_import(
    actor,
    *,
    payroll_entity_id: int,
    default_month: str,
    files: list[tuple[str, bytes]],
    file_overrides_json: str | None = None,
) -> dict:
    require_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)
    entity = get_object_or_404(PayrollEntity, pk=payroll_entity_id)
    month_start, _, _ = _month_bounds(default_month)
    overrides = _parse_file_overrides(file_overrides_json)
    parsed = _parse_import_files(
        entity=entity, default_month=month_start, files=files, overrides=overrides
    )
    return parsed["preview"]


@sensitive_variables()
def confirm_social_payment_import(
    actor,
    *,
    payroll_entity_id: int,
    default_month: str,
    files: list[tuple[str, bytes]],
    file_overrides_json: str | None = None,
    note: str = "",
) -> dict:
    """确认导入五险实缴明细与税票，并自动重算受影响月份的按人汇总、5类预警与离职逾期费用。"""
    user = require_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)
    entity = get_object_or_404(PayrollEntity, pk=payroll_entity_id)
    month_start, _, month_label = _month_bounds(default_month)
    overrides = _parse_file_overrides(file_overrides_json)

    with transaction.atomic():
        _acquire_advisory_xact_lock(f"payment-import:{entity.pk}")
        parsed = _parse_import_files(
            entity=entity, default_month=month_start, files=files, overrides=overrides
        )
        preview = parsed["preview"]
        if preview["error_count"] > 0:
            raise HttpError(
                422,
                f"导入预检存在 {preview['error_count']} 处错误"
                f"（如：{preview['errors'][0]['message']}），已整批拦截未入库",
            )
        if not parsed["details"] and not parsed["receipts"]:
            raise HttpError(409, "所有明细与税票均已存在（完全重复），未产生新的入库记录")

        # 依据证件查重摘要精确关联员工主库（绝不按姓名盲绑）
        digests = {d["id_number_digest"] for d in parsed["details"] if d["id_number_digest"]}
        identity_map = (
            {
                row.id_number_digest: row.person_id
                for row in PayrollPersonIdentity.objects.filter(id_number_digest__in=digests).only(
                    "person_id", "id_number_digest"
                )
            }
            if digests
            else {}
        )

        batch = PayrollSocialImportBatch.objects.create(
            payroll_entity=entity,
            default_month=month_start,
            file_count=preview["file_count"],
            total_detail_rows=preview["total_detail_rows"],
            imported_detail_rows=len(parsed["details"]),
            skipped_duplicate_rows=preview["skipped_duplicate_rows"],
            backpay_row_count=preview["backpay_row_count"],
            tax_receipt_count=len(parsed["receipts"]),
            personal_total=parsed["personal_total_dec"],
            company_total=parsed["company_total_dec"],
            note=(note or "").strip()[:500],
            files_summary_json=preview["files"],
            imported_by=user,
        )

        if parsed["details"]:
            PayrollSocialPaymentDetail.objects.bulk_create(
                [
                    PayrollSocialPaymentDetail(
                        batch=batch,
                        payroll_entity=entity,
                        person_id=identity_map.get(d["id_number_digest"]),
                        **d,
                    )
                    for d in parsed["details"]
                ]
            )
        if parsed["receipts"]:
            PayrollSocialTaxReceipt.objects.bulk_create(
                [
                    PayrollSocialTaxReceipt(batch=batch, payroll_entity=entity, **r)
                    for r in parsed["receipts"]
                ]
            )

        affected_months = sorted(
            {d["fee_month"] for d in parsed["details"]}
            | {r["fee_month"] for r in parsed["receipts"]}
            | {month_start}
        )
        total_alerts = 0
        total_overdue = 0
        for fm in affected_months:
            rec = _reconcile_entity_month_locked(entity=entity, fee_month=fm, actor=user)
            total_alerts += rec["open_alert_count"]
            total_overdue += rec["overdue_expense_count"]
        from .monthly_adjustments import withdraw_social_fee_month_calculated_drafts

        withdraw_social_fee_month_calculated_drafts(affected_months)

        log = record_payroll_sensitive_audit(
            actor=user,
            action="payroll_social.payments_imported",
            object_type="payroll_social_import_batch",
            object_id=batch.pk,
            reason=(note or "").strip() or f"导入 {entity.name} {month_label} 五险实缴批次",
            detail={
                "batch_id": batch.pk,
                "entity_id": entity.pk,
                "default_month": month_label,
                "file_count": batch.file_count,
                "imported_detail_rows": batch.imported_detail_rows,
                "skipped_duplicate_rows": batch.skipped_duplicate_rows,
                "tax_receipt_count": batch.tax_receipt_count,
                "personal_total": _money_str(batch.personal_total),
                "company_total": _money_str(batch.company_total),
                "affected_fee_months": [_fmt_month(m) for m in affected_months],
            },
            public_action="payroll_social.payments_imported",
            public_object_type="payroll_social_security",
            public_after={
                "batch_id": batch.pk,
                "entity_id": entity.pk,
                "month": month_label,
                "file_count": batch.file_count,
                "imported_count": batch.imported_detail_rows,
                "skipped_duplicate_count": batch.skipped_duplicate_rows,
                "tax_receipt_count": batch.tax_receipt_count,
                "alert_count": total_alerts,
                "overdue_count": total_overdue,
            },
        )

    user_names = _collect_user_names({user.pk})
    return {
        "batch": _serialize_batch(batch, user_names),
        "affected_fee_months": [_fmt_month(m) or "" for m in affected_months],
        "reconciled_alert_count": total_alerts,
        "overdue_company_expense_count": total_overdue,
        "audit_log_id": log.pk,
    }


def get_social_import_batch_replay(actor, batch_id: int, audit_log_id: int) -> dict:
    """CLI 零明文回放辅助函数。"""
    require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    batch = get_object_or_404(
        PayrollSocialImportBatch.objects.select_related("payroll_entity"), pk=batch_id
    )
    user_names = _collect_user_names({batch.imported_by_id} if batch.imported_by_id else set())
    affected_dates = sorted(
        set(
            PayrollSocialPaymentDetail.objects.filter(batch_id=batch.pk).values_list(
                "fee_month", flat=True
            )
        )
        | set(
            PayrollSocialTaxReceipt.objects.filter(batch_id=batch.pk).values_list(
                "fee_month", flat=True
            )
        )
        | {batch.default_month}
    )
    affected = [_fmt_month(m) or "" for m in affected_dates]
    open_alerts = PayrollSocialReconciliationAlert.objects.filter(
        payroll_entity_id=batch.payroll_entity_id,
        fee_month__in=affected_dates,
        is_resolved=False,
    ).count()
    overdue_cnt = PayrollSocialOverdueCompanyExpense.objects.filter(
        payroll_entity_id=batch.payroll_entity_id,
        fee_month__in=affected_dates,
    ).count()
    return {
        "batch": _serialize_batch(batch, user_names),
        "affected_fee_months": affected,
        "reconciled_alert_count": open_alerts,
        "overdue_company_expense_count": overdue_cnt,
        "audit_log_id": audit_log_id,
    }


# ---------------------------------------------------------------------------
# 4. 权威月度五险汇总 + 5 类智能对账引擎 + 公司承担离职逾期台账
# ---------------------------------------------------------------------------


def _reconcile_entity_month_locked(*, entity: PayrollEntity, fee_month: date, actor) -> dict:
    """在事务内重建指定主体与费款所属月的权威五险台账、5 类预警与离职逾期费用。"""
    month_label = _fmt_month(fee_month) or ""
    _acquire_advisory_xact_lock(f"reconcile:{entity.pk}:{month_label}")

    details = list(
        PayrollSocialPaymentDetail.objects.filter(payroll_entity=entity, fee_month=fee_month)
        .select_related("person")
        .order_by("id")
    )

    # 先补充尚未关联 person 的明细（如果员工后来补录了身份证）
    unlinked_digests = {
        d.id_number_digest for d in details if d.person_id is None and d.id_number_digest
    }
    if unlinked_digests:
        id_map = {
            row.id_number_digest: row.person_id
            for row in PayrollPersonIdentity.objects.filter(
                id_number_digest__in=unlinked_digests
            ).only("person_id", "id_number_digest")
        }
        to_update = []
        for d in details:
            if d.person_id is None and d.id_number_digest in id_map:
                d.person_id = id_map[d.id_number_digest]
                to_update.append(d)
        if to_update:
            PayrollSocialPaymentDetail.objects.bulk_update(to_update, ["person"])
            # 重新预加载 person
            details = list(
                PayrollSocialPaymentDetail.objects.filter(
                    payroll_entity=entity, fee_month=fee_month
                )
                .select_related("person")
                .order_by("id")
            )

    # 按 id_number_digest 分组汇总
    grouped: dict[str, list[PayrollSocialPaymentDetail]] = defaultdict(list)
    for d in details:
        grouped[d.id_number_digest].append(d)

    matched_person_ids = {d.person_id for d in details if d.person_id is not None}
    resign_map = _latest_resignation_dates(matched_person_ids)
    profiles_by_pid = {
        row.person_id: row
        for row in PayrollSocialSecurityProfile.objects.filter(payroll_entity=entity)
        .select_related("person")
        .all()
    }
    all_profiles_for_matched = {
        row.person_id: row
        for row in PayrollSocialSecurityProfile.objects.filter(person_id__in=matched_person_ids)
        .select_related("payroll_entity")
        .all()
    }

    # 先清理当月不再存在的 summary
    if grouped:
        PayrollSocialMonthlySummary.objects.filter(
            payroll_entity=entity, fee_month=fee_month
        ).exclude(id_number_digest__in=list(grouped.keys())).delete()
    else:
        PayrollSocialMonthlySummary.objects.filter(
            payroll_entity=entity, fee_month=fee_month
        ).delete()

    # 读取上月汇总用于金额波动对比
    prev_m = _prev_month(fee_month)
    prev_summaries = {
        row.id_number_digest: row
        for row in PayrollSocialMonthlySummary.objects.filter(
            payroll_entity=entity, fee_month=prev_m
        )
    }

    summaries_by_digest: dict[str, PayrollSocialMonthlySummary] = {}
    overdue_person_ids: set[int] = set()
    neg_guard_person_ids = set(
        PayrollSocialOverdueCompanyExpense.objects.filter(
            payroll_entity=entity,
            fee_month=fee_month,
            source_type=PayrollSocialOverdueCompanyExpense.SourceType.PAYROLL_NEGATIVE_GUARD,
        ).values_list("person_id", flat=True)
    )
    detected_alerts: dict[tuple[str, str], dict] = {}

    for digest, rows in grouped.items():
        p_pension = Decimal("0.00")
        p_medical = Decimal("0.00")
        p_unemp = Decimal("0.00")
        c_total = Decimal("0.00")
        reg_personal = Decimal("0.00")
        reg_company = Decimal("0.00")
        has_backpay = False
        person = None
        masked = ""
        raw_names: set[str] = set()
        invalid_id_rows: list[int] = []
        dup_item_counter: dict[tuple[str, str, date, date, bool], int] = defaultdict(int)

        for d in rows:
            if d.person is not None and person is None:
                person = d.person
            if d.id_number_masked and not masked:
                masked = d.id_number_masked
            if d.person_name_raw:
                raw_names.add(d.person_name_raw.strip())
            if not d.id_number_valid:
                invalid_id_rows.append(d.source_row_no)
            if d.is_backpay:
                has_backpay = True
            dup_item_counter[
                (
                    d.insurance_type,
                    d.payer_side,
                    d.period_start,
                    d.period_end,
                    "生育" in (d.levy_item_raw or ""),
                )
            ] += 1

            if d.payer_side == PayrollSocialPaymentDetail.PayerSide.PERSONAL:
                if d.insurance_type == PayrollSocialPaymentDetail.InsuranceType.PENSION:
                    p_pension += d.payable_amount
                elif d.insurance_type in {
                    PayrollSocialPaymentDetail.InsuranceType.MEDICAL,
                    PayrollSocialPaymentDetail.InsuranceType.LARGE_MEDICAL,
                }:
                    # 基本医疗 + 大额医疗互助合并归入 personal_medical
                    p_medical += d.payable_amount
                elif d.insurance_type == PayrollSocialPaymentDetail.InsuranceType.UNEMPLOYMENT:
                    p_unemp += d.payable_amount
                if not d.is_backpay:
                    reg_personal += d.payable_amount
            else:
                c_total += d.payable_amount
                if not d.is_backpay:
                    reg_company += d.payable_amount

        p_total = p_pension + p_medical + p_unemp

        emp_no = person.employee_no or "" if person else ""
        display_name = (person.name or "") if person else next(iter(raw_names), "")

        # 检查是否属于「费款所属月前已离职」的公司承担逾期费用
        # 若员工重入职且最新入职日晚于旧离职日，则不沿用旧离职记录
        is_overdue = False
        resign_date: date | None = None
        if person is not None:
            hire_anchor = person.hire_date or person.probation_start_date
            raw_resign = resign_map.get(person.pk)
            if raw_resign is not None and (hire_anchor is None or raw_resign >= hire_anchor):
                resign_date = raw_resign
            emp_status = (person.employment_status or "").strip()
            if (emp_status == "LEFT" and (resign_date is None or resign_date < fee_month)) or (
                emp_status == "LEAVING" and resign_date is not None and resign_date < fee_month
            ):
                is_overdue = True

        resign_desc = (
            f"已于 {resign_date.isoformat()} 离职（早于费款所属月 {month_label}）"
            if resign_date is not None
            else f"已处于离职状态（未登记离职日期，早于费款所属月 {month_label}）"
        )
        if person is not None and is_overdue:
            overdue_person_ids.add(person.pk)
            if person.pk not in neg_guard_person_ids:
                PayrollSocialOverdueCompanyExpense.objects.update_or_create(
                    payroll_entity=entity,
                    fee_month=fee_month,
                    person=person,
                    defaults={
                        "source_type": PayrollSocialOverdueCompanyExpense.SourceType.RECONCILIATION,
                        "employee_no_snapshot": emp_no,
                        "person_name_snapshot": display_name,
                        "resignation_last_working_date": resign_date,
                        "personal_amount": _quantize_money(p_total),
                        "company_amount": _quantize_money(c_total),
                        "total_amount": _quantize_money(p_total) + _quantize_money(c_total),
                        "source_detail_ids": [d.pk for d in rows],
                        "reason_note": (
                            f"员工{resign_desc}，无下月薪资可扣，"
                            "依法由公司承担逾期未停保费用，严禁向离职员工追缴"
                        ),
                        "updated_by": actor if getattr(actor, "pk", None) else None,
                    },
                )

        is_company_borne_overdue = is_overdue or (
            person is not None and person.pk in neg_guard_person_ids
        )
        summary, _ = PayrollSocialMonthlySummary.objects.update_or_create(
            payroll_entity=entity,
            fee_month=fee_month,
            id_number_digest=digest,
            defaults={
                "person": person,
                "id_number_masked": masked,
                "employee_no_snapshot": emp_no,
                "person_name_snapshot": display_name[:128],
                "personal_pension": p_pension,
                "personal_medical": p_medical,
                "personal_unemployment": p_unemp,
                "personal_total": p_total,
                "company_total": c_total,
                "has_backpay": has_backpay,
                "is_company_borne_overdue": is_company_borne_overdue,
                "reconciliation_status": PayrollSocialMonthlySummary.ReconciliationStatus.MATCHED,
                "detail_row_count": len(rows),
            },
        )
        summaries_by_digest[digest] = summary

        # 预警 2：停保/不在册多缴（含离职逾期）
        prof_for_entity = profiles_by_pid.get(person.pk) if person else None
        if person is None:
            detected_alerts[
                (
                    PayrollSocialReconciliationAlert.AlertKind.STOPPED_OR_UNENROLLED_OVERPAID,
                    f"unmatched:{digest[:32]}",
                )
            ] = {
                "person": None,
                "employee_no_snapshot": "",
                "person_name_snapshot": display_name[:128],
                "id_number_masked": masked,
                "summary": (
                    f"实缴明细「{display_name}」（{masked}）"
                    "未匹配到系统员工证件档案，存在不在册多缴风险"
                ),
                "detail_json": {
                    "personal_total": _money_str(p_total),
                    "company_total": _money_str(c_total),
                    "reason": "person_identity_unmatched",
                },
            }
        elif is_overdue:
            resign_label = resign_date.isoformat() if resign_date is not None else "未登记"
            detected_alerts[
                (
                    PayrollSocialReconciliationAlert.AlertKind.STOPPED_OR_UNENROLLED_OVERPAID,
                    f"overdue:{person.pk}",
                )
            ] = {
                "person": person,
                "employee_no_snapshot": emp_no,
                "person_name_snapshot": display_name[:128],
                "id_number_masked": masked,
                "summary": (
                    f"已离职员工「{display_name}」（离职日 {resign_label}）在 "
                    f"{month_label} 仍有实缴扣款"
                    f"（合计 {_money_str(p_total + c_total)} 元），"
                    "已自动归入公司承担离职逾期社保费用台账"
                ),
                "detail_json": {
                    "resignation_date": resign_date.isoformat()
                    if resign_date is not None
                    else None,
                    "personal_total": _money_str(p_total),
                    "company_total": _money_str(c_total),
                    "company_borne_overdue": True,
                },
            }
        elif prof_for_entity is None or prof_for_entity.status in {
            PayrollSocialSecurityProfile.Status.STOPPED,
            PayrollSocialSecurityProfile.Status.UNINSURED,
        }:
            other_prof = all_profiles_for_matched.get(person.pk)
            status_desc = (
                PROFILE_STATUS_LABELS.get(prof_for_entity.status, prof_for_entity.status)
                if prof_for_entity
                else (
                    f"归属其他主体（{other_prof.payroll_entity.name}）"
                    if other_prof
                    else "未建五险档案"
                )
            )
            detected_alerts[
                (
                    PayrollSocialReconciliationAlert.AlertKind.STOPPED_OR_UNENROLLED_OVERPAID,
                    f"stopped_or_out:{person.pk}",
                )
            ] = {
                "person": person,
                "employee_no_snapshot": emp_no,
                "person_name_snapshot": display_name[:128],
                "id_number_masked": masked,
                "summary": (
                    f"员工「{display_name}」在「{entity.name}」当前状态为「{status_desc}」，"
                    f"但存在实缴扣款（合计 {_money_str(p_total + c_total)} 元）"
                ),
                "detail_json": {
                    "profile_status": prof_for_entity.status if prof_for_entity else "NONE",
                    "personal_total": _money_str(p_total),
                    "company_total": _money_str(c_total),
                },
            }

        # 预警 3：姓名与主库不符
        if person is not None:
            mismatched_names = sorted(
                n for n in raw_names if n and n != (person.name or "").strip()
            )
            if mismatched_names:
                detected_alerts[
                    (
                        PayrollSocialReconciliationAlert.AlertKind.NAME_MISMATCH,
                        f"name:{person.pk}",
                    )
                ] = {
                    "person": person,
                    "employee_no_snapshot": emp_no,
                    "person_name_snapshot": display_name[:128],
                    "id_number_masked": masked,
                    "summary": (
                        f"证件匹配员工「{person.name}」，"
                        f"但实缴表姓名为「{' / '.join(mismatched_names)}」"
                    ),
                    "detail_json": {
                        "master_name": person.name or "",
                        "imported_names": mismatched_names,
                    },
                }

        # 预警 4：身份证异常或同险种重复明细
        dup_items = [
            f"{INSURANCE_LABELS.get(k[0], k[0])}({PAYER_SIDE_LABELS.get(k[1], k[1])})×{cnt}"
            for k, cnt in dup_item_counter.items()
            if cnt > 1
        ]
        if invalid_id_rows or dup_items:
            parts = []
            if invalid_id_rows:
                parts.append(f"证件号格式/校验码异常（行号 {invalid_id_rows[:5]}）")
            if dup_items:
                parts.append(f"同属期同险种存在多条明细（{'、'.join(dup_items[:4])}）")
            detected_alerts[
                (
                    PayrollSocialReconciliationAlert.AlertKind.IDENTITY_OR_DUPLICATE,
                    f"id_dup:{digest[:32]}",
                )
            ] = {
                "person": person,
                "employee_no_snapshot": emp_no,
                "person_name_snapshot": display_name[:128],
                "id_number_masked": masked,
                "summary": f"「{display_name}」{'；'.join(parts)}",
                "detail_json": {
                    "invalid_id_rows": invalid_id_rows,
                    "duplicate_items": dup_items,
                },
            }

        # 预警 5：金额较上月异常波动（±20% 或 ≥100 元，补缴不误报普通波动但单独标注）
        prev_sum = prev_summaries.get(digest)
        if prev_sum is not None:
            prev_total = prev_sum.personal_total + prev_sum.company_total
            curr_regular = reg_personal + reg_company
            curr_total = p_total + c_total
            compare_val = (
                curr_regular if (has_backpay and curr_regular > Decimal("0.00")) else curr_total
            )
            if prev_total > Decimal("0.00"):
                diff = abs(compare_val - prev_total)
                ratio = diff / prev_total
                if diff >= Decimal("100.00") or ratio >= Decimal("0.20"):
                    pct = (ratio * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
                    backpay_suffix = (
                        "，含补缴已剔除后对比" if has_backpay and curr_regular > 0 else ""
                    )
                    detected_alerts[
                        (
                            PayrollSocialReconciliationAlert.AlertKind.AMOUNT_FLUCTUATION,
                            f"fluct:{digest[:32]}",
                        )
                    ] = {
                        "person": person,
                        "employee_no_snapshot": emp_no,
                        "person_name_snapshot": display_name[:128],
                        "id_number_masked": masked,
                        "summary": (
                            f"「{display_name}」实缴总额较上月变动 {pct}%"
                            f"（上月 {_money_str(prev_total)} 元"
                            f" → 本月 {_money_str(compare_val)} 元{backpay_suffix}）"
                        ),
                        "detail_json": {
                            "previous_total": _money_str(prev_total),
                            "current_total": _money_str(curr_total),
                            "compared_total": _money_str(compare_val),
                            "has_backpay": has_backpay,
                        },
                    }

    # 仅清理不再逾期的对账来源旧记录（严禁误删薪资二期防负值保护写入的记录）
    cleanup_qs = PayrollSocialOverdueCompanyExpense.objects.filter(
        payroll_entity=entity,
        fee_month=fee_month,
        source_type=PayrollSocialOverdueCompanyExpense.SourceType.RECONCILIATION,
    )
    if overdue_person_ids:
        cleanup_qs = cleanup_qs.exclude(person_id__in=overdue_person_ids)
    cleanup_qs.delete()

    # 预警 1：在保漏缴（本主体在保档案在 fee_month 应参保但无实缴汇总）
    paid_person_ids = {s.person_id for s in summaries_by_digest.values() if s.person_id is not None}
    missing_profiles = [
        (pid, prof)
        for pid, prof in profiles_by_pid.items()
        if prof.status == PayrollSocialSecurityProfile.Status.INSURED
        and (prof.start_month is None or prof.start_month <= fee_month)
        and (prof.stop_month is None or prof.stop_month > fee_month)
        and pid not in paid_person_ids
    ]
    missing_id_masked = (
        _id_masked_map({pid for pid, _ in missing_profiles}) if missing_profiles else {}
    )
    for pid, prof in missing_profiles:
        p = prof.person
        detected_alerts[
            (
                PayrollSocialReconciliationAlert.AlertKind.INSURED_MISSING_PAYMENT,
                f"missing:{pid}",
            )
        ] = {
            "person": p,
            "employee_no_snapshot": p.employee_no or "",
            "person_name_snapshot": p.name or "",
            "id_number_masked": missing_id_masked.get(pid, ""),
            "summary": (
                f"在保员工「{p.name}」（{p.employee_no}）在 {month_label} 未查到实缴明细，疑似漏缴"
            ),
            "detail_json": {
                "profile_id": prof.pk,
                "start_month": _fmt_month(prof.start_month),
                "contribution_base": _money_str(prof.contribution_base),
            },
        }

    # 同步落库预警（已核验记录在事实实质变化时重开；删除已消除的未解决旧预警）
    existing_alerts = {
        (a.alert_kind, a.alert_key): a
        for a in PayrollSocialReconciliationAlert.objects.filter(
            payroll_entity=entity, fee_month=fee_month
        )
    }
    obsolete_ids = [
        a.pk
        for key, a in existing_alerts.items()
        if key not in detected_alerts and not a.is_resolved
    ]
    if obsolete_ids:
        PayrollSocialReconciliationAlert.objects.filter(pk__in=obsolete_ids).delete()

    for (kind, alert_key), payload in detected_alerts.items():
        existing = existing_alerts.get((kind, alert_key))
        if existing is None:
            PayrollSocialReconciliationAlert.objects.create(
                payroll_entity=entity,
                fee_month=fee_month,
                alert_kind=kind,
                alert_key=alert_key,
                **payload,
            )
        else:
            changed_materially = existing.detail_json != payload["detail_json"]
            existing.person = payload["person"]
            existing.employee_no_snapshot = payload["employee_no_snapshot"]
            existing.person_name_snapshot = payload["person_name_snapshot"]
            existing.id_number_masked = payload["id_number_masked"]
            existing.summary = payload["summary"]
            existing.detail_json = payload["detail_json"]
            update_fields = [
                "person",
                "employee_no_snapshot",
                "person_name_snapshot",
                "id_number_masked",
                "summary",
                "detail_json",
                "updated_at",
            ]
            if existing.is_resolved and changed_materially:
                existing.is_resolved = False
                existing.resolved_by = None
                existing.resolved_at = None
                existing.resolve_note = ""
                update_fields.extend(["is_resolved", "resolved_by", "resolved_at", "resolve_note"])
            existing.save(update_fields=update_fields)

    # 回写每条 summary 的 reconciliation_status
    final_alerts = list(
        PayrollSocialReconciliationAlert.objects.filter(payroll_entity=entity, fee_month=fee_month)
    )
    open_by_pid: set[int] = set()
    open_by_digest_prefix: set[str] = set()
    resolved_by_pid: set[int] = set()
    resolved_by_digest_prefix: set[str] = set()
    for a in final_alerts:
        prefix = a.alert_key.split(":", 1)[1] if ":" in a.alert_key else ""
        if a.is_resolved:
            if a.person_id:
                resolved_by_pid.add(a.person_id)
            if prefix:
                resolved_by_digest_prefix.add(prefix)
        else:
            if a.person_id:
                open_by_pid.add(a.person_id)
            if prefix:
                open_by_digest_prefix.add(prefix)

    for digest, summary in summaries_by_digest.items():
        has_open = (summary.person_id in open_by_pid) or (digest[:32] in open_by_digest_prefix)
        has_res = (summary.person_id in resolved_by_pid) or (
            digest[:32] in resolved_by_digest_prefix
        )
        new_st = (
            PayrollSocialMonthlySummary.ReconciliationStatus.ALERT
            if has_open
            else (
                PayrollSocialMonthlySummary.ReconciliationStatus.RESOLVED
                if has_res
                else PayrollSocialMonthlySummary.ReconciliationStatus.MATCHED
            )
        )
        if summary.reconciliation_status != new_st:
            summary.reconciliation_status = new_st
            summary.save(update_fields=["reconciliation_status", "updated_at"])

    overdue_total_count = PayrollSocialOverdueCompanyExpense.objects.filter(
        payroll_entity=entity, fee_month=fee_month
    ).count()
    return {
        "summary_count": len(summaries_by_digest),
        "open_alert_count": sum(1 for a in final_alerts if not a.is_resolved),
        "overdue_expense_count": overdue_total_count,
    }


def reconcile_social_security_month(actor, *, fee_month: str, entity_id: int | None = None) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)
    month_start, _, month_label = _month_bounds(fee_month)
    entities = (
        [get_object_or_404(PayrollEntity, pk=entity_id)]
        if entity_id
        else list(PayrollEntity.objects.filter(is_enabled=True).order_by("id"))
    )
    summary_total = 0
    open_alerts = 0
    overdue_total = 0
    with transaction.atomic():
        for ent in entities:
            _acquire_advisory_xact_lock(f"reconcile:{ent.pk}:{month_label}")
            res = _reconcile_entity_month_locked(entity=ent, fee_month=month_start, actor=user)
            summary_total += res["summary_count"]
            open_alerts += res["open_alert_count"]
            overdue_total += res["overdue_expense_count"]
        from .monthly_adjustments import withdraw_social_fee_month_calculated_drafts

        withdraw_social_fee_month_calculated_drafts([month_start])
        record_payroll_sensitive_audit(
            actor=user,
            action="payroll_social.reconciled",
            object_type="payroll_social_reconciliation",
            object_id=month_label,
            reason=f"重跑 {month_label} 五险对账引擎",
            detail={
                "fee_month": month_label,
                "entity_ids": [e.pk for e in entities],
                "summary_count": summary_total,
                "open_alert_count": open_alerts,
                "overdue_expense_count": overdue_total,
            },
            public_action="payroll_social.reconciled",
            public_object_type="payroll_social_security",
            public_after={
                "fee_month": month_label,
                "entity_id": entity_id,
                "row_count": summary_total,
                "alert_count": open_alerts,
                "overdue_count": overdue_total,
            },
        )
    return {
        "fee_month": month_label,
        "entity_ids": [e.pk for e in entities],
        "summary_count": summary_total,
        "open_alert_count": open_alerts,
        "overdue_expense_count": overdue_total,
    }


def resolve_social_reconciliation_alert(actor, *, alert_id: int, resolve_note: str) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)
    note_clean = (resolve_note or "").strip()
    if not note_clean:
        raise HttpError(422, "核验处理说明不能为空")
    meta = (
        PayrollSocialReconciliationAlert.objects.filter(pk=alert_id)
        .values("payroll_entity_id", "fee_month")
        .first()
    )
    if meta is None:
        raise HttpError(404, "未找到指定的五险对账预警")
    lock_tag = f"reconcile:{meta['payroll_entity_id']}:{_fmt_month(meta['fee_month'])}"
    with transaction.atomic():
        _acquire_advisory_xact_lock(lock_tag)
        alert = get_object_or_404(
            PayrollSocialReconciliationAlert.objects.select_for_update(of=("self",)).select_related(
                "payroll_entity"
            ),
            pk=alert_id,
        )
        alert.is_resolved = True
        alert.resolve_note = note_clean[:500]
        alert.resolved_by = user
        alert.resolved_at = timezone.now()
        alert.save(
            update_fields=[
                "is_resolved",
                "resolve_note",
                "resolved_by",
                "resolved_at",
                "updated_at",
            ]
        )
        # 同步刷新关联 summary 的对账状态
        _reconcile_entity_month_locked(
            entity=alert.payroll_entity, fee_month=alert.fee_month, actor=user
        )
        from .monthly_adjustments import withdraw_social_fee_month_calculated_drafts

        withdraw_social_fee_month_calculated_drafts([alert.fee_month])
        record_payroll_sensitive_audit(
            actor=user,
            action="payroll_social.alert_resolved",
            object_type="payroll_social_reconciliation_alert",
            object_id=alert.pk,
            person_id=alert.person_id,
            reason=note_clean[:500],
            detail={
                "alert_id": alert.pk,
                "alert_kind": alert.alert_kind,
                "fee_month": _fmt_month(alert.fee_month),
            },
            public_action="payroll_social.alert_resolved",
            public_object_type="payroll_social_security",
            public_after={
                "alert_id": alert.pk,
                "fee_month": _fmt_month(alert.fee_month),
                "person_id": alert.person_id,
            },
        )
    user_names = _collect_user_names({user.pk})
    return _serialize_alert(alert, user_names)


def get_social_reconciliation_alert(actor, alert_id: int) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    alert = get_object_or_404(
        PayrollSocialReconciliationAlert.objects.select_related("payroll_entity"), pk=alert_id
    )
    user_names = _collect_user_names({alert.resolved_by_id} if alert.resolved_by_id else set())
    return _serialize_alert(alert, user_names)


def push_social_reconciliation_alerts(
    actor, *, fee_month: str, entity_id: int | None = None
) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)
    month_start, _, month_label = _month_bounds(fee_month)
    qs = PayrollSocialReconciliationAlert.objects.filter(fee_month=month_start, is_resolved=False)
    if entity_id:
        qs = qs.filter(payroll_entity_id=entity_id)
    open_alerts = list(qs.order_by("id"))
    if not open_alerts:
        raise HttpError(409, f"{month_label} 当前没有未处理的五险对账预警，无需推送")
    recipients = _resolve_social_notice_recipients(user)
    sample = "、".join(
        a.person_name_snapshot or a.employee_no_snapshot or "未匹配" for a in open_alerts[:5]
    )
    title = f"{month_label} 五险实缴对账异常预警（{len(open_alerts)} 条）"
    reason = (
        f"发现 {len(open_alerts)} 条未处理五险对账异常（如：{sample}），"
        "请前往社保五险台账核验处理。"
    )[:500]
    target_url = f"/payroll/social-security?month={month_label}&tab=payments"
    with transaction.atomic():
        notices = PayrollSocialSecurityNotice.objects.bulk_create(
            [
                PayrollSocialSecurityNotice(
                    recipient_id=uid,
                    month=month_start,
                    notice_kind="RECONCILIATION_ALERT",
                    title=title[:200],
                    reason=reason,
                    severity="warning",
                    target_url=target_url,
                )
                for uid in recipients
            ]
        )
        notice_ids = [n.pk for n in notices]
        record_payroll_sensitive_audit(
            actor=user,
            action="payroll_social.alerts_pushed",
            object_type="payroll_social_reconciliation_alert",
            object_id=month_label,
            reason=f"推送 {month_label} 五险对账异常预警",
            detail={
                "fee_month": month_label,
                "entity_id": entity_id,
                "open_alert_count": len(open_alerts),
                "recipient_count": len(recipients),
            },
            public_action="payroll_social.alerts_pushed",
            public_object_type="payroll_social_security",
            public_after={
                "fee_month": month_label,
                "entity_id": entity_id,
                "alert_count": len(open_alerts),
                "recipient_count": len(recipients),
            },
        )
    return {
        "fee_month": month_label,
        "open_alert_count": len(open_alerts),
        "recipient_count": len(recipients),
        "notice_ids": notice_ids,
    }


def get_social_payments_ledger(
    actor, *, fee_month: str, entity_id: int | None = None, alert_kind: str | None = None
) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    month_start, _, month_label = _month_bounds(fee_month)

    sum_qs = PayrollSocialMonthlySummary.objects.filter(fee_month=month_start).select_related(
        "payroll_entity"
    )
    tax_qs = PayrollSocialTaxReceipt.objects.filter(fee_month=month_start).select_related(
        "payroll_entity"
    )
    alert_qs = PayrollSocialReconciliationAlert.objects.filter(
        fee_month=month_start
    ).select_related("payroll_entity")
    overdue_qs = PayrollSocialOverdueCompanyExpense.objects.filter(
        fee_month=month_start
    ).select_related("payroll_entity")
    batch_qs = PayrollSocialImportBatch.objects.filter(default_month=month_start).select_related(
        "payroll_entity"
    )
    if entity_id:
        sum_qs = sum_qs.filter(payroll_entity_id=entity_id)
        tax_qs = tax_qs.filter(payroll_entity_id=entity_id)
        alert_qs = alert_qs.filter(payroll_entity_id=entity_id)
        overdue_qs = overdue_qs.filter(payroll_entity_id=entity_id)
        batch_qs = batch_qs.filter(payroll_entity_id=entity_id)

    summaries = list(sum_qs.order_by("payroll_entity_id", "employee_no_snapshot", "id"))
    receipts = list(tax_qs.order_by("payroll_entity_id", "tax_receipt_no", "id"))
    all_alerts = list(alert_qs.order_by("is_resolved", "alert_kind", "id"))
    overdue_rows = list(overdue_qs.order_by("payroll_entity_id", "employee_no_snapshot", "id"))
    batches = list(batch_qs.order_by("-created_at", "-id")[:20])

    counts_by_kind = {k: 0 for k in ALL_ALERT_KINDS}
    open_alert_count = 0
    for a in all_alerts:
        if not a.is_resolved:
            open_alert_count += 1
            counts_by_kind[a.alert_kind] = counts_by_kind.get(a.alert_kind, 0) + 1

    filtered_alerts = (
        [a for a in all_alerts if a.alert_kind == alert_kind]
        if alert_kind and alert_kind in counts_by_kind
        else all_alerts
    )

    p_pension = sum((s.personal_pension for s in summaries), Decimal("0.00"))
    p_medical = sum((s.personal_medical for s in summaries), Decimal("0.00"))
    p_unemp = sum((s.personal_unemployment for s in summaries), Decimal("0.00"))
    p_total = sum((s.personal_total for s in summaries), Decimal("0.00"))
    c_total = sum((s.company_total for s in summaries), Decimal("0.00"))
    detail_grand = _quantize_money(p_total + c_total)
    tax_total = sum((r.paid_amount for r in receipts), Decimal("0.00"))
    tax_diff = _quantize_money(detail_grand - tax_total) if receipts else Decimal("0.00")
    overdue_total = sum((o.total_amount for o in overdue_rows), Decimal("0.00"))

    user_ids = {a.resolved_by_id for a in filtered_alerts if a.resolved_by_id} | {
        b.imported_by_id for b in batches if b.imported_by_id
    }
    user_names = _collect_user_names(user_ids)

    return {
        "fee_month": month_label,
        "entity_id": entity_id,
        "summary_count": len(summaries),
        "personal_pension_total": _money_str(p_pension),
        "personal_medical_total": _money_str(p_medical),
        "personal_unemployment_total": _money_str(p_unemp),
        "personal_total": _money_str(p_total),
        "company_total": _money_str(c_total),
        "detail_grand_total": _money_str(detail_grand),
        "tax_receipt_count": len(receipts),
        "tax_receipt_total": _money_str(tax_total),
        "tax_receipt_diff": _money_str(tax_diff),
        "open_alert_count": open_alert_count,
        "alert_counts_by_kind": counts_by_kind,
        "overdue_expense_count": len(overdue_rows),
        "overdue_expense_total": _money_str(overdue_total),
        "summaries": [_serialize_summary(s) for s in summaries],
        "tax_receipts": [_serialize_tax_receipt(r) for r in receipts],
        "alerts": [_serialize_alert(a, user_names) for a in filtered_alerts],
        "overdue_expenses": [_serialize_overdue_expense(o) for o in overdue_rows],
        "batches": [_serialize_batch(b, user_names) for b in batches],
    }


def social_security_overview(
    actor, *, month: str | None = None, entity_id: int | None = None
) -> dict:
    user = require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    month_start, month_end, month_label = _month_bounds(month)

    entities = list(PayrollEntity.objects.order_by("id"))
    prof_qs = PayrollSocialSecurityProfile.objects.all()
    task_qs = PayrollSocialChangeTask.objects.filter(month=month_start)
    if entity_id:
        prof_qs = prof_qs.filter(payroll_entity_id=entity_id)
        task_qs = task_qs.filter(payroll_entity_id=entity_id)

    profiles = list(prof_qs.only("id", "status"))
    tasks = list(task_qs.only("id", "task_type", "batch_round", "status"))
    ledger = get_social_payments_ledger(user, fee_month=month_label, entity_id=entity_id)

    calendar_ready = True
    calendar_error = ""
    stop_day: str | None = None
    stop_due_count = 0
    try:
        rem = get_stop_insurance_reminders(user, month=month_label)
        stop_day = rem["third_last_working_day"]
        stop_due_count = rem["pending_count"]
    except HttpError as exc:
        calendar_ready = False
        calendar_error = str(exc.message)

    backpay_cnt = PayrollSocialPaymentDetail.objects.filter(
        fee_month=month_start,
        is_backpay=True,
        **({"payroll_entity_id": entity_id} if entity_id else {}),
    ).count()

    return {
        "month": month_label,
        "entity_id": entity_id,
        "capabilities": {
            "can_view": True,
            "can_manage": can_manage_social_security(user),
            "can_export_sensitive": has_payroll_permission(user, PERM_EXPORT_SENSITIVE),
        },
        "entities": [
            {
                "id": e.pk,
                "code": e.code,
                "name": e.name,
                "region_note": e.region_note or "",
                "is_enabled": bool(e.is_enabled),
            }
            for e in entities
        ],
        "total_profiles": len(profiles),
        "insured_count": sum(
            1 for p in profiles if p.status == PayrollSocialSecurityProfile.Status.INSURED
        ),
        "pending_add_count": sum(
            1 for p in profiles if p.status == PayrollSocialSecurityProfile.Status.PENDING_ADD
        ),
        "pending_remove_count": sum(
            1 for p in profiles if p.status == PayrollSocialSecurityProfile.Status.PENDING_REMOVE
        ),
        "deferred_count": sum(
            1 for p in profiles if p.status == PayrollSocialSecurityProfile.Status.DEFERRED
        ),
        "stopped_count": sum(
            1 for p in profiles if p.status == PayrollSocialSecurityProfile.Status.STOPPED
        ),
        "exception_count": sum(
            1 for p in profiles if p.status == PayrollSocialSecurityProfile.Status.EXCEPTION
        ),
        "first_half_pending_count": sum(
            1
            for t in tasks
            if t.batch_round == PayrollSocialChangeTask.BatchRound.FIRST_HALF
            and t.status
            in {PayrollSocialChangeTask.Status.PENDING, PayrollSocialChangeTask.Status.SUBMITTED}
        ),
        "second_half_pending_count": sum(
            1
            for t in tasks
            if t.batch_round == PayrollSocialChangeTask.BatchRound.SECOND_HALF_NEXT_MONTH
            and t.status
            in {PayrollSocialChangeTask.Status.PENDING, PayrollSocialChangeTask.Status.SUBMITTED}
        ),
        "remove_pending_count": sum(
            1
            for t in tasks
            if t.task_type == PayrollSocialChangeTask.TaskType.REMOVE
            and t.status
            in {PayrollSocialChangeTask.Status.PENDING, PayrollSocialChangeTask.Status.SUBMITTED}
        ),
        "completed_task_count": sum(
            1 for t in tasks if t.status == PayrollSocialChangeTask.Status.SUCCEEDED
        ),
        "failed_task_count": sum(
            1 for t in tasks if t.status == PayrollSocialChangeTask.Status.FAILED
        ),
        "stop_reminder_working_day": stop_day,
        "stop_reminder_due_count": stop_due_count,
        "calendar_ready": calendar_ready,
        "calendar_error": calendar_error,
        "summary_person_count": ledger["summary_count"],
        "personal_total": ledger["personal_total"],
        "company_total": ledger["company_total"],
        "backpay_row_count": backpay_cnt,
        "tax_receipt_count": ledger["tax_receipt_count"],
        "tax_receipt_total": ledger["tax_receipt_total"],
        "detail_total": ledger["detail_grand_total"],
        "tax_receipt_diff": ledger["tax_receipt_diff"],
        "open_alert_count": ledger["open_alert_count"],
        "overdue_company_expense_count": ledger["overdue_expense_count"],
        "overdue_company_expense_total": ledger["overdue_expense_total"],
    }


# ---------------------------------------------------------------------------
# 5. 受控 CSV 导出 + 二期只读服务接口
# ---------------------------------------------------------------------------


def export_social_monthly_ledger_csv(
    actor, *, fee_month: str, entity_id: int | None = None, reason: str = ""
) -> dict:
    user = require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    ledger = get_social_payments_ledger(user, fee_month=fee_month, entity_id=entity_id)
    headers = [
        "费款所属月",
        "发薪/参保主体",
        "员工编号",
        "姓名",
        "身份证号（脱敏）",
        "个人养老(元)",
        "个人医疗含大额(元)",
        "个人失业(元)",
        "个人扣款合计(元)",
        "公司承担五险合计(元)",
        "含补缴",
        "公司承担离职逾期",
        "对账状态",
        "明细行数",
    ]
    rows = [
        [
            s["fee_month"],
            s["payroll_entity_name"],
            s["employee_no"],
            s["person_name"],
            s["id_number_masked"],
            s["personal_pension"],
            s["personal_medical"],
            s["personal_unemployment"],
            s["personal_total"],
            s["company_total"],
            "是" if s["has_backpay"] else "否",
            "是（不向员工追缴）" if s["is_company_borne_overdue"] else "否",
            s["reconciliation_status_label"],
            s["detail_row_count"],
        ]
        for s in ledger["summaries"]
    ]
    content_csv, sha = _build_csv(headers, rows)
    filename = f"social-security-ledger-{ledger['fee_month']}.csv"
    log = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_social.ledger_exported",
        object_type="payroll_social_ledger_export",
        object_id=ledger["fee_month"],
        reason=(reason or "").strip() or f"导出 {ledger['fee_month']} 按人五险权威月度台账",
        export_sha256=sha,
        detail={
            "filename": filename,
            "fee_month": ledger["fee_month"],
            "entity_id": entity_id,
            "row_count": len(rows),
        },
        public_action="payroll_social.ledger_exported",
        public_object_type="payroll_social_security",
        public_after={
            "fee_month": ledger["fee_month"],
            "entity_id": entity_id,
            "row_count": len(rows),
            "export_sha256": sha,
        },
    )
    return {
        "filename": filename,
        "content_csv": content_csv,
        "row_count": len(rows),
        "export_sha256": sha,
        "audit_log_id": log.pk,
    }


def export_social_overdue_expenses_csv(
    actor, *, fee_month: str, entity_id: int | None = None, reason: str = ""
) -> dict:
    user = require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    ledger = get_social_payments_ledger(user, fee_month=fee_month, entity_id=entity_id)
    headers = [
        "费款所属月",
        "参保主体",
        "来源类型",
        "员工编号",
        "姓名",
        "离职最后工作日",
        "个人部分转公司承担(元)",
        "单位部分(元)",
        "公司承担总费用(元)",
        "说明",
    ]
    rows = [
        [
            o["fee_month"],
            o["payroll_entity_name"],
            o["source_type_label"],
            o["employee_no"],
            o["person_name"],
            o["resignation_last_working_date"] or "",
            o["personal_amount"],
            o["company_amount"],
            o["total_amount"],
            o["reason_note"],
        ]
        for o in ledger["overdue_expenses"]
    ]
    content_csv, sha = _build_csv(headers, rows)
    filename = f"social-security-overdue-company-expense-{ledger['fee_month']}.csv"
    log = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_social.overdue_expenses_exported",
        object_type="payroll_social_overdue_export",
        object_id=ledger["fee_month"],
        reason=(reason or "").strip() or f"导出 {ledger['fee_month']} 公司承担离职逾期社保费用台账",
        export_sha256=sha,
        detail={
            "filename": filename,
            "fee_month": ledger["fee_month"],
            "entity_id": entity_id,
            "row_count": len(rows),
        },
        public_action="payroll_social.overdue_expenses_exported",
        public_object_type="payroll_social_security",
        public_after={
            "fee_month": ledger["fee_month"],
            "entity_id": entity_id,
            "row_count": len(rows),
            "export_sha256": sha,
        },
    )
    return {
        "filename": filename,
        "content_csv": content_csv,
        "row_count": len(rows),
        "export_sha256": sha,
        "audit_log_id": log.pk,
    }


def get_social_export_replay(actor, audit_log_id: int) -> dict:
    """CLI 幂等回放：绝不回放 CSV 明文，仅返回审计摘要与 SHA256。"""
    require_payroll_permission(actor, PERM_VIEW_SOCIAL_SECURITY)
    log = get_object_or_404(
        PayrollSensitiveAuditLog,
        pk=audit_log_id,
        action__in=(
            "payroll_social.tasks_exported",
            "payroll_social.ledger_exported",
            "payroll_social.overdue_expenses_exported",
        ),
    )
    d = log.detail_json if isinstance(log.detail_json, dict) else {}
    if d.get("include_plaintext_id") and not has_payroll_permission(actor, PERM_EXPORT_SENSITIVE):
        raise PermissionDenied("回放敏感明文导出审计记录需要独立敏感导出权限")
    return {
        "filename": str(d.get("filename") or ""),
        "content_csv": "",
        "row_count": int(d.get("row_count") or 0),
        "export_sha256": log.export_sha256 or "",
        "audit_log_id": log.pk,
    }


def read_social_security_monthly_ledger(
    *, fee_month: str, entity_id: int | None = None, person_ids: list[int] | None = None
) -> list[dict]:
    """供薪资二期月度算薪只读调用的权威五险扣款接口（自动排除公司承担离职逾期记录）。"""
    month_start, _, _ = _month_bounds(fee_month)
    qs = PayrollSocialMonthlySummary.objects.filter(
        fee_month=month_start,
        is_company_borne_overdue=False,
        person_id__isnull=False,
    ).select_related("payroll_entity")
    if entity_id:
        qs = qs.filter(payroll_entity_id=entity_id)
    if person_ids is not None:
        if not person_ids:
            return []
        qs = qs.filter(person_id__in=person_ids)
    return [_serialize_summary(row) for row in qs.order_by("person_id", "id")]


@sensitive_variables()
def confirmed_social_security_release(*, month: date) -> dict | None:
    """将一期已对账无未决异常的五险实缴台账发布为二期 58 列月薪与备资预估的原生只读供数。"""
    from .salary_source_details import social_fee_month

    if type(month) is not date or month.day != 1:
        raise ValueError("五险供数须使用工资归属月首日")
    period = month.strftime("%Y-%m")
    close_cfg = getattr(settings, "PAYROLL_CLOSE_CONFIG", {})
    periods_cfg = close_cfg.get("periods", {}) if isinstance(close_cfg, dict) else {}
    period_cfg = periods_cfg.get(period, {}) if isinstance(periods_cfg, dict) else {}
    if isinstance(period_cfg, dict) and "social_fee_month" in period_cfg:
        mapping_ref = str(period_cfg.get("social_mapping_ref") or "configured-social-fee-month")
        fee_date = social_fee_month(month, period_cfg["social_fee_month"], mapping_ref)
    else:
        fee_date = month
        mapping_ref = "erp-social-same-month"
    fee_period = fee_date.strftime("%Y-%m")

    batch_ids = sorted(
        int(pk)
        for pk in set(
            PayrollSocialImportBatch.objects.filter(
                Q(default_month=fee_date)
                | Q(details__fee_month=fee_date)
                | Q(tax_receipts__fee_month=fee_date)
            ).values_list("pk", flat=True)
        )
    )
    has_summaries = PayrollSocialMonthlySummary.objects.filter(fee_month=fee_date).exists()
    if not batch_ids and not has_summaries:
        return None

    if PayrollSocialReconciliationAlert.objects.filter(
        fee_month=fee_date, is_resolved=False
    ).exists():
        return {"state": "NOT_PUBLISHED"}

    unlinked_digests = set(
        PayrollSocialPaymentDetail.objects.filter(fee_month=fee_date, person_id__isnull=True)
        .exclude(id_number_digest="")
        .values_list("id_number_digest", flat=True)
    )
    if (
        unlinked_digests
        and PayrollPersonIdentity.objects.filter(id_number_digest__in=unlinked_digests).exists()
    ):
        return {"state": "NOT_PUBLISHED"}

    receipt_totals = dict(
        PayrollSocialTaxReceipt.objects.filter(fee_month=fee_date)
        .values("payroll_entity_id")
        .annotate(total=Sum("paid_amount"))
        .values_list("payroll_entity_id", "total")
    )
    if receipt_totals:
        summary_totals = dict(
            PayrollSocialMonthlySummary.objects.filter(
                fee_month=fee_date, payroll_entity_id__in=receipt_totals
            )
            .values("payroll_entity_id")
            .annotate(total=Sum(F("personal_total") + F("company_total")))
            .values_list("payroll_entity_id", "total")
        )
        if any(
            _quantize_money(summary_totals.get(eid) or Decimal("0.00"))
            != _quantize_money(paid or Decimal("0.00"))
            for eid, paid in receipt_totals.items()
        ):
            return {"state": "NOT_PUBLISHED"}

    insured_pairs = set(
        PayrollSocialSecurityProfile.objects.filter(
            payroll_entity__is_enabled=True,
            status=PayrollSocialSecurityProfile.Status.INSURED,
        )
        .filter(Q(start_month__isnull=True) | Q(start_month__lte=fee_date))
        .filter(Q(stop_month__isnull=True) | Q(stop_month__gt=fee_date))
        .values_list("payroll_entity_id", "person_id")
    )
    if insured_pairs:
        covered_pairs = set(
            PayrollSocialMonthlySummary.objects.filter(
                fee_month=fee_date, person_id__isnull=False
            ).values_list("payroll_entity_id", "person_id")
        )
        missing_pairs = insured_pairs - covered_pairs
        if missing_pairs:
            resolved_missing = {
                (eid, int(key.split(":", 1)[1]))
                for eid, key in PayrollSocialReconciliationAlert.objects.filter(
                    fee_month=fee_date,
                    alert_kind=PayrollSocialReconciliationAlert.AlertKind.INSURED_MISSING_PAYMENT,
                    is_resolved=True,
                    alert_key__startswith="missing:",
                ).values_list("payroll_entity_id", "alert_key")
                if key.split(":", 1)[1].isdigit()
            }
            if missing_pairs - resolved_missing:
                return {"state": "NOT_PUBLISHED"}

    if not has_summaries and not receipt_totals:
        return None

    ledger_rows = read_social_security_monthly_ledger(fee_month=fee_period)
    summary_digests = dict(
        PayrollSocialMonthlySummary.objects.filter(
            pk__in=[r["id"] for r in ledger_rows]
        ).values_list("pk", "id_number_digest")
    )
    details_by_key: dict[tuple[int, str], list[PayrollSocialPaymentDetail]] = defaultdict(list)
    if summary_digests:
        for d in PayrollSocialPaymentDetail.objects.filter(
            fee_month=fee_date, id_number_digest__in=set(summary_digests.values())
        ).order_by("id"):
            details_by_key[d.payroll_entity_id, d.id_number_digest].append(d)

    totals_by_pid: dict[int, dict[str, Decimal]] = defaultdict(
        lambda: {
            "AW": Decimal("0.00"),
            "AX": Decimal("0.00"),
            "AY": Decimal("0.00"),
            "employer_social": Decimal("0.00"),
        }
    )
    details_by_pid: dict[int, list[dict]] = defaultdict(list)
    for r in ledger_rows:
        pid = int(r["person_id"])
        totals_by_pid[pid]["AW"] += Decimal(r["personal_pension"])
        totals_by_pid[pid]["AX"] += Decimal(r["personal_medical"])
        totals_by_pid[pid]["AY"] += Decimal(r["personal_unemployment"])
        totals_by_pid[pid]["employer_social"] += Decimal(r["company_total"])
        digest = summary_digests.get(r["id"], "")
        matched_details = details_by_key.get((r["payroll_entity_id"], digest), [])
        if matched_details:
            for d in matched_details:
                is_personal = d.payer_side == PayrollSocialPaymentDetail.PayerSide.PERSONAL
                aw = (
                    d.payable_amount
                    if is_personal
                    and d.insurance_type == PayrollSocialPaymentDetail.InsuranceType.PENSION
                    else Decimal("0.00")
                )
                ax = (
                    d.payable_amount
                    if is_personal
                    and d.insurance_type
                    in {
                        PayrollSocialPaymentDetail.InsuranceType.MEDICAL,
                        PayrollSocialPaymentDetail.InsuranceType.LARGE_MEDICAL,
                    }
                    else Decimal("0.00")
                )
                ay = (
                    d.payable_amount
                    if is_personal
                    and d.insurance_type == PayrollSocialPaymentDetail.InsuranceType.UNEMPLOYMENT
                    else Decimal("0.00")
                )
                emp = (
                    d.payable_amount
                    if d.payer_side == PayrollSocialPaymentDetail.PayerSide.COMPANY
                    else Decimal("0.00")
                )
                details_by_pid[pid].append(
                    {
                        "detail_id": f"ss-dtl:{d.dedup_hash}",
                        "AW": _money_str(aw),
                        "AX": _money_str(ax),
                        "AY": _money_str(ay),
                        "employer_social": _money_str(emp),
                    }
                )
        elif any(
            Decimal(r[k]) > 0
            for k in (
                "personal_pension",
                "personal_medical",
                "personal_unemployment",
                "company_total",
            )
        ):
            details_by_pid[pid].append(
                {
                    "detail_id": f"ss-sum:{r['id']}",
                    "AW": r["personal_pension"],
                    "AX": r["personal_medical"],
                    "AY": r["personal_unemployment"],
                    "employer_social": r["company_total"],
                }
            )

    rows = {
        pid: {
            "AW": _money_str(vals["AW"]),
            "AX": _money_str(vals["AX"]),
            "AY": _money_str(vals["AY"]),
            "employer_social": _money_str(vals["employer_social"]),
            "payment_details": details_by_pid[pid],
        }
        for pid, vals in sorted(totals_by_pid.items())
    }
    digest_payload = {
        "salary_month": period,
        "fee_month": fee_period,
        "mapping_ref": mapping_ref,
        "batch_ids": batch_ids,
        "rows": {str(pid): row for pid, row in rows.items()},
    }
    source_digest = hashlib.sha256(
        json.dumps(digest_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    version = int(max(batch_ids, default=1))
    return {
        "state": "CONFIRMED",
        "source_ref": f"erp-social:{fee_period}:{source_digest[:12]}",
        "version": version,
        "salary_month": period,
        "fee_month": fee_period,
        "mapping_ref": mapping_ref,
        "source_digest": source_digest,
        "native_complete": True,
        "rows": rows,
    }


def record_payroll_overdue_social_expense(
    actor,
    *,
    payroll_entity_id: int,
    fee_month: str,
    person_id: int,
    personal_amount: Decimal,
    company_amount: Decimal = Decimal("0.00"),
    reason_note: str = "",
) -> dict:
    """供薪资二期月度算薪在「离职无薪资可扣 / 实发将成负值」时写入公司承担逾期社保台账。

    采用 source_type=PAYROLL_NEGATIVE_GUARD 隔离，重跑五险实缴对账引擎时绝不会被覆盖或误删。
    """
    user = require_payroll_permission(actor, PERM_MANAGE_SOCIAL_SECURITY)
    entity = get_object_or_404(PayrollEntity, pk=payroll_entity_id)
    person = get_object_or_404(Person, pk=person_id)
    month_start, _, month_label = _month_bounds(fee_month)
    try:
        p_amt = _quantize_money(Decimal(str(personal_amount)))
        c_amt = _quantize_money(Decimal(str(company_amount)))
    except (InvalidOperation, TypeError, ValueError):
        raise HttpError(422, "个人部分与单位部分金额格式无效") from None
    if p_amt < Decimal("0.00") or c_amt < Decimal("0.00"):
        raise HttpError(422, "个人与单位金额均不可为负数")
    total_amt = _quantize_money(p_amt + c_amt)
    if total_amt <= Decimal("0.00"):
        raise HttpError(422, "公司承担逾期社保费用合计必须大于 0")

    raw_resign_date = _latest_resignation_dates({person.pk}).get(person.pk)
    hire_anchor = person.hire_date or person.probation_start_date
    resign_date = (
        None
        if raw_resign_date is not None and hire_anchor is not None and raw_resign_date < hire_anchor
        else raw_resign_date
    )
    note_clean = (reason_note or "").strip()[:500] or (
        f"月度算薪防负值保护：{month_label} 个人部分无法从薪资扣减，转入公司承担逾期社保台账"
    )

    with transaction.atomic():
        _acquire_advisory_xact_lock(f"reconcile:{entity.pk}:{month_label}")
        obj, _ = PayrollSocialOverdueCompanyExpense.objects.update_or_create(
            payroll_entity=entity,
            fee_month=month_start,
            person=person,
            defaults={
                "source_type": PayrollSocialOverdueCompanyExpense.SourceType.PAYROLL_NEGATIVE_GUARD,
                "employee_no_snapshot": person.employee_no or "",
                "person_name_snapshot": person.name or "",
                "resignation_last_working_date": resign_date,
                "personal_amount": p_amt,
                "company_amount": c_amt,
                "total_amount": total_amt,
                "reason_note": note_clean,
                "updated_by": user,
            },
        )
        PayrollSocialMonthlySummary.objects.filter(
            payroll_entity=entity,
            fee_month=month_start,
            person=person,
        ).update(is_company_borne_overdue=True, updated_at=timezone.now())
        from .monthly_adjustments import withdraw_social_fee_month_calculated_drafts

        withdraw_social_fee_month_calculated_drafts([month_start])
        record_payroll_sensitive_audit(
            actor=user,
            action="payroll_social.overdue_expense_recorded",
            object_type="payroll_social_overdue_company_expense",
            object_id=obj.pk,
            person_id=person.pk,
            reason=note_clean,
            detail={
                "entity_id": entity.pk,
                "fee_month": month_label,
                "source_type": obj.source_type,
                "personal_amount": _money_str(p_amt),
                "company_amount": _money_str(c_amt),
                "total_amount": _money_str(total_amt),
            },
            public_action="payroll_social.overdue_expense_recorded",
            public_object_type="payroll_social_security",
            public_after={
                "entity_id": entity.pk,
                "fee_month": month_label,
                "person_id": person.pk,
                "source_type": obj.source_type,
            },
        )
    obj.payroll_entity = entity
    return _serialize_overdue_expense(obj)
