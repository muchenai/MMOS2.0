"""薪资体系一期闭环五：财务提成导入、PM 历史亏损台账与 Offer 保底就高核算。

严格遵循《MMOS 2.16.0 薪资体系一期五大基础闭环开发交付文档》第 8、9、10、11、12、13 节：
- 财务提成汇总表 1:1 对齐《开票_含利润》「汇总」工作表（员工编号、姓名、类别、求和项:提成、备注）；
- PM 历史亏损台账仅作独立结转留痕与对账提醒，绝不对财务导入的净提成做二次重复扣减；
- PM Offer 保底折算严格依赖企业工作日历（fail-closed，缺失直接 422 阻断，严禁静默猜 22 天）；
- 「有正提成经理样本池」仅含 `person_category == MANAGER` 且 `finance_commission > 0` 的人员，
  明确剔除助理、质检及财务提成 = 0 的纯保底直发经理；
- 所有金额变更与导出统一写入 `PayrollSensitiveAuditLog`，公共 `BusinessOperation` 严禁含明文金额。
"""

from __future__ import annotations

import calendar
import contextlib
import csv
import hashlib
import io
import math
import re
import xml.etree.ElementTree as ET
import zlib
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from zipfile import BadZipFile

from django.db import connection, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from modules.hr.models import Person, Resignation
from modules.iam.services import user_display_names
from modules.organization.services import company_calendar_projection, sole_calendar_company_id

from ..models import (
    PayrollCommissionBatch,
    PayrollCommissionFinalResult,
    PayrollCommissionImportRow,
    PayrollPersonProfile,
    PayrollPmLossMonthlyEntry,
    PayrollPmLossOpeningBatch,
    PayrollProfileVersion,
    PayrollSensitiveAuditLog,
)
from .payroll_access import (
    PERM_MANAGE_COMMISSION_LEDGERS,
    PERM_VIEW_COMMISSION_LEDGERS,
    can_manage_commission_ledgers,
    has_payroll_permission,
    require_any_payroll_permission,
    require_payroll_permission,
)
from .payroll_audit import SHANGHAI, record_payroll_sensitive_audit

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
TWO_PLACES = Decimal("0.01")
MAX_MONEY_AMOUNT = Decimal("9999999999.99")
COMMISSION_CALC_LOCK_NAMESPACE = 88515

CATEGORY_LABELS = {
    PayrollCommissionImportRow.PersonCategory.MANAGER: "经理",
    PayrollCommissionImportRow.PersonCategory.ASSISTANT: "助理",
    PayrollCommissionImportRow.PersonCategory.QA: "质检",
}

HIT_SOURCE_LABELS = {
    PayrollCommissionFinalResult.HitSource.FINANCE_COMMISSION: "取财务提成",
    PayrollCommissionFinalResult.HitSource.OFFER_GUARANTEE: "取Offer保底",
    PayrollCommissionFinalResult.HitSource.GUARANTEE_NO_PROJECT: "未带项目直发保底",
}

LOSS_SOURCE_LABELS = {
    PayrollPmLossMonthlyEntry.SourceType.OPENING_IMPORT: "期初批量导入",
    PayrollPmLossMonthlyEntry.SourceType.MANUAL: "月度手工登记",
}

CATEGORY_ALIASES = {
    "经理": PayrollCommissionImportRow.PersonCategory.MANAGER,
    "项目经理": PayrollCommissionImportRow.PersonCategory.MANAGER,
    "带教经理": PayrollCommissionImportRow.PersonCategory.MANAGER,
    "中级经理": PayrollCommissionImportRow.PersonCategory.MANAGER,
    "高级经理": PayrollCommissionImportRow.PersonCategory.MANAGER,
    "pm": PayrollCommissionImportRow.PersonCategory.MANAGER,
    "manager": PayrollCommissionImportRow.PersonCategory.MANAGER,
    "助理": PayrollCommissionImportRow.PersonCategory.ASSISTANT,
    "项目助理": PayrollCommissionImportRow.PersonCategory.ASSISTANT,
    "pa": PayrollCommissionImportRow.PersonCategory.ASSISTANT,
    "assistant": PayrollCommissionImportRow.PersonCategory.ASSISTANT,
    "质检": PayrollCommissionImportRow.PersonCategory.QA,
    "质检员": PayrollCommissionImportRow.PersonCategory.QA,
    "qa": PayrollCommissionImportRow.PersonCategory.QA,
}

SUMMARY_ROW_MARKERS = {"总计", "合计", "汇总", "grand total", "total"}
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _month_bounds(month_str: str | None) -> tuple[date, date, str]:
    if not month_str:
        today = timezone.localtime(timezone.now(), SHANGHAI).date()
        first = date(today.year, today.month, 1)
    else:
        clean = (month_str or "").strip()
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", clean):
            raise HttpError(422, "归属月份格式必须为 YYYY-MM")
        year, mon = int(clean[:4]), int(clean[5:7])
        if mon < 1 or mon > 12:
            raise HttpError(422, "归属月份不在有效范围（01-12）")
        first = date(year, mon, 1)
    last_day = calendar.monthrange(first.year, first.month)[1]
    return first, date(first.year, first.month, last_day), f"{first.year:04d}-{first.month:02d}"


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


def _resolve_user_name(user_id: int | None, user_names: dict[int, str] | None = None) -> str:
    if not user_id:
        return ""
    if user_names is not None and user_id in user_names:
        return user_names[user_id]
    return user_display_names([user_id]).get(user_id, "")


def _cell_to_exact_text(value: object) -> str:
    """严格按文本读取员工编号/姓名，防止 Excel 浮点或科学计数法精度截断。"""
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


def _parse_raw_decimal_cell(value: object) -> Decimal | None:
    """解析单元格原始 Decimal（不提前舍入，便于先判负再量化）。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return Decimal(str(value))
    raw = str(value).strip()
    if not raw:
        return None
    cleaned = raw.replace(",", "").replace("，", "").replace("¥", "").replace("￥", "").strip()
    if not cleaned:
        return None
    try:
        dec = Decimal(cleaned)
    except InvalidOperation:
        return None
    return dec if dec.is_finite() else None


def _parse_decimal_cell(value: object) -> Decimal | None:
    dec = _parse_raw_decimal_cell(value)
    return _quantize_money(dec) if dec is not None else None


def _normalize_header(text: str) -> str:
    return re.sub(r"[\s:：()（）/\-_]+", "", (text or "").strip().lower())


def _find_col(headers: list[str], candidates: tuple[str, ...]) -> int | None:
    normalized = [_normalize_header(h) for h in headers]
    norm_candidates = [_normalize_header(c) for c in candidates]
    # 精确匹配优先
    for cand in norm_candidates:
        for idx, hdr in enumerate(normalized):
            if hdr == cand:
                return idx
    # 包含匹配兜底
    for cand in norm_candidates:
        for idx, hdr in enumerate(normalized):
            if cand and cand in hdr:
                return idx
    return None


def _safe_csv_cell(value: object) -> str:
    text = "" if value is None else str(value)
    if text and text[0] in _FORMULA_PREFIXES:
        return f"'{text}"
    return text


def _build_csv_with_bom(headers: list[str], rows: list[list[object]]) -> tuple[str, str]:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([_safe_csv_cell(h) for h in headers])
    for row in rows:
        writer.writerow([_safe_csv_cell(cell) for cell in row])
    content = "\ufeff" + buf.getvalue()
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return content, digest


def _parse_spreadsheet_with_sheet(
    filename: str,
    raw_bytes: bytes,
    *,
    preferred_sheet_name: str | None = None,
    header_keywords: tuple[str, ...] = ("员工编号", "姓名"),
) -> tuple[str, list[str], list[tuple[int, list[object]]]]:
    if not raw_bytes:
        raise HttpError(422, "上传文件为空，请检查后重新上传")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise HttpError(422, "上传文件超过 10MB 限制，请拆分后上传")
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
            all_rows = [list(r) for r in csv.reader(io.StringIO(text))]
        except (csv.Error, ValueError):
            raise HttpError(422, "CSV 文件格式无效或已损坏，请检查引号/换行后重新上传") from None
        sheet_name = "CSV"
    elif lower.endswith(".xlsx"):
        wb = None
        try:
            wb = load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
            if not wb.sheetnames:
                raise HttpError(422, "Excel 工作簿不包含有效工作表")
            ws = None
            if preferred_sheet_name:
                for name in wb.sheetnames:
                    if name.strip() == preferred_sheet_name:
                        ws = wb[name]
                        break
            if ws is None:
                ws = wb[wb.sheetnames[0]]
            sheet_name = ws.title
            all_rows = [list(r) for r in ws.iter_rows(values_only=True)]
        except HttpError:
            raise
        except (
            BadZipFile,
            InvalidFileException,
            OSError,
            KeyError,
            ValueError,
            ET.ParseError,
            zlib.error,
            EOFError,
        ):
            raise HttpError(
                422, "Excel 文件已损坏或格式无效，请确认是有效的 .xlsx 文件后重试"
            ) from None
        finally:
            if wb is not None:
                with contextlib.suppress(Exception):
                    wb.close()
    else:
        raise HttpError(422, "仅支持上传 .xlsx 或 .csv 格式的表格文件")

    non_empty_indices = [
        idx for idx, row in enumerate(all_rows) if any(_cell_to_exact_text(c) for c in row)
    ]
    if not non_empty_indices:
        raise HttpError(422, "上传表格不包含任何有效数据行")

    header_idx = non_empty_indices[0]
    norm_keys = [_normalize_header(k) for k in header_keywords]
    for idx in non_empty_indices[:10]:
        row_norms = [_normalize_header(_cell_to_exact_text(c)) for c in all_rows[idx]]
        if all(any(nk in cell for cell in row_norms) for nk in norm_keys):
            header_idx = idx
            break

    headers = [_cell_to_exact_text(c) for c in all_rows[header_idx]]
    data_rows: list[tuple[int, list[object]]] = []
    for row_num, row in enumerate(all_rows[header_idx + 1 :], start=header_idx + 2):
        if any(_cell_to_exact_text(c) for c in row):
            data_rows.append((row_num, row))
    return sheet_name, headers, data_rows


def _latest_pm_unsettled_loss_map(person_ids: set[int], month_start: date) -> dict[int, Decimal]:
    """查询每位 PM 截至目标月（month <= month_start）最新一期期末未抵扣亏损余额。"""
    if not person_ids:
        return {}
    entries = (
        PayrollPmLossMonthlyEntry.objects.filter(person_id__in=person_ids, month__lte=month_start)
        .order_by("person_id", "-month")
        .only("person_id", "month", "ending_balance")
    )
    latest: dict[int, Decimal] = {}
    for entry in entries:
        if entry.person_id not in latest:
            latest[entry.person_id] = _quantize_money(entry.ending_balance)
    return latest


def _people_by_employee_no() -> dict[str, list[Person]]:
    mapping: dict[str, list[Person]] = {}
    for person in Person.objects.only("person_id", "employee_no", "name", "employment_status"):
        emp_no = (person.employee_no or "").strip()
        if not emp_no:
            continue
        mapping.setdefault(emp_no, []).append(person)
    return mapping


def _serialize_batch(
    batch: PayrollCommissionBatch, *, user_names: dict[int, str] | None = None
) -> dict:
    return {
        "id": batch.pk,
        "month": f"{batch.month.year:04d}-{batch.month.month:02d}",
        "batch_version": batch.batch_version,
        "status": batch.status,
        "source_filename": batch.source_filename or "",
        "source_sha256": batch.source_sha256 or "",
        "row_count": batch.row_count,
        "total_commission": _money_str(batch.total_commission),
        "loss_alert_count": batch.loss_alert_count,
        "note": batch.note or "",
        "imported_by_name": _resolve_user_name(batch.imported_by_id, user_names),
        "created_at": _iso_dt(batch.created_at) or "",
    }


def _serialize_import_row(
    row: PayrollCommissionImportRow, *, user_names: dict[int, str] | None = None
) -> dict:
    return {
        "id": row.pk,
        "batch_id": row.batch_id,
        "month": f"{row.batch.month.year:04d}-{row.batch.month.month:02d}",
        "person_id": row.person_id,
        "employee_no": row.employee_no_snapshot or (row.person.employee_no or ""),
        "person_name": row.person_name_snapshot or (row.person.name or ""),
        "person_category": row.person_category,
        "person_category_label": CATEGORY_LABELS.get(row.person_category, row.person_category),
        "finance_commission": _money_str(row.finance_commission),
        "has_unsettled_loss_alert": bool(row.has_unsettled_loss_alert),
        "unsettled_loss_snapshot": _money_str(row.unsettled_loss_snapshot),
        "loss_alert_acknowledged": bool(row.loss_alert_acknowledged),
        "loss_alert_ack_note": row.loss_alert_ack_note or "",
        "loss_alert_ack_by_name": _resolve_user_name(row.loss_alert_ack_by_id, user_names),
        "loss_alert_ack_at": _iso_dt(row.loss_alert_ack_at),
        "remarks": row.remarks or "",
        "source_row_no": row.source_row_no,
        "updated_at": _iso_dt(row.updated_at) or "",
    }


def _serialize_final_result(
    row: PayrollCommissionFinalResult,
    import_row_map: dict[tuple[int, str], PayrollCommissionImportRow],
) -> dict:
    imp = import_row_map.get((row.person_id, row.person_category))
    return {
        "id": row.pk,
        "month": f"{row.month.year:04d}-{row.month.month:02d}",
        "batch_id": row.batch_id,
        "person_id": row.person_id,
        "employee_no": row.employee_no_snapshot or (row.person.employee_no or ""),
        "person_name": row.person_name_snapshot or (row.person.name or ""),
        "person_category": row.person_category,
        "person_category_label": CATEGORY_LABELS.get(row.person_category, row.person_category),
        "finance_commission": _money_str(row.finance_commission),
        "offer_monthly_guarantee": (
            _money_str(row.offer_monthly_guarantee)
            if row.offer_monthly_guarantee is not None
            else None
        ),
        "offer_guarantee_until": (
            row.offer_guarantee_until.isoformat() if row.offer_guarantee_until else None
        ),
        "month_working_days": row.month_working_days,
        "guarantee_working_days": row.guarantee_working_days,
        "prorated_guarantee": _money_str(row.prorated_guarantee),
        "hit_source": row.hit_source,
        "hit_source_label": HIT_SOURCE_LABELS.get(row.hit_source, row.hit_source),
        "final_commission": _money_str(row.final_commission),
        "has_unsettled_loss_alert": bool(row.has_unsettled_loss_alert),
        "unsettled_loss_balance": _money_str(row.unsettled_loss_balance),
        "loss_alert_acknowledged": bool(imp.loss_alert_acknowledged) if imp else False,
        "loss_alert_ack_note": (imp.loss_alert_ack_note or "") if imp else "",
        "import_row_id": imp.pk if imp else None,
        "remarks": row.remarks or ((imp.remarks or "") if imp else ""),
        "calculated_at": _iso_dt(row.calculated_at) or "",
    }


def _serialize_loss_opening_batch(
    batch: PayrollPmLossOpeningBatch, *, user_names: dict[int, str] | None = None
) -> dict:
    return {
        "id": batch.pk,
        "month": f"{batch.month.year:04d}-{batch.month.month:02d}",
        "source_filename": batch.source_filename or "",
        "source_sha256": batch.source_sha256 or "",
        "row_count": batch.row_count,
        "total_opening_balance": _money_str(batch.total_opening_balance),
        "note": batch.note or "",
        "imported_by_name": _resolve_user_name(batch.imported_by_id, user_names),
        "created_at": _iso_dt(batch.created_at) or "",
    }


def _serialize_loss_entry(
    entry: PayrollPmLossMonthlyEntry, *, user_names: dict[int, str] | None = None
) -> dict:
    return {
        "id": entry.pk,
        "person_id": entry.person_id,
        "employee_no": entry.person.employee_no or "",
        "person_name": entry.person.name or "",
        "month": f"{entry.month.year:04d}-{entry.month.month:02d}",
        "opening_balance": _money_str(entry.opening_balance),
        "new_loss_amount": _money_str(entry.new_loss_amount),
        "offset_amount": _money_str(entry.offset_amount),
        "ending_balance": _money_str(entry.ending_balance),
        "basis_note": entry.basis_note or "",
        "source_type": entry.source_type,
        "source_type_label": LOSS_SOURCE_LABELS.get(entry.source_type, entry.source_type),
        "opening_batch_id": entry.opening_batch_id,
        "version": entry.version,
        "updated_by_name": _resolve_user_name(entry.updated_by_id, user_names),
        "updated_at": _iso_dt(entry.updated_at) or "",
    }


# ---------------------------------------------------------------------------
# 1. 财务提成表解析、预览、确认入库与行维护
# ---------------------------------------------------------------------------


def _validate_commission_upload(month_start: date, filename: str, raw_bytes: bytes) -> dict:
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    sheet_name, headers, data_rows = _parse_spreadsheet_with_sheet(
        filename,
        raw_bytes,
        preferred_sheet_name="汇总",
        header_keywords=("员工编号", "姓名"),
    )

    emp_col = _find_col(headers, ("员工编号", "工号", "employee_no"))
    name_col = _find_col(headers, ("姓名", "员工姓名", "name"))
    cat_col = _find_col(headers, ("类别", "人员类别", "岗位类别", "角色类别", "category"))
    amt_col = _find_col(
        headers,
        ("求和项:提成", "求和项：提成", "财务提成金额", "财务提成", "提成金额", "提成", "项目提成"),
    )
    remarks_col = _find_col(
        headers, ("备注/手工调整说明", "手工调整说明", "备注", "说明", "remarks")
    )

    missing_cols: list[str] = []
    if emp_col is None:
        missing_cols.append("员工编号")
    if name_col is None:
        missing_cols.append("姓名")
    if cat_col is None:
        missing_cols.append("类别")
    if amt_col is None:
        missing_cols.append("求和项:提成 / 财务提成金额")
    if missing_cols:
        raise HttpError(
            422,
            f"工作表「{sheet_name}」缺少必需列：{'、'.join(missing_cols)}，请核对财务汇总表模板",
        )

    people_map = _people_by_employee_no()
    errors: list[dict] = []
    parsed_valid: list[dict] = []
    seen_keys: dict[tuple[int, str], int] = {}
    effective_total_rows = 0

    for row_no, cells in data_rows:
        emp_no = _cell_to_exact_text(cells[emp_col] if emp_col < len(cells) else None)
        person_name = _cell_to_exact_text(cells[name_col] if name_col < len(cells) else None)
        cat_raw = _cell_to_exact_text(cells[cat_col] if cat_col < len(cells) else None)
        amt_raw = cells[amt_col] if amt_col < len(cells) else None
        remarks = (
            _cell_to_exact_text(cells[remarks_col] if remarks_col < len(cells) else None)[:500]
            if remarks_col is not None
            else ""
        )

        # 跳过数据透视表末尾自动汇总行（首列/员工编号列或姓名列为“总计/合计”且无有效员工信息）
        first_non_empty = next(
            (_cell_to_exact_text(c) for c in cells if _cell_to_exact_text(c)), ""
        )
        if (emp_no.lower() in SUMMARY_ROW_MARKERS and not person_name) or (
            not emp_no
            and (
                person_name.lower() in SUMMARY_ROW_MARKERS
                or first_non_empty.lower() in SUMMARY_ROW_MARKERS
            )
        ):
            continue

        effective_total_rows += 1
        row_has_error = False

        if not emp_no:
            errors.append(
                {
                    "row_no": row_no,
                    "employee_no": "",
                    "person_name": person_name,
                    "field": "员工编号",
                    "message": "员工编号不能为空",
                }
            )
            row_has_error = True
            matched_person = None
        else:
            candidates = people_map.get(emp_no, [])
            if not candidates:
                errors.append(
                    {
                        "row_no": row_no,
                        "employee_no": emp_no,
                        "person_name": person_name,
                        "field": "员工编号",
                        "message": f"人员主库中不存在员工编号 {emp_no}",
                    }
                )
                row_has_error = True
                matched_person = None
            elif len(candidates) > 1:
                errors.append(
                    {
                        "row_no": row_no,
                        "employee_no": emp_no,
                        "person_name": person_name,
                        "field": "员工编号",
                        "message": f"人员主库存在多个重复员工编号 {emp_no}，请先修正主库",
                    }
                )
                row_has_error = True
                matched_person = None
            else:
                matched_person = candidates[0]

        if not person_name:
            errors.append(
                {
                    "row_no": row_no,
                    "employee_no": emp_no,
                    "person_name": "",
                    "field": "姓名",
                    "message": "姓名不能为空",
                }
            )
            row_has_error = True
        elif matched_person is not None:
            master_name = (matched_person.name or "").strip()
            if person_name != master_name:
                errors.append(
                    {
                        "row_no": row_no,
                        "employee_no": emp_no,
                        "person_name": person_name,
                        "field": "姓名",
                        "message": (
                            f"导入姓名「{person_name}」与人员主库姓名「{master_name}」不一致"
                        ),
                    }
                )
                row_has_error = True

        cat_key = CATEGORY_ALIASES.get(cat_raw.strip().lower())
        if not cat_key:
            errors.append(
                {
                    "row_no": row_no,
                    "employee_no": emp_no,
                    "person_name": person_name,
                    "field": "类别",
                    "message": (f"无法识别人员类别「{cat_raw or '空'}」，仅允许经理、助理、质检"),
                }
            )
            row_has_error = True

        raw_amount = _parse_raw_decimal_cell(amt_raw)
        amount: Decimal | None = None
        if raw_amount is None:
            errors.append(
                {
                    "row_no": row_no,
                    "employee_no": emp_no,
                    "person_name": person_name,
                    "field": "财务提成金额",
                    "message": f"提成金额格式无效：「{_cell_to_exact_text(amt_raw) or '空'}」",
                }
            )
            row_has_error = True
        elif raw_amount < Decimal("0"):
            errors.append(
                {
                    "row_no": row_no,
                    "employee_no": emp_no,
                    "person_name": person_name,
                    "field": "财务提成金额",
                    "message": "亏损请登记至 PM 历史亏损台账，财务提成表不允许负数",
                }
            )
            row_has_error = True
        else:
            quantized_amount = _quantize_money(raw_amount)
            if quantized_amount > MAX_MONEY_AMOUNT:
                errors.append(
                    {
                        "row_no": row_no,
                        "employee_no": emp_no,
                        "person_name": person_name,
                        "field": "财务提成金额",
                        "message": f"提成金额超出允许上限（{MAX_MONEY_AMOUNT}）",
                    }
                )
                row_has_error = True
            else:
                amount = quantized_amount

        if not row_has_error and matched_person is not None and cat_key and amount is not None:
            dup_key = (matched_person.pk, cat_key)
            if dup_key in seen_keys:
                errors.append(
                    {
                        "row_no": row_no,
                        "employee_no": emp_no,
                        "person_name": person_name,
                        "field": "员工编号+类别",
                        "message": (
                            f"同一员工同一类别（{CATEGORY_LABELS[cat_key]}）"
                            f"与第 {seen_keys[dup_key]} 行重复"
                        ),
                    }
                )
            else:
                seen_keys[dup_key] = row_no
                parsed_valid.append(
                    {
                        "row_no": row_no,
                        "person": matched_person,
                        "employee_no": emp_no,
                        "person_name": (matched_person.name or "").strip(),
                        "person_category": cat_key,
                        "finance_commission": amount,
                        "remarks": remarks,
                    }
                )

    if effective_total_rows == 0:
        raise HttpError(422, f"工作表「{sheet_name}」没有可导入的人员提成明细行")

    manager_ids = {
        item["person"].pk
        for item in parsed_valid
        if item["person_category"] == PayrollCommissionImportRow.PersonCategory.MANAGER
    }
    loss_map = _latest_pm_unsettled_loss_map(manager_ids, month_start)

    total_commission = Decimal("0.00")
    loss_alert_count = 0
    for item in parsed_valid:
        total_commission += item["finance_commission"]
        unsettled = loss_map.get(item["person"].pk, Decimal("0.00"))
        has_alert = (
            item["person_category"] == PayrollCommissionImportRow.PersonCategory.MANAGER
            and item["finance_commission"] > Decimal("0.00")
            and unsettled > Decimal("0.00")
        )
        item["has_unsettled_loss_alert"] = has_alert
        item["unsettled_loss_snapshot"] = unsettled if has_alert else Decimal("0.00")
        if has_alert:
            loss_alert_count += 1

    return {
        "sheet_name": sheet_name,
        "source_filename": (filename or "")[:255],
        "source_sha256": sha256,
        "total_rows": effective_total_rows,
        "valid_rows": parsed_valid,
        "errors": errors,
        "total_commission": _quantize_money(total_commission),
        "loss_alert_count": loss_alert_count,
    }


def preview_commission_import(actor, *, month: str, filename: str, raw_bytes: bytes) -> dict:
    require_payroll_permission(actor, PERM_MANAGE_COMMISSION_LEDGERS)
    month_start, _, month_label = _month_bounds(month)
    parsed = _validate_commission_upload(month_start, filename, raw_bytes)
    return {
        "month": month_label,
        "sheet_name": parsed["sheet_name"],
        "source_filename": parsed["source_filename"],
        "source_sha256": parsed["source_sha256"],
        "total_rows": parsed["total_rows"],
        "valid_rows": len(parsed["valid_rows"]),
        "error_count": len(parsed["errors"]),
        "total_commission": _money_str(parsed["total_commission"]),
        "loss_alert_count": parsed["loss_alert_count"],
        "can_confirm": len(parsed["errors"]) == 0 and len(parsed["valid_rows"]) > 0,
        "errors": parsed["errors"],
        "preview_rows": [
            {
                "row_no": item["row_no"],
                "person_id": item["person"].pk,
                "employee_no": item["employee_no"],
                "person_name": item["person_name"],
                "person_category": item["person_category"],
                "person_category_label": CATEGORY_LABELS[item["person_category"]],
                "finance_commission": _money_str(item["finance_commission"]),
                "has_unsettled_loss_alert": item["has_unsettled_loss_alert"],
                "unsettled_loss_snapshot": _money_str(item["unsettled_loss_snapshot"]),
                "remarks": item["remarks"],
            }
            for item in parsed["valid_rows"]
        ],
    }


def confirm_commission_import(
    actor,
    *,
    month: str,
    filename: str,
    raw_bytes: bytes,
    note: str = "",
) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_COMMISSION_LEDGERS)
    month_start, _, month_label = _month_bounds(month)
    parsed = _validate_commission_upload(month_start, filename, raw_bytes)
    if parsed["errors"]:
        first_err = parsed["errors"][0]
        raise HttpError(
            422,
            f"财务提成表存在 {len(parsed['errors'])} 条校验异常（如第 {first_err['row_no']} 行："
            f"{first_err['message']}），已整批阻断入库，请修正后重新导入",
        )

    with transaction.atomic():
        with connection.cursor() as cursor:
            month_lock_key = month_start.year * 100 + month_start.month
            cursor.execute(
                "SELECT pg_advisory_xact_lock(%s, %s)",
                [COMMISSION_CALC_LOCK_NAMESPACE, month_lock_key],
            )
        existing_batches = list(
            PayrollCommissionBatch.objects.select_for_update()
            .filter(month=month_start)
            .order_by("-batch_version")
        )
        superseded_id: int | None = None
        next_version = 1
        if existing_batches:
            next_version = existing_batches[0].batch_version + 1
            for old in existing_batches:
                if old.status == PayrollCommissionBatch.Status.ACTIVE:
                    superseded_id = old.pk
                    old.status = PayrollCommissionBatch.Status.SUPERSEDED
                    old.save(update_fields=["status", "updated_at"])

        # 重导或新导财务提成表后清空当月旧的保底就高核算结果，避免继续展示/导出已作废批次数据
        cleared_final_result_count, _ = PayrollCommissionFinalResult.objects.filter(
            month=month_start
        ).delete()

        batch = PayrollCommissionBatch.objects.create(
            month=month_start,
            batch_version=next_version,
            status=PayrollCommissionBatch.Status.ACTIVE,
            source_filename=parsed["source_filename"],
            source_sha256=parsed["source_sha256"],
            row_count=len(parsed["valid_rows"]),
            total_commission=parsed["total_commission"],
            loss_alert_count=parsed["loss_alert_count"],
            note=(note or "").strip()[:500],
            imported_by=user,
        )
        PayrollCommissionImportRow.objects.bulk_create(
            [
                PayrollCommissionImportRow(
                    batch=batch,
                    person=item["person"],
                    employee_no_snapshot=item["employee_no"],
                    person_name_snapshot=item["person_name"],
                    person_category=item["person_category"],
                    finance_commission=item["finance_commission"],
                    has_unsettled_loss_alert=item["has_unsettled_loss_alert"],
                    unsettled_loss_snapshot=item["unsettled_loss_snapshot"],
                    remarks=item["remarks"],
                    source_row_no=item["row_no"],
                )
                for item in parsed["valid_rows"]
            ]
        )
        audit = record_payroll_sensitive_audit(
            actor=user,
            action="payroll_commission.batch_imported",
            object_type="payroll_commission_batch",
            object_id=batch.pk,
            reason=batch.note or f"导入 {month_label} 财务提成汇总表 v{batch.batch_version}",
            export_sha256=batch.source_sha256,
            detail={
                "month": month_label,
                "batch_id": batch.pk,
                "batch_version": batch.batch_version,
                "superseded_batch_id": superseded_id,
                "cleared_final_result_count": cleared_final_result_count,
                "source_filename": batch.source_filename,
                "row_count": batch.row_count,
                "total_commission": _money_str(batch.total_commission),
                "loss_alert_count": batch.loss_alert_count,
            },
            public_action="payroll_commission.batch_imported",
            public_object_type="payroll_commission_ledger",
            public_after={
                "month": month_label,
                "batch_id": batch.pk,
                "batch_version": batch.batch_version,
                "row_count": batch.row_count,
                "loss_alert_count": batch.loss_alert_count,
                "export_sha256": batch.source_sha256,
            },
        )
    batch.refresh_from_db()
    return {
        "month": month_label,
        "batch": _serialize_batch(batch),
        "superseded_batch_id": superseded_id,
        "audit_log_id": audit.pk,
    }


@transaction.atomic
def update_commission_row_remarks(actor, row_id: int, *, remarks: str) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_COMMISSION_LEDGERS)
    row = get_object_or_404(
        PayrollCommissionImportRow.objects.select_for_update(of=("self",)).select_related(
            "batch", "person", "loss_alert_ack_by"
        ),
        pk=row_id,
    )
    if row.batch.status != PayrollCommissionBatch.Status.ACTIVE:
        raise HttpError(409, "历史已作废批次仅支持只读追溯，不可修改备注")
    clean_remarks = (remarks or "").strip()[:500]
    before = row.remarks or ""
    row.remarks = clean_remarks
    row.save(update_fields=["remarks", "updated_at"])
    # 若该月已有最终核算结果且属于当前批次，同步更新备注展示
    PayrollCommissionFinalResult.objects.filter(
        month=row.batch.month,
        batch_id=row.batch_id,
        person_id=row.person_id,
        person_category=row.person_category,
    ).update(remarks=clean_remarks, updated_at=timezone.now())

    month_label = f"{row.batch.month.year:04d}-{row.batch.month.month:02d}"
    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_commission.row_remarks_updated",
        object_type="payroll_commission_import_row",
        object_id=row.pk,
        person_id=row.person_id,
        reason=clean_remarks,
        detail={
            "month": month_label,
            "batch_id": row.batch_id,
            "row_id": row.pk,
            "person_category": row.person_category,
            "before_remarks": before,
            "after_remarks": clean_remarks,
        },
        public_action="payroll_commission.row_remarks_updated",
        public_object_type="payroll_commission_ledger",
        public_after={
            "month": month_label,
            "batch_id": row.batch_id,
            "row_id": row.pk,
            "person_id": row.person_id,
            "person_category": row.person_category,
        },
    )
    return _serialize_import_row(row)


@transaction.atomic
def acknowledge_commission_loss_alert(actor, row_id: int, *, note: str = "") -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_COMMISSION_LEDGERS)
    row = get_object_or_404(
        PayrollCommissionImportRow.objects.select_for_update(of=("self",)).select_related(
            "batch", "person", "loss_alert_ack_by"
        ),
        pk=row_id,
    )
    if row.batch.status != PayrollCommissionBatch.Status.ACTIVE:
        raise HttpError(409, "历史已作废批次仅支持只读追溯，不可复核亏损提醒")
    if not row.has_unsettled_loss_alert:
        raise HttpError(409, "该提成记录当前不存在未清零亏损核对提醒")
    clean_note = (note or "").strip()[:500] or "已核对确认财务导入净提成已扣减历史亏损"
    row.loss_alert_acknowledged = True
    row.loss_alert_ack_note = clean_note
    row.loss_alert_ack_by = user
    row.loss_alert_ack_at = timezone.now()
    row.save(
        update_fields=[
            "loss_alert_acknowledged",
            "loss_alert_ack_note",
            "loss_alert_ack_by",
            "loss_alert_ack_at",
            "updated_at",
        ]
    )
    month_label = f"{row.batch.month.year:04d}-{row.batch.month.month:02d}"
    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_commission.loss_alert_acknowledged",
        object_type="payroll_commission_import_row",
        object_id=row.pk,
        person_id=row.person_id,
        reason=clean_note,
        detail={
            "month": month_label,
            "batch_id": row.batch_id,
            "row_id": row.pk,
            "finance_commission": _money_str(row.finance_commission),
            "unsettled_loss_snapshot": _money_str(row.unsettled_loss_snapshot),
            "ack_note": clean_note,
        },
        public_action="payroll_commission.loss_alert_acknowledged",
        public_object_type="payroll_commission_ledger",
        public_after={
            "month": month_label,
            "batch_id": row.batch_id,
            "row_id": row.pk,
            "person_id": row.person_id,
        },
    )
    return _serialize_import_row(row)


# ---------------------------------------------------------------------------
# 2. PM 历史亏损期初导入与月度抵扣留痕台账（严禁二次扣减财务提成）
# ---------------------------------------------------------------------------


def import_pm_loss_opening(
    actor,
    *,
    month: str,
    filename: str,
    raw_bytes: bytes,
    note: str = "",
) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_COMMISSION_LEDGERS)
    month_start, _, month_label = _month_bounds(month)
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    sheet_name, headers, data_rows = _parse_spreadsheet_with_sheet(
        filename,
        raw_bytes,
        preferred_sheet_name=None,
        header_keywords=("员工编号", "姓名"),
    )

    emp_col = _find_col(headers, ("员工编号", "工号", "employee_no"))
    name_col = _find_col(headers, ("姓名", "员工姓名", "项目经理", "name"))
    bal_col = _find_col(
        headers,
        (
            "历史未抵扣亏损期初余额",
            "期初待抵扣亏损额",
            "期初待抵扣亏损余额",
            "期初待抵扣亏损",
            "期初未抵扣亏损余额",
            "未抵扣亏损期初余额",
            "待抵扣亏损额",
            "未抵扣亏损余额",
            "期初亏损余额",
            "期初余额",
            "亏损余额",
            "opening_balance",
        ),
    )
    note_col = _find_col(headers, ("依据与备注", "依据说明", "依据", "备注", "说明", "basis_note"))

    missing_cols: list[str] = []
    if emp_col is None:
        missing_cols.append("员工编号")
    if name_col is None:
        missing_cols.append("姓名")
    if bal_col is None:
        missing_cols.append("历史未抵扣亏损期初余额")
    if missing_cols:
        raise HttpError(
            422,
            f"工作表「{sheet_name}」缺少必需列：{'、'.join(missing_cols)}，请核对 PM 亏损期初模板",
        )

    people_map = _people_by_employee_no()
    existing_person_ids = set(
        PayrollPmLossMonthlyEntry.objects.filter(month=month_start).values_list(
            "person_id", flat=True
        )
    )
    errors: list[dict] = []
    parsed_valid: list[dict] = []
    seen_people: dict[int, int] = {}
    effective_total = 0

    for row_no, cells in data_rows:
        emp_no = _cell_to_exact_text(cells[emp_col] if emp_col < len(cells) else None)
        person_name = _cell_to_exact_text(cells[name_col] if name_col < len(cells) else None)
        bal_raw = cells[bal_col] if bal_col < len(cells) else None
        basis_note = (
            _cell_to_exact_text(cells[note_col] if note_col < len(cells) else None)[:500]
            if note_col is not None
            else ""
        )

        first_non_empty = next(
            (_cell_to_exact_text(c) for c in cells if _cell_to_exact_text(c)), ""
        )
        if (emp_no.lower() in SUMMARY_ROW_MARKERS and not person_name) or (
            not emp_no
            and (
                person_name.lower() in SUMMARY_ROW_MARKERS
                or first_non_empty.lower() in SUMMARY_ROW_MARKERS
            )
        ):
            continue

        effective_total += 1
        row_has_error = False

        if not emp_no:
            errors.append(
                {
                    "row_no": row_no,
                    "employee_no": "",
                    "person_name": person_name,
                    "field": "员工编号",
                    "message": "员工编号不能为空",
                }
            )
            row_has_error = True
            matched_person = None
        else:
            candidates = people_map.get(emp_no, [])
            if not candidates:
                errors.append(
                    {
                        "row_no": row_no,
                        "employee_no": emp_no,
                        "person_name": person_name,
                        "field": "员工编号",
                        "message": f"人员主库中不存在员工编号 {emp_no}",
                    }
                )
                row_has_error = True
                matched_person = None
            elif len(candidates) > 1:
                errors.append(
                    {
                        "row_no": row_no,
                        "employee_no": emp_no,
                        "person_name": person_name,
                        "field": "员工编号",
                        "message": f"人员主库存在多个重复员工编号 {emp_no}",
                    }
                )
                row_has_error = True
                matched_person = None
            else:
                matched_person = candidates[0]

        if not person_name:
            errors.append(
                {
                    "row_no": row_no,
                    "employee_no": emp_no,
                    "person_name": "",
                    "field": "姓名",
                    "message": "姓名不能为空",
                }
            )
            row_has_error = True
        elif matched_person is not None:
            master_name = (matched_person.name or "").strip()
            if person_name != master_name:
                errors.append(
                    {
                        "row_no": row_no,
                        "employee_no": emp_no,
                        "person_name": person_name,
                        "field": "姓名",
                        "message": (
                            f"导入姓名「{person_name}」与人员主库姓名「{master_name}」不一致"
                        ),
                    }
                )
                row_has_error = True

        raw_amount = _parse_raw_decimal_cell(bal_raw)
        amount: Decimal | None = None
        if raw_amount is None:
            errors.append(
                {
                    "row_no": row_no,
                    "employee_no": emp_no,
                    "person_name": person_name,
                    "field": "历史未抵扣亏损期初余额",
                    "message": (
                        f"期初亏损余额无效或为空：「{_cell_to_exact_text(bal_raw) or '空'}」"
                    ),
                }
            )
            row_has_error = True
        elif raw_amount < Decimal("0"):
            errors.append(
                {
                    "row_no": row_no,
                    "employee_no": emp_no,
                    "person_name": person_name,
                    "field": "历史未抵扣亏损期初余额",
                    "message": "待抵扣亏损余额统一以非负正数表示，请勿填负数",
                }
            )
            row_has_error = True
        else:
            quantized_amount = _quantize_money(raw_amount)
            if quantized_amount > MAX_MONEY_AMOUNT:
                errors.append(
                    {
                        "row_no": row_no,
                        "employee_no": emp_no,
                        "person_name": person_name,
                        "field": "历史未抵扣亏损期初余额",
                        "message": f"期初亏损余额超出允许上限（{MAX_MONEY_AMOUNT}）",
                    }
                )
                row_has_error = True
            else:
                amount = quantized_amount

        if not row_has_error and matched_person is not None and amount is not None:
            if matched_person.pk in seen_people:
                errors.append(
                    {
                        "row_no": row_no,
                        "employee_no": emp_no,
                        "person_name": person_name,
                        "field": "员工编号",
                        "message": f"同一 PM 与第 {seen_people[matched_person.pk]} 行重复",
                    }
                )
            elif matched_person.pk in existing_person_ids:
                errors.append(
                    {
                        "row_no": row_no,
                        "employee_no": emp_no,
                        "person_name": person_name,
                        "field": "员工编号",
                        "message": f"该 PM 在 {month_label} 已存在亏损台账记录，请直接在台账中编辑",
                    }
                )
            else:
                seen_people[matched_person.pk] = row_no
                parsed_valid.append(
                    {
                        "person": matched_person,
                        "opening_balance": amount,
                        "basis_note": basis_note or f"{month_label} 历史未抵扣亏损期初导入",
                    }
                )

    if effective_total == 0:
        raise HttpError(422, f"工作表「{sheet_name}」没有可导入的 PM 期初亏损行")

    if errors:
        return {
            "month": month_label,
            "batch_id": None,
            "source_filename": (filename or "")[:255],
            "source_sha256": sha256,
            "total_rows": effective_total,
            "imported_count": 0,
            "error_count": len(errors),
            "total_opening_balance": "0.00",
            "errors": errors,
            "audit_log_id": None,
        }

    total_opening = sum((item["opening_balance"] for item in parsed_valid), Decimal("0.00"))
    sorted_person_ids = sorted({item["person"].pk for item in parsed_valid})
    with transaction.atomic():
        # 按 person_id 升序锁 Person 行（与 save_pm_loss_entry 锁顺序一致），防并发撞唯一约束
        list(
            Person.objects.select_for_update()
            .filter(pk__in=sorted_person_ids)
            .order_by("person_id")
        )
        concurrent_existing = set(
            PayrollPmLossMonthlyEntry.objects.filter(
                month=month_start, person_id__in=sorted_person_ids
            ).values_list("person_id", flat=True)
        )
        if concurrent_existing:
            raise HttpError(
                409,
                f"并发冲突：部分 PM 在 {month_label} 已有亏损台账记录，请刷新页面后核对重试",
            )

        batch = PayrollPmLossOpeningBatch.objects.create(
            month=month_start,
            source_filename=(filename or "")[:255],
            source_sha256=sha256,
            row_count=len(parsed_valid),
            total_opening_balance=_quantize_money(total_opening),
            note=(note or "").strip()[:500],
            imported_by=user,
        )
        PayrollPmLossMonthlyEntry.objects.bulk_create(
            [
                PayrollPmLossMonthlyEntry(
                    person=item["person"],
                    month=month_start,
                    opening_balance=item["opening_balance"],
                    new_loss_amount=Decimal("0.00"),
                    offset_amount=Decimal("0.00"),
                    ending_balance=item["opening_balance"],
                    basis_note=item["basis_note"],
                    source_type=PayrollPmLossMonthlyEntry.SourceType.OPENING_IMPORT,
                    opening_batch=batch,
                    version=1,
                    updated_by=user,
                )
                for item in parsed_valid
            ]
        )
        # 若后续月份已存在台账，级联重算后续月期初/期末余额防脱节
        cascaded_months: list[dict] = []
        for item in parsed_valid:
            cascaded_months.extend(
                _cascade_subsequent_loss_entries(
                    person_id=item["person"].pk,
                    from_month=month_start,
                    carry_ending_balance=item["opening_balance"],
                    actor=user,
                )
            )
        _sync_active_commission_loss_alerts(month_start, person_ids=set(sorted_person_ids))
        audit = record_payroll_sensitive_audit(
            actor=user,
            action="payroll_commission.pm_loss_opening_imported",
            object_type="payroll_pm_loss_opening_batch",
            object_id=batch.pk,
            reason=batch.note or f"导入 {month_label} PM 历史亏损期初余额",
            export_sha256=sha256,
            detail={
                "month": month_label,
                "batch_id": batch.pk,
                "source_filename": batch.source_filename,
                "row_count": batch.row_count,
                "total_opening_balance": _money_str(total_opening),
                "cascaded_months": cascaded_months,
            },
            public_action="payroll_commission.pm_loss_opening_imported",
            public_object_type="payroll_commission_ledger",
            public_after={
                "month": month_label,
                "batch_id": batch.pk,
                "row_count": batch.row_count,
                "export_sha256": sha256,
            },
        )
    return {
        "month": month_label,
        "batch_id": batch.pk,
        "source_filename": batch.source_filename,
        "source_sha256": sha256,
        "total_rows": effective_total,
        "imported_count": batch.row_count,
        "error_count": 0,
        "total_opening_balance": _money_str(total_opening),
        "errors": [],
        "audit_log_id": audit.pk,
    }


def _sync_active_commission_loss_alerts(
    from_month: date, person_ids: set[int] | None = None
) -> None:
    """同步维护 month >= from_month 的 ACTIVE 批次导入行及最终结果行的亏损预警状态。

    - 若某经理原有预警且仍应预警，保留既有复核记录；
    - 若未结亏损清零不再预警，自动清空复核记录；
    - 同步更新批次的 `loss_alert_count` 及已有最终结果行的预警/余额快照。
    """
    active_batches = list(
        PayrollCommissionBatch.objects.select_for_update()
        .filter(month__gte=from_month, status=PayrollCommissionBatch.Status.ACTIVE)
        .order_by("month", "id")
    )
    for batch in active_batches:
        rows = list(
            PayrollCommissionImportRow.objects.select_for_update()
            .filter(batch=batch)
            .order_by("id")
        )
        target_rows = [r for r in rows if person_ids is None or r.person_id in person_ids]
        if target_rows:
            target_pids = {r.person_id for r in target_rows}
            loss_map = _latest_pm_unsettled_loss_map(target_pids, batch.month)
            for row in target_rows:
                unsettled = loss_map.get(row.person_id, Decimal("0.00"))
                should_alert = (
                    row.person_category == PayrollCommissionImportRow.PersonCategory.MANAGER
                    and row.finance_commission > Decimal("0.00")
                    and unsettled > Decimal("0.00")
                )
                new_snapshot = unsettled if should_alert else Decimal("0.00")
                if should_alert:
                    if (
                        not row.has_unsettled_loss_alert
                        or row.unsettled_loss_snapshot != new_snapshot
                    ):
                        row.has_unsettled_loss_alert = True
                        row.unsettled_loss_snapshot = new_snapshot
                        row.save(
                            update_fields=[
                                "has_unsettled_loss_alert",
                                "unsettled_loss_snapshot",
                                "updated_at",
                            ]
                        )
                else:
                    needs_clear = (
                        row.has_unsettled_loss_alert
                        or row.unsettled_loss_snapshot != Decimal("0.00")
                        or row.loss_alert_acknowledged
                        or bool(row.loss_alert_ack_note)
                        or row.loss_alert_ack_by_id is not None
                        or row.loss_alert_ack_at is not None
                    )
                    if needs_clear:
                        row.has_unsettled_loss_alert = False
                        row.unsettled_loss_snapshot = Decimal("0.00")
                        row.loss_alert_acknowledged = False
                        row.loss_alert_ack_note = ""
                        row.loss_alert_ack_by = None
                        row.loss_alert_ack_at = None
                        row.save(
                            update_fields=[
                                "has_unsettled_loss_alert",
                                "unsettled_loss_snapshot",
                                "loss_alert_acknowledged",
                                "loss_alert_ack_note",
                                "loss_alert_ack_by",
                                "loss_alert_ack_at",
                                "updated_at",
                            ]
                        )

        new_alert_count = sum(1 for r in rows if r.has_unsettled_loss_alert)
        if batch.loss_alert_count != new_alert_count:
            batch.loss_alert_count = new_alert_count
            batch.save(update_fields=["loss_alert_count", "updated_at"])

    # 同步刷新已存在的最终核算结果（MANAGER 行）的亏损余额与提醒标示，避免总览与列表分叉
    final_qs = PayrollCommissionFinalResult.objects.select_for_update().filter(
        month__gte=from_month,
        person_category=PayrollCommissionImportRow.PersonCategory.MANAGER,
    )
    if person_ids is not None:
        final_qs = final_qs.filter(person_id__in=person_ids)
    finals_by_month: dict[date, list[PayrollCommissionFinalResult]] = {}
    for res in final_qs.order_by("month", "id"):
        finals_by_month.setdefault(res.month, []).append(res)
    for res_month, res_rows in finals_by_month.items():
        res_loss_map = _latest_pm_unsettled_loss_map({r.person_id for r in res_rows}, res_month)
        for res in res_rows:
            loss_bal = res_loss_map.get(res.person_id, Decimal("0.00"))
            should_alert = res.finance_commission > Decimal("0.00") and loss_bal > Decimal("0.00")
            if (
                res.has_unsettled_loss_alert != should_alert
                or res.unsettled_loss_balance != loss_bal
            ):
                res.has_unsettled_loss_alert = should_alert
                res.unsettled_loss_balance = loss_bal
                res.save(
                    update_fields=[
                        "has_unsettled_loss_alert",
                        "unsettled_loss_balance",
                        "updated_at",
                    ]
                )


def _cascade_subsequent_loss_entries(
    *, person_id: int, from_month: date, carry_ending_balance: Decimal, actor
) -> list[dict]:
    later_entries = list(
        PayrollPmLossMonthlyEntry.objects.select_for_update()
        .filter(person_id=person_id, month__gt=from_month)
        .order_by("month")
    )
    running = _quantize_money(carry_ending_balance)
    cascaded_diffs: list[dict] = []
    for later in later_entries:
        before_opening = later.opening_balance
        before_ending = later.ending_balance
        new_ending = _quantize_money(
            max(running + later.new_loss_amount - later.offset_amount, Decimal("0.00"))
        )
        if new_ending > MAX_MONEY_AMOUNT:
            raise HttpError(422, f"期末待抵扣亏损余额超出允许上限（{MAX_MONEY_AMOUNT}）")
        if before_opening != running or before_ending != new_ending:
            later.opening_balance = running
            later.ending_balance = new_ending
            later.version += 1
            later.updated_by = actor
            later.save(
                update_fields=[
                    "opening_balance",
                    "ending_balance",
                    "version",
                    "updated_by",
                    "updated_at",
                ]
            )
            cascaded_diffs.append(
                {
                    "person_id": person_id,
                    "month": f"{later.month.year:04d}-{later.month.month:02d}",
                    "entry_id": later.pk,
                    "before_opening_balance": _money_str(before_opening),
                    "after_opening_balance": _money_str(later.opening_balance),
                    "before_ending_balance": _money_str(before_ending),
                    "after_ending_balance": _money_str(later.ending_balance),
                    "version": later.version,
                }
            )
        running = later.ending_balance
    return cascaded_diffs


@transaction.atomic
def save_pm_loss_entry(
    actor,
    *,
    person_id: int,
    month: str,
    opening_balance: Decimal | None = None,
    new_loss_amount: Decimal = Decimal("0.00"),
    offset_amount: Decimal = Decimal("0.00"),
    basis_note: str,
    version: int | None = None,
) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_COMMISSION_LEDGERS)
    month_start, _, month_label = _month_bounds(month)
    clean_note = (basis_note or "").strip()[:500]
    if not clean_note:
        raise HttpError(422, "请填写亏损或抵扣的依据说明")

    raw_new_loss = Decimal(new_loss_amount)
    raw_offset = Decimal(offset_amount)
    if (
        not raw_new_loss.is_finite()
        or not raw_offset.is_finite()
        or (opening_balance is not None and not Decimal(opening_balance).is_finite())
    ):
        raise HttpError(422, "金额格式不合法")
    if raw_new_loss < Decimal("0") or raw_offset < Decimal("0"):
        raise HttpError(422, "新增亏损额与盈利抵扣额均不可为负数")
    if opening_balance is not None and Decimal(opening_balance) < Decimal("0"):
        raise HttpError(422, "期初待抵扣亏损余额不可为负数")

    new_loss = _quantize_money(raw_new_loss)
    offset = _quantize_money(raw_offset)
    if new_loss > MAX_MONEY_AMOUNT or offset > MAX_MONEY_AMOUNT:
        raise HttpError(422, f"新增亏损额与盈利抵扣额不可超过上限（{MAX_MONEY_AMOUNT}）")
    if opening_balance is not None and _quantize_money(Decimal(opening_balance)) > MAX_MONEY_AMOUNT:
        raise HttpError(422, f"期初待抵扣亏损余额不可超过上限（{MAX_MONEY_AMOUNT}）")

    person = get_object_or_404(Person.objects.select_for_update(), pk=person_id)
    prev_entry = (
        PayrollPmLossMonthlyEntry.objects.select_for_update()
        .filter(person_id=person.pk, month__lt=month_start)
        .order_by("-month")
        .first()
    )
    existing = (
        PayrollPmLossMonthlyEntry.objects.select_for_update()
        .filter(person_id=person.pk, month=month_start)
        .first()
    )

    if existing is not None:
        if version is None or version != existing.version:
            raise HttpError(409, "该 PM 当月亏损台账已被他人更新，请刷新后重试")
        before_snapshot = {
            "opening_balance": _money_str(existing.opening_balance),
            "new_loss_amount": _money_str(existing.new_loss_amount),
            "offset_amount": _money_str(existing.offset_amount),
            "ending_balance": _money_str(existing.ending_balance),
            "version": existing.version,
        }
        resolved_opening = (
            _quantize_money(Decimal(opening_balance))
            if opening_balance is not None
            else existing.opening_balance
        )
        ending = _quantize_money(max(resolved_opening + new_loss - offset, Decimal("0.00")))
        if ending > MAX_MONEY_AMOUNT:
            raise HttpError(422, f"期末待抵扣亏损余额超出允许上限（{MAX_MONEY_AMOUNT}）")
        existing.opening_balance = resolved_opening
        existing.new_loss_amount = new_loss
        existing.offset_amount = offset
        existing.ending_balance = ending
        existing.basis_note = clean_note
        existing.source_type = PayrollPmLossMonthlyEntry.SourceType.MANUAL
        existing.version += 1
        existing.updated_by = user
        existing.save(
            update_fields=[
                "opening_balance",
                "new_loss_amount",
                "offset_amount",
                "ending_balance",
                "basis_note",
                "source_type",
                "version",
                "updated_by",
                "updated_at",
            ]
        )
        entry = existing
    else:
        before_snapshot = None
        resolved_opening = (
            _quantize_money(Decimal(opening_balance))
            if opening_balance is not None
            else (
                _quantize_money(prev_entry.ending_balance)
                if prev_entry is not None
                else Decimal("0.00")
            )
        )
        ending = _quantize_money(max(resolved_opening + new_loss - offset, Decimal("0.00")))
        if ending > MAX_MONEY_AMOUNT:
            raise HttpError(422, f"期末待抵扣亏损余额超出允许上限（{MAX_MONEY_AMOUNT}）")
        entry = PayrollPmLossMonthlyEntry.objects.create(
            person=person,
            month=month_start,
            opening_balance=resolved_opening,
            new_loss_amount=new_loss,
            offset_amount=offset,
            ending_balance=ending,
            basis_note=clean_note,
            source_type=PayrollPmLossMonthlyEntry.SourceType.MANUAL,
            version=1,
            updated_by=user,
        )

    cascaded_months = _cascade_subsequent_loss_entries(
        person_id=person.pk,
        from_month=month_start,
        carry_ending_balance=entry.ending_balance,
        actor=user,
    )
    _sync_active_commission_loss_alerts(month_start, person_ids={person.pk})

    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_commission.pm_loss_entry_saved",
        object_type="payroll_pm_loss_monthly_entry",
        object_id=entry.pk,
        person_id=person.pk,
        reason=clean_note,
        detail={
            "month": month_label,
            "entry_id": entry.pk,
            "before": before_snapshot,
            "after": {
                "opening_balance": _money_str(entry.opening_balance),
                "new_loss_amount": _money_str(entry.new_loss_amount),
                "offset_amount": _money_str(entry.offset_amount),
                "ending_balance": _money_str(entry.ending_balance),
                "version": entry.version,
            },
            "cascaded_months": cascaded_months,
        },
        public_action="payroll_commission.pm_loss_entry_saved",
        public_object_type="payroll_commission_ledger",
        public_after={
            "month": month_label,
            "entry_id": entry.pk,
            "person_id": person.pk,
            "version": entry.version,
            "source_type": entry.source_type,
        },
    )
    entry.person = person
    return _serialize_loss_entry(entry)


def list_pm_loss_entries(
    actor, *, month: str | None = None, search: str = "", only_unsettled: bool = False
) -> dict:
    require_any_payroll_permission(
        actor, PERM_VIEW_COMMISSION_LEDGERS, PERM_MANAGE_COMMISSION_LEDGERS
    )
    month_start, _, month_label = _month_bounds(month)
    qs = (
        PayrollPmLossMonthlyEntry.objects.filter(month=month_start)
        .select_related("person", "updated_by")
        .order_by("-ending_balance", "person__employee_no", "person_id")
    )
    if only_unsettled:
        qs = qs.filter(ending_balance__gt=Decimal("0.00"))
    kw = (search or "").strip()
    if kw:
        qs = qs.filter(
            Q(person__name__icontains=kw)
            | Q(person__employee_no__icontains=kw)
            | Q(basis_note__icontains=kw)
        )
    entries = list(qs)
    unsettled_count = sum(1 for e in entries if e.ending_balance > Decimal("0.00"))
    total_ending = sum((e.ending_balance for e in entries), Decimal("0.00"))
    opening_batches = list(
        PayrollPmLossOpeningBatch.objects.filter(month=month_start)
        .select_related("imported_by")
        .order_by("-created_at")[:20]
    )
    user_names = user_display_names(
        [b.imported_by_id for b in opening_batches if b.imported_by_id]
        + [e.updated_by_id for e in entries if e.updated_by_id]
    )
    return {
        "month": month_label,
        "total": len(entries),
        "unsettled_count": unsettled_count,
        "total_ending_balance": _money_str(total_ending),
        "opening_batches": [
            _serialize_loss_opening_batch(b, user_names=user_names) for b in opening_batches
        ],
        "items": [_serialize_loss_entry(e, user_names=user_names) for e in entries],
    }


def list_pm_loss_person_options(actor, *, month: str | None = None, search: str = "") -> dict:
    require_any_payroll_permission(
        actor, PERM_VIEW_COMMISSION_LEDGERS, PERM_MANAGE_COMMISSION_LEDGERS
    )
    month_start, _, month_label = _month_bounds(month)
    qs = (
        Person.objects.filter(employee_no__isnull=False)
        .exclude(employee_no="")
        .only("person_id", "employee_no", "name", "employment_status")
    )
    kw = (search or "").strip()
    if kw:
        qs = qs.filter(Q(name__icontains=kw) | Q(employee_no__icontains=kw))
    people = list(qs.order_by("employee_no", "person_id")[:200])
    person_ids = [p.pk for p in people]

    prev_map: dict[int, tuple[Decimal, str]] = {}
    if person_ids:
        for entry in (
            PayrollPmLossMonthlyEntry.objects.filter(
                person_id__in=person_ids, month__lt=month_start
            )
            .order_by("person_id", "-month")
            .only("person_id", "month", "ending_balance")
        ):
            if entry.person_id not in prev_map:
                prev_map[entry.person_id] = (
                    _quantize_money(entry.ending_balance),
                    f"{entry.month.year:04d}-{entry.month.month:02d}",
                )

    return {
        "month": month_label,
        "items": [
            {
                "person_id": p.pk,
                "employee_no": p.employee_no or "",
                "person_name": p.name or "",
                "employment_status": p.employment_status or "",
                "previous_ending_balance": _money_str(
                    prev_map[p.pk][0] if p.pk in prev_map else Decimal("0.00")
                ),
                "previous_month": prev_map[p.pk][1] if p.pk in prev_map else None,
            }
            for p in people
        ],
    }


# ---------------------------------------------------------------------------
# 3. PM Offer 保底折算与就高比对引擎
# ---------------------------------------------------------------------------


def _ineligible_guarantee_person_ids(
    person_ids: set[int], month_start: date, month_end: date
) -> set[int]:
    """筛选无资格享受目标月 Offer 保底的人员。

    排除范围：
    - 待入职（PENDING_ONBOARDING）或正式入职日期晚于目标月末（hire_date > month_end）；
    - 已离职（LEFT）且最后工作日为空或早于目标月初（last_working_date < month_start）；
    - 离职中（LEAVING）且已确认最后工作日早于目标月初（last_working_date < month_start）；
    - 其他非 ACTIVE 主库状态且无当月及之后在职记录者。
    """
    if not person_ids:
        return set()
    resign_last_day: dict[int, date] = {}
    for row in (
        Resignation.objects.filter(
            person_id__in=person_ids,
            last_working_date__isnull=False,
        )
        .exclude(status__in=["CANCELLED", "VOIDED"])
        .order_by("person_id", "-last_working_date")
        .only("person_id", "last_working_date")
    ):
        if row.person_id is not None and row.person_id not in resign_last_day:
            resign_last_day[row.person_id] = row.last_working_date

    ineligible: set[int] = set()
    for person in Person.objects.filter(pk__in=person_ids).only(
        "person_id", "employment_status", "status", "hire_date"
    ):
        emp_status = (person.employment_status or "").strip()
        last_day = resign_last_day.get(person.pk)
        if emp_status == "PENDING_ONBOARDING":
            ineligible.add(person.pk)
            continue
        if person.hire_date is not None and person.hire_date > month_end:
            ineligible.add(person.pk)
            continue
        if emp_status == "LEFT":
            if last_day is None or last_day < month_start:
                ineligible.add(person.pk)
        elif emp_status == "LEAVING":
            if last_day is not None and last_day < month_start:
                ineligible.add(person.pk)
        elif (person.status or "").strip() != "ACTIVE" and (
            last_day is None or last_day < month_start
        ):
            ineligible.add(person.pk)
    return ineligible


def _resolve_month_working_days(month_start: date, month_end: date, month_label: str) -> set[date]:
    """严格从企业工作日历读取目标月工作日（fail-closed，缺失直接 422 阻断）。"""
    company_id = sole_calendar_company_id()
    if company_id is None:
        raise HttpError(
            422,
            "未定位到唯一有效的公司工作日历主体，请先完成公司与企业工作日历配置后再核算",
        )
    projection = company_calendar_projection(company_id, month_start, month_end)
    missing = projection.get("missing_days") or []
    if missing:
        sample = missing[0].isoformat()
        raise HttpError(
            422,
            f"{month_label} 企业工作日历尚缺 {len(missing)} 天（如 {sample}），"
            "请先补齐该月公司工作日历后再执行保底折算核算",
        )
    working_days = {day for day, is_work in projection["days"].items() if is_work}
    if not working_days:
        raise HttpError(
            422,
            f"{month_label} 企业工作日历应出勤工作天数为 0，无法折算 Offer 保底，请核对日历",
        )
    return working_days


def _collect_eligible_pm_guarantees(
    month_start: date, month_end: date, working_days: set[date]
) -> dict[int, dict]:
    profiles = list(
        PayrollPersonProfile.objects.select_related("person").only(
            "id",
            "person_id",
            "pm_guaranteed_performance",
            "pm_guaranteed_until",
            "person__person_id",
            "person__employee_no",
            "person__name",
            "person__employment_status",
            "person__status",
            "person__hire_date",
        )
    )
    if not profiles:
        return {}

    profile_ids = [p.pk for p in profiles]
    person_ids = {p.person_id for p in profiles}
    ineligible_ids = _ineligible_guarantee_person_ids(person_ids, month_start, month_end)

    # 只有从未建立版本的旧档案可以沿用主档保底。未定序的冲突不能产生最终提成。
    versions = PayrollProfileVersion.objects.filter(profile_id__in=profile_ids)
    if (
        versions.filter(
            status=PayrollProfileVersion.Status.CONFLICT_PENDING,
            effective_from__lte=month_end,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=month_start))
        .filter(Q(pm_guaranteed_performance__gt=0) | Q(profile__pm_guaranteed_performance__gt=0))
        .exclude(profile__person_id__in=ineligible_ids)
        .exists()
    ):
        raise HttpError(409, "经理保底存在同日冲突，请先确认薪资版本顺序")
    profiles_with_versions = set(versions.values_list("profile_id", flat=True))

    overlapping_versions_by_profile: dict[int, list[PayrollProfileVersion]] = {}
    if profiles_with_versions:
        for ver in (
            PayrollProfileVersion.objects.filter(
                profile_id__in=profiles_with_versions,
                status=PayrollProfileVersion.Status.EFFECTIVE,
                effective_from__lte=month_end,
            )
            .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=month_start))
            .order_by("profile_id", "effective_from", "sort_order", "version_no")
            .only(
                "id",
                "profile_id",
                "effective_from",
                "effective_to",
                "pm_guaranteed_performance",
                "pm_guaranteed_until",
            )
        ):
            overlapping_versions_by_profile.setdefault(ver.profile_id, []).append(ver)

    month_working_days = len(working_days)
    eligible: dict[int, dict] = {}
    for profile in profiles:
        if profile.person_id in ineligible_ids:
            continue

        if profile.pk in profiles_with_versions:
            vers = overlapping_versions_by_profile.get(profile.pk, [])
            # 多版本分段累加：支持月中转正/调岗/调薪拆段并去重工作日，早于首版或均无保底则无保底
            valid_segments: list[tuple[Decimal, date | None, set[date]]] = []
            day_owner: dict[date, int] = {}
            for v in vers:
                if v.pm_guaranteed_performance is None or v.pm_guaranteed_performance <= Decimal(
                    "0.00"
                ):
                    continue
                until = v.pm_guaranteed_until
                if until is not None and until < month_start:
                    continue
                seg_start = max(month_start, v.effective_from)
                seg_end = min(
                    month_end,
                    v.effective_to or month_end,
                    until or month_end,
                )
                if seg_end < seg_start:
                    continue
                if until is not None and v.effective_to is not None:
                    seg_effective_until: date | None = min(until, v.effective_to)
                else:
                    seg_effective_until = until or v.effective_to
                seg_days_set = {d for d in working_days if seg_start <= d <= seg_end}
                seg_idx = len(valid_segments)
                valid_segments.append(
                    (
                        _quantize_money(v.pm_guaranteed_performance),
                        seg_effective_until,
                        seg_days_set,
                    )
                )
                for d in seg_days_set:
                    day_owner[d] = seg_idx

            if not valid_segments:
                continue

            g_days = len(day_owner)
            last_guarantee, effective_until, _ = valid_segments[-1]
            # 统计各段去重后的实际命中工作日天数
            seg_day_counts: dict[int, int] = {}
            for owner_idx in day_owner.values():
                seg_day_counts[owner_idx] = seg_day_counts.get(owner_idx, 0) + 1
            active_guarantees = {
                valid_segments[idx][0] for idx, cnt in seg_day_counts.items() if cnt > 0
            }
            if g_days == month_working_days and len(active_guarantees) == 1:
                prorated = _quantize_money(next(iter(active_guarantees)))
            else:
                raw_prorated = sum(
                    (
                        valid_segments[idx][0] * Decimal(cnt) / Decimal(month_working_days)
                        for idx, cnt in seg_day_counts.items()
                        if cnt > 0
                    ),
                    Decimal("0.00"),
                )
                prorated = _quantize_money(raw_prorated)
            guarantee = last_guarantee
        else:
            guarantee = profile.pm_guaranteed_performance
            until = profile.pm_guaranteed_until
            if guarantee is None or guarantee <= Decimal("0.00"):
                continue
            if until is not None and until < month_start:
                continue
            win_start = month_start
            win_end = min(month_end, until) if until is not None else month_end
            effective_until = until
            if win_start == month_start and win_end == month_end:
                g_days = month_working_days
                prorated = _quantize_money(guarantee)
            else:
                g_days = sum(1 for d in working_days if win_start <= d <= win_end)
                prorated = _quantize_money(
                    guarantee * Decimal(g_days) / Decimal(month_working_days)
                )

        eligible[profile.person_id] = {
            "person": profile.person,
            "offer_monthly_guarantee": _quantize_money(guarantee),
            "offer_guarantee_until": effective_until,
            "month_working_days": month_working_days,
            "guarantee_working_days": g_days,
            "prorated_guarantee": prorated,
        }
    return eligible


def calculate_commissions_for_month(actor, *, month: str) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_COMMISSION_LEDGERS)
    month_start, month_end, month_label = _month_bounds(month)
    working_days = _resolve_month_working_days(month_start, month_end, month_label)
    month_working_days = len(working_days)

    with transaction.atomic():
        with connection.cursor() as cursor:
            month_lock_key = month_start.year * 100 + month_start.month
            cursor.execute(
                "SELECT pg_advisory_xact_lock(%s, %s)",
                [COMMISSION_CALC_LOCK_NAMESPACE, month_lock_key],
            )

        active_batch = (
            PayrollCommissionBatch.objects.select_for_update()
            .filter(month=month_start, status=PayrollCommissionBatch.Status.ACTIVE)
            .first()
        )
        import_rows = (
            list(
                PayrollCommissionImportRow.objects.filter(batch=active_batch)
                .select_related("person")
                .order_by("source_row_no", "id")
            )
            if active_batch is not None
            else []
        )

        # 核算前同步维护当前及后续 ACTIVE 提成导入行的最新亏损预警状态，消除复核 409 与计数分叉
        _sync_active_commission_loss_alerts(month_start)

        guarantees = _collect_eligible_pm_guarantees(month_start, month_end, working_days)
        all_person_ids = {r.person_id for r in import_rows} | set(guarantees.keys())
        loss_map = _latest_pm_unsettled_loss_map(all_person_ids, month_start)

        final_objects: list[PayrollCommissionFinalResult] = []
        imported_person_ids: set[int] = {r.person_id for r in import_rows}
        now = timezone.now()

        for row in import_rows:
            cat = row.person_category
            fin_amt = _quantize_money(row.finance_commission)
            emp_no = row.employee_no_snapshot or (row.person.employee_no or "")
            p_name = row.person_name_snapshot or (row.person.name or "")

            if cat == PayrollCommissionImportRow.PersonCategory.MANAGER:
                g = guarantees.get(row.person_id)
                loss_bal = loss_map.get(row.person_id, Decimal("0.00"))
                has_alert = fin_amt > Decimal("0.00") and loss_bal > Decimal("0.00")
                if g is not None:
                    prorated = g["prorated_guarantee"]
                    if prorated > fin_amt:
                        hit_source = PayrollCommissionFinalResult.HitSource.OFFER_GUARANTEE
                        final_amt = prorated
                    else:
                        hit_source = PayrollCommissionFinalResult.HitSource.FINANCE_COMMISSION
                        final_amt = fin_amt
                    final_objects.append(
                        PayrollCommissionFinalResult(
                            month=month_start,
                            batch=active_batch,
                            person_id=row.person_id,
                            employee_no_snapshot=emp_no,
                            person_name_snapshot=p_name,
                            person_category=cat,
                            finance_commission=fin_amt,
                            offer_monthly_guarantee=g["offer_monthly_guarantee"],
                            offer_guarantee_until=g["offer_guarantee_until"],
                            month_working_days=g["month_working_days"],
                            guarantee_working_days=g["guarantee_working_days"],
                            prorated_guarantee=prorated,
                            hit_source=hit_source,
                            final_commission=final_amt,
                            has_unsettled_loss_alert=has_alert,
                            unsettled_loss_balance=loss_bal,
                            remarks=row.remarks or "",
                            calculated_by=user,
                            calculated_at=now,
                        )
                    )
                else:
                    final_objects.append(
                        PayrollCommissionFinalResult(
                            month=month_start,
                            batch=active_batch,
                            person_id=row.person_id,
                            employee_no_snapshot=emp_no,
                            person_name_snapshot=p_name,
                            person_category=cat,
                            finance_commission=fin_amt,
                            offer_monthly_guarantee=None,
                            offer_guarantee_until=None,
                            month_working_days=None,
                            guarantee_working_days=None,
                            prorated_guarantee=Decimal("0.00"),
                            hit_source=PayrollCommissionFinalResult.HitSource.FINANCE_COMMISSION,
                            final_commission=fin_amt,
                            has_unsettled_loss_alert=has_alert,
                            unsettled_loss_balance=loss_bal,
                            remarks=row.remarks or "",
                            calculated_by=user,
                            calculated_at=now,
                        )
                    )
            else:
                # 助理与质检不参与 PM Offer 保底折算，直接取财务提成
                final_objects.append(
                    PayrollCommissionFinalResult(
                        month=month_start,
                        batch=active_batch,
                        person_id=row.person_id,
                        employee_no_snapshot=emp_no,
                        person_name_snapshot=p_name,
                        person_category=cat,
                        finance_commission=fin_amt,
                        offer_monthly_guarantee=None,
                        offer_guarantee_until=None,
                        month_working_days=None,
                        guarantee_working_days=None,
                        prorated_guarantee=Decimal("0.00"),
                        hit_source=PayrollCommissionFinalResult.HitSource.FINANCE_COMMISSION,
                        final_commission=fin_amt,
                        has_unsettled_loss_alert=False,
                        unsettled_loss_balance=Decimal("0.00"),
                        remarks=row.remarks or "",
                        calculated_by=user,
                        calculated_at=now,
                    )
                )

        # 补充未出现在财务提成表中的有效保底 PM（未带项目直发保底；
        # 已作为助理/质检/经理导入或折算保底 <= 0 的不生成占位行）
        for person_id, g in sorted(
            guarantees.items(), key=lambda kv: (kv[1]["person"].employee_no or "", kv[0])
        ):
            if person_id in imported_person_ids or g["prorated_guarantee"] <= Decimal("0.00"):
                continue
            person = g["person"]
            final_objects.append(
                PayrollCommissionFinalResult(
                    month=month_start,
                    batch=active_batch,
                    person_id=person_id,
                    employee_no_snapshot=person.employee_no or "",
                    person_name_snapshot=person.name or "",
                    person_category=PayrollCommissionImportRow.PersonCategory.MANAGER,
                    finance_commission=Decimal("0.00"),
                    offer_monthly_guarantee=g["offer_monthly_guarantee"],
                    offer_guarantee_until=g["offer_guarantee_until"],
                    month_working_days=g["month_working_days"],
                    guarantee_working_days=g["guarantee_working_days"],
                    prorated_guarantee=g["prorated_guarantee"],
                    hit_source=PayrollCommissionFinalResult.HitSource.GUARANTEE_NO_PROJECT,
                    final_commission=g["prorated_guarantee"],
                    has_unsettled_loss_alert=False,
                    unsettled_loss_balance=loss_map.get(person_id, Decimal("0.00")),
                    remarks="未带项目按 Offer 保底直发",
                    calculated_by=user,
                    calculated_at=now,
                )
            )

        PayrollCommissionFinalResult.objects.filter(month=month_start).delete()
        if final_objects:
            PayrollCommissionFinalResult.objects.bulk_create(final_objects)

        total_finance = sum((o.finance_commission for o in final_objects), Decimal("0.00"))
        total_final = sum((o.final_commission for o in final_objects), Decimal("0.00"))
        guarantee_hit_count = sum(
            1
            for o in final_objects
            if o.hit_source == PayrollCommissionFinalResult.HitSource.OFFER_GUARANTEE
        )
        no_proj_count = sum(
            1
            for o in final_objects
            if o.hit_source == PayrollCommissionFinalResult.HitSource.GUARANTEE_NO_PROJECT
        )
        pos_mgr_count = sum(
            1
            for o in final_objects
            if o.person_category == PayrollCommissionImportRow.PersonCategory.MANAGER
            and o.finance_commission > Decimal("0.00")
        )

        audit = record_payroll_sensitive_audit(
            actor=user,
            action="payroll_commission.final_calculated",
            object_type="payroll_commission_final_month",
            object_id=month_label,
            reason=f"核算 {month_label} PM Offer 保底就高结果",
            detail={
                "month": month_label,
                "batch_id": active_batch.pk if active_batch else None,
                "month_working_days": month_working_days,
                "result_count": len(final_objects),
                "guarantee_hit_count": guarantee_hit_count,
                "guarantee_no_project_count": no_proj_count,
                "total_finance_commission": _money_str(total_finance),
                "total_final_commission": _money_str(total_final),
                "positive_manager_pool_count": pos_mgr_count,
            },
            public_action="payroll_commission.final_calculated",
            public_object_type="payroll_commission_ledger",
            public_after={
                "month": month_label,
                "batch_id": active_batch.pk if active_batch else None,
                "row_count": len(final_objects),
                "hit_guarantee_count": guarantee_hit_count,
                "guarantee_no_project_count": no_proj_count,
            },
        )

    return {
        "month": month_label,
        "batch_id": active_batch.pk if active_batch else None,
        "month_working_days": month_working_days,
        "result_count": len(final_objects),
        "guarantee_hit_count": guarantee_hit_count,
        "guarantee_no_project_count": no_proj_count,
        "total_finance_commission": _money_str(total_finance),
        "total_final_commission": _money_str(total_final),
        "positive_manager_pool_count": pos_mgr_count,
        "audit_log_id": audit.pk,
    }


# ---------------------------------------------------------------------------
# 4. 查询总览、批次、结果、有正提成经理样本池（含二期只读服务）与两套 CSV 导出
# ---------------------------------------------------------------------------


def commissions_overview(actor, *, month: str | None = None) -> dict:
    require_any_payroll_permission(
        actor, PERM_VIEW_COMMISSION_LEDGERS, PERM_MANAGE_COMMISSION_LEDGERS
    )
    month_start, _, month_label = _month_bounds(month)
    batches = list(
        PayrollCommissionBatch.objects.filter(month=month_start)
        .select_related("imported_by")
        .order_by("-batch_version")
    )
    active_batch = next(
        (b for b in batches if b.status == PayrollCommissionBatch.Status.ACTIVE), None
    )
    final_rows = list(PayrollCommissionFinalResult.objects.filter(month=month_start))
    has_final = bool(final_rows)
    last_calc = max((r.calculated_at for r in final_rows), default=None)

    active_import_rows = (
        list(PayrollCommissionImportRow.objects.filter(batch=active_batch))
        if active_batch is not None
        else []
    )

    if has_final:
        total_finance = sum((r.finance_commission for r in final_rows), Decimal("0.00"))
        total_final = sum((r.final_commission for r in final_rows), Decimal("0.00"))
        guarantee_hit_count = sum(
            1
            for r in final_rows
            if r.hit_source == PayrollCommissionFinalResult.HitSource.OFFER_GUARANTEE
        )
        no_proj_count = sum(
            1
            for r in final_rows
            if r.hit_source == PayrollCommissionFinalResult.HitSource.GUARANTEE_NO_PROJECT
        )
        pos_mgr_count = sum(
            1
            for r in final_rows
            if r.person_category == PayrollCommissionImportRow.PersonCategory.MANAGER
            and r.finance_commission > Decimal("0.00")
        )
    else:
        total_finance = sum((r.finance_commission for r in active_import_rows), Decimal("0.00"))
        total_final = total_finance
        guarantee_hit_count = 0
        no_proj_count = 0
        pos_mgr_count = sum(
            1
            for r in active_import_rows
            if r.person_category == PayrollCommissionImportRow.PersonCategory.MANAGER
            and r.finance_commission > Decimal("0.00")
        )

    alert_rows = [r for r in active_import_rows if r.has_unsettled_loss_alert]
    unack_count = sum(1 for r in alert_rows if not r.loss_alert_acknowledged)

    batch_user_names = user_display_names(
        [b.imported_by_id for b in batches if b.imported_by_id]
        + ([active_batch.imported_by_id] if active_batch and active_batch.imported_by_id else [])
    )

    return {
        "month": month_label,
        "capabilities": {
            "can_view": has_payroll_permission(actor, PERM_VIEW_COMMISSION_LEDGERS)
            or can_manage_commission_ledgers(actor),
            "can_manage": can_manage_commission_ledgers(actor),
        },
        "active_batch": (
            _serialize_batch(active_batch, user_names=batch_user_names) if active_batch else None
        ),
        "batches": [_serialize_batch(b, user_names=batch_user_names) for b in batches],
        "has_final_results": has_final,
        "last_calculated_at": _iso_dt(last_calc),
        "total_finance_commission": _money_str(total_finance),
        "total_final_commission": _money_str(total_final),
        "guarantee_hit_count": guarantee_hit_count,
        "guarantee_no_project_count": no_proj_count,
        "unsettled_loss_alert_count": len(alert_rows),
        "unacknowledged_loss_alert_count": unack_count,
        "positive_manager_pool_count": pos_mgr_count,
    }


def list_commission_batches(actor, *, month: str | None = None) -> dict:
    require_any_payroll_permission(
        actor, PERM_VIEW_COMMISSION_LEDGERS, PERM_MANAGE_COMMISSION_LEDGERS
    )
    month_start, _, month_label = _month_bounds(month)
    batches = list(
        PayrollCommissionBatch.objects.filter(month=month_start)
        .select_related("imported_by")
        .order_by("-batch_version")
    )
    batch_user_names = user_display_names(b.imported_by_id for b in batches if b.imported_by_id)
    return {
        "month": month_label,
        "total": len(batches),
        "items": [_serialize_batch(b, user_names=batch_user_names) for b in batches],
    }


def list_commission_results(
    actor,
    *,
    month: str | None = None,
    batch_id: int | None = None,
    person_category: str = "",
    hit_source: str = "",
    search: str = "",
    only_loss_alerts: bool = False,
) -> dict:
    require_any_payroll_permission(
        actor, PERM_VIEW_COMMISSION_LEDGERS, PERM_MANAGE_COMMISSION_LEDGERS
    )
    month_start, _, month_label = _month_bounds(month)

    target_batch: PayrollCommissionBatch | None
    if batch_id is not None:
        target_batch = get_object_or_404(PayrollCommissionBatch, pk=batch_id, month=month_start)
    else:
        target_batch = PayrollCommissionBatch.objects.filter(
            month=month_start, status=PayrollCommissionBatch.Status.ACTIVE
        ).first()

    imp_qs = (
        PayrollCommissionImportRow.objects.filter(batch=target_batch)
        .select_related("batch", "person", "loss_alert_ack_by")
        .order_by("source_row_no", "id")
        if target_batch is not None
        else PayrollCommissionImportRow.objects.none()
    )
    if person_category:
        imp_qs = imp_qs.filter(person_category=person_category)
    if only_loss_alerts:
        imp_qs = imp_qs.filter(has_unsettled_loss_alert=True)
    kw = (search or "").strip()
    if kw:
        imp_qs = imp_qs.filter(
            Q(employee_no_snapshot__icontains=kw)
            | Q(person_name_snapshot__icontains=kw)
            | Q(remarks__icontains=kw)
        )
    import_rows = list(imp_qs)

    # 仅在查看当前 ACTIVE 批次（或无指定历史批次）时返回保底就高最终结果
    is_active_view = batch_id is None or (
        target_batch is not None and target_batch.status == PayrollCommissionBatch.Status.ACTIVE
    )
    fin_items: list[dict] = []
    has_final = False
    if is_active_view:
        all_active_imports = (
            {
                (r.person_id, r.person_category): r
                for r in PayrollCommissionImportRow.objects.filter(
                    batch=target_batch
                ).select_related("batch", "person", "loss_alert_ack_by")
            }
            if target_batch is not None
            else {}
        )
        fin_qs = (
            PayrollCommissionFinalResult.objects.filter(month=month_start)
            .select_related("person")
            .order_by("-final_commission", "employee_no_snapshot", "id")
        )
        has_final = fin_qs.exists()
        if person_category:
            fin_qs = fin_qs.filter(person_category=person_category)
        if hit_source:
            fin_qs = fin_qs.filter(hit_source=hit_source)
        if only_loss_alerts:
            fin_qs = fin_qs.filter(has_unsettled_loss_alert=True)
        if kw:
            fin_qs = fin_qs.filter(
                Q(employee_no_snapshot__icontains=kw)
                | Q(person_name_snapshot__icontains=kw)
                | Q(remarks__icontains=kw)
            )
        fin_items = [_serialize_final_result(r, all_active_imports) for r in fin_qs]

    row_user_names = user_display_names(
        r.loss_alert_ack_by_id for r in import_rows if r.loss_alert_ack_by_id
    )
    return {
        "month": month_label,
        "batch_id": target_batch.pk if target_batch else None,
        "has_final_results": has_final,
        "total": len(fin_items) if has_final else len(import_rows),
        "items": fin_items,
        "import_rows": [_serialize_import_row(r, user_names=row_user_names) for r in import_rows],
    }


def read_positive_manager_commission_pool(month: str | date) -> dict:
    """内部只读领域服务：返回目标月「有正提成经理合计样本池」。

    供二期职能经理绩效去头尾 10% 直接调用。
    严格口径：仅筛选 `person_category == MANAGER` 且 `finance_commission > 0`，
    按 `finance_commission` 降序排列，明确剔除助理、质检及财务提成 = 0 的纯保底直发经理。
    """
    if isinstance(month, date):
        month_start = date(month.year, month.month, 1)
        month_label = f"{month_start.year:04d}-{month_start.month:02d}"
    else:
        month_start, _, month_label = _month_bounds(month)

    final_qs = (
        PayrollCommissionFinalResult.objects.filter(
            month=month_start,
            person_category=PayrollCommissionImportRow.PersonCategory.MANAGER,
            finance_commission__gt=Decimal("0.00"),
        )
        .select_related("person")
        .order_by("-finance_commission", "employee_no_snapshot", "person_id")
    )
    final_rows = list(final_qs)
    if final_rows:
        items = [
            {
                "rank": idx,
                "person_id": r.person_id,
                "employee_no": r.employee_no_snapshot or (r.person.employee_no or ""),
                "person_name": r.person_name_snapshot or (r.person.name or ""),
                "finance_commission": _money_str(r.finance_commission),
                "final_commission": _money_str(r.final_commission),
                "hit_source": r.hit_source,
                "hit_source_label": HIT_SOURCE_LABELS.get(r.hit_source, r.hit_source),
                "has_unsettled_loss_alert": bool(r.has_unsettled_loss_alert),
                "unsettled_loss_balance": _money_str(r.unsettled_loss_balance),
                "remarks": r.remarks or "",
            }
            for idx, r in enumerate(final_rows, start=1)
        ]
        total_fin = sum((r.finance_commission for r in final_rows), Decimal("0.00"))
        batch_id = final_rows[0].batch_id
        return {
            "month": month_label,
            "batch_id": batch_id,
            "total": len(items),
            "total_finance_commission": _money_str(total_fin),
            "items": items,
        }

    active_batch = PayrollCommissionBatch.objects.filter(
        month=month_start, status=PayrollCommissionBatch.Status.ACTIVE
    ).first()
    if active_batch is None:
        return {
            "month": month_label,
            "batch_id": None,
            "total": 0,
            "total_finance_commission": "0.00",
            "items": [],
        }

    imp_rows = list(
        PayrollCommissionImportRow.objects.filter(
            batch=active_batch,
            person_category=PayrollCommissionImportRow.PersonCategory.MANAGER,
            finance_commission__gt=Decimal("0.00"),
        )
        .select_related("person")
        .order_by("-finance_commission", "employee_no_snapshot", "person_id")
    )
    items = [
        {
            "rank": idx,
            "person_id": r.person_id,
            "employee_no": r.employee_no_snapshot or (r.person.employee_no or ""),
            "person_name": r.person_name_snapshot or (r.person.name or ""),
            "finance_commission": _money_str(r.finance_commission),
            "final_commission": _money_str(r.finance_commission),
            "hit_source": PayrollCommissionFinalResult.HitSource.FINANCE_COMMISSION,
            "hit_source_label": HIT_SOURCE_LABELS[
                PayrollCommissionFinalResult.HitSource.FINANCE_COMMISSION
            ],
            "has_unsettled_loss_alert": bool(r.has_unsettled_loss_alert),
            "unsettled_loss_balance": _money_str(r.unsettled_loss_snapshot),
            "remarks": r.remarks or "",
        }
        for idx, r in enumerate(imp_rows, start=1)
    ]
    total_fin = sum((r.finance_commission for r in imp_rows), Decimal("0.00"))
    return {
        "month": month_label,
        "batch_id": active_batch.pk,
        "total": len(items),
        "total_finance_commission": _money_str(total_fin),
        "items": items,
    }


def list_positive_manager_pool(actor, *, month: str | None = None) -> dict:
    require_any_payroll_permission(
        actor, PERM_VIEW_COMMISSION_LEDGERS, PERM_MANAGE_COMMISSION_LEDGERS
    )
    _, _, month_label = _month_bounds(month)
    return read_positive_manager_commission_pool(month_label)


def export_final_commissions_csv(actor, *, month: str) -> dict:
    user = require_any_payroll_permission(
        actor, PERM_VIEW_COMMISSION_LEDGERS, PERM_MANAGE_COMMISSION_LEDGERS
    )
    month_start, _, month_label = _month_bounds(month)
    active_batch = PayrollCommissionBatch.objects.filter(
        month=month_start, status=PayrollCommissionBatch.Status.ACTIVE
    ).first()
    import_map = (
        {
            (r.person_id, r.person_category): r
            for r in PayrollCommissionImportRow.objects.filter(batch=active_batch)
        }
        if active_batch is not None
        else {}
    )
    results = list(
        PayrollCommissionFinalResult.objects.filter(month=month_start)
        .select_related("person")
        .order_by("-final_commission", "employee_no_snapshot", "person_id")
    )
    if not results:
        raise HttpError(
            409, f"{month_label} 尚未生成保底就高核算结果，请先点击「执行保底就高核算」"
        )

    headers = [
        "员工编号",
        "姓名",
        "人员类别",
        "财务导入提成",
        "Offer月保底标准",
        "保底截止日",
        "折算工作日/应出勤工作日",
        "当月折算保底",
        "命中来源",
        "最终提成金额",
        "未清零历史亏损额",
        "亏损提醒状态",
        "备注",
    ]
    csv_rows: list[list[object]] = []
    for r in results:
        imp = import_map.get((r.person_id, r.person_category))
        if r.has_unsettled_loss_alert:
            alert_status = (
                "已核验确认" if (imp and imp.loss_alert_acknowledged) else "待核对财务表是否已扣减"
            )
        else:
            alert_status = "无"
        days_ratio = (
            f"{r.guarantee_working_days}/{r.month_working_days}"
            if r.guarantee_working_days is not None and r.month_working_days is not None
            else ""
        )
        csv_rows.append(
            [
                r.employee_no_snapshot or (r.person.employee_no or ""),
                r.person_name_snapshot or (r.person.name or ""),
                CATEGORY_LABELS.get(r.person_category, r.person_category),
                _money_str(r.finance_commission),
                _money_str(r.offer_monthly_guarantee)
                if r.offer_monthly_guarantee is not None
                else "",
                r.offer_guarantee_until.isoformat() if r.offer_guarantee_until else "",
                days_ratio,
                _money_str(r.prorated_guarantee),
                HIT_SOURCE_LABELS.get(r.hit_source, r.hit_source),
                _money_str(r.final_commission),
                _money_str(r.unsettled_loss_balance),
                alert_status,
                r.remarks or "",
            ]
        )

    content, digest = _build_csv_with_bom(headers, csv_rows)
    filename = f"pm-commissions-final-{month_label}.csv"
    audit = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_commission.final_exported",
        object_type="payroll_commission_final_export",
        object_id=month_label,
        reason=f"导出 {month_label} PM 保底就高后最终项目提成表",
        export_sha256=digest,
        detail={
            "month": month_label,
            "filename": filename,
            "row_count": len(csv_rows),
        },
        public_action="payroll_commission.final_exported",
        public_object_type="payroll_commission_ledger",
        public_after={
            "month": month_label,
            "row_count": len(csv_rows),
            "export_sha256": digest,
        },
    )
    return {
        "filename": filename,
        "content_csv": content,
        "row_count": len(csv_rows),
        "export_sha256": digest,
        "audit_log_id": audit.pk,
    }


def export_positive_manager_pool_csv(actor, *, month: str) -> dict:
    user = require_any_payroll_permission(
        actor, PERM_VIEW_COMMISSION_LEDGERS, PERM_MANAGE_COMMISSION_LEDGERS
    )
    _, _, month_label = _month_bounds(month)
    pool = read_positive_manager_commission_pool(month_label)
    headers = [
        "排名",
        "员工编号",
        "姓名",
        "人员类别",
        "财务提成金额",
        "最终提成金额",
        "命中来源",
        "未清零历史亏损额",
        "备注",
    ]
    csv_rows = [
        [
            item["rank"],
            item["employee_no"],
            item["person_name"],
            "经理",
            item["finance_commission"],
            item["final_commission"],
            item["hit_source_label"],
            item["unsettled_loss_balance"],
            item["remarks"],
        ]
        for item in pool["items"]
    ]
    content, digest = _build_csv_with_bom(headers, csv_rows)
    filename = f"positive-manager-commission-pool-{month_label}.csv"
    audit = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_commission.positive_manager_pool_exported",
        object_type="payroll_commission_pool_export",
        object_id=month_label,
        reason=f"导出 {month_label} 有正提成经理合计样本池",
        export_sha256=digest,
        detail={
            "month": month_label,
            "filename": filename,
            "row_count": len(csv_rows),
        },
        public_action="payroll_commission.positive_manager_pool_exported",
        public_object_type="payroll_commission_ledger",
        public_after={
            "month": month_label,
            "row_count": len(csv_rows),
            "export_sha256": digest,
        },
    )
    return {
        "filename": filename,
        "content_csv": content,
        "row_count": len(csv_rows),
        "export_sha256": digest,
        "audit_log_id": audit.pk,
    }


# ---------------------------------------------------------------------------
# 5. CLI 无明文回放查询辅助函数（严格鉴权，绝不从 assistant 表回放明文载荷）
# ---------------------------------------------------------------------------


def get_commission_import_row(actor, row_id: int) -> dict:
    require_any_payroll_permission(
        actor, PERM_VIEW_COMMISSION_LEDGERS, PERM_MANAGE_COMMISSION_LEDGERS
    )
    row = get_object_or_404(
        PayrollCommissionImportRow.objects.select_related("batch", "person", "loss_alert_ack_by"),
        pk=row_id,
    )
    return _serialize_import_row(row)


def get_commission_confirm_replay(
    actor, *, batch_id: int, superseded_batch_id: int | None, audit_log_id: int
) -> dict:
    require_payroll_permission(actor, PERM_MANAGE_COMMISSION_LEDGERS)
    batch = get_object_or_404(
        PayrollCommissionBatch.objects.select_related("imported_by"), pk=batch_id
    )
    return {
        "month": f"{batch.month.year:04d}-{batch.month.month:02d}",
        "batch": _serialize_batch(batch),
        "superseded_batch_id": superseded_batch_id,
        "audit_log_id": audit_log_id,
    }


def get_pm_loss_entry(actor, entry_id: int) -> dict:
    require_any_payroll_permission(
        actor, PERM_VIEW_COMMISSION_LEDGERS, PERM_MANAGE_COMMISSION_LEDGERS
    )
    entry = get_object_or_404(
        PayrollPmLossMonthlyEntry.objects.select_related("person", "updated_by"), pk=entry_id
    )
    return _serialize_loss_entry(entry)


def get_pm_loss_opening_replay(
    actor, *, batch_id: int | None, audit_log_id: int | None, meta: dict
) -> dict:
    require_payroll_permission(actor, PERM_MANAGE_COMMISSION_LEDGERS)
    if batch_id is not None:
        batch = get_object_or_404(PayrollPmLossOpeningBatch, pk=batch_id)
        return {
            "month": f"{batch.month.year:04d}-{batch.month.month:02d}",
            "batch_id": batch.pk,
            "source_filename": batch.source_filename or "",
            "source_sha256": batch.source_sha256 or "",
            "total_rows": batch.row_count,
            "imported_count": batch.row_count,
            "error_count": 0,
            "total_opening_balance": _money_str(batch.total_opening_balance),
            "errors": [],
            "audit_log_id": audit_log_id,
        }
    return {
        "month": str(meta.get("month") or ""),
        "batch_id": None,
        "source_filename": str(meta.get("source_filename") or ""),
        "source_sha256": str(meta.get("source_sha256") or ""),
        "total_rows": int(meta.get("total_rows") or 0),
        "imported_count": 0,
        "error_count": int(meta.get("error_count") or 0),
        "total_opening_balance": "0.00",
        "errors": [],
        "audit_log_id": None,
    }


def get_commission_calculate_replay(actor, audit_log_id: int) -> dict:
    require_payroll_permission(actor, PERM_MANAGE_COMMISSION_LEDGERS)
    log = get_object_or_404(
        PayrollSensitiveAuditLog,
        pk=audit_log_id,
        action="payroll_commission.final_calculated",
    )
    detail = log.detail_json or {}
    return {
        "month": str(detail.get("month") or ""),
        "batch_id": detail.get("batch_id"),
        "month_working_days": int(detail.get("month_working_days") or 0),
        "result_count": int(detail.get("result_count") or 0),
        "guarantee_hit_count": int(detail.get("guarantee_hit_count") or 0),
        "guarantee_no_project_count": int(detail.get("guarantee_no_project_count") or 0),
        "total_finance_commission": str(detail.get("total_finance_commission") or "0.00"),
        "total_final_commission": str(detail.get("total_final_commission") or "0.00"),
        "positive_manager_pool_count": int(detail.get("positive_manager_pool_count") or 0),
        "audit_log_id": log.pk,
    }


def get_commission_export_replay(actor, audit_log_id: int) -> dict:
    require_any_payroll_permission(
        actor, PERM_VIEW_COMMISSION_LEDGERS, PERM_MANAGE_COMMISSION_LEDGERS
    )
    log = get_object_or_404(
        PayrollSensitiveAuditLog,
        pk=audit_log_id,
        action__in=[
            "payroll_commission.final_exported",
            "payroll_commission.positive_manager_pool_exported",
        ],
    )
    detail = log.detail_json or {}
    return {
        "filename": str(detail.get("filename") or ""),
        "content_csv": "",
        "row_count": int(detail.get("row_count") or 0),
        "export_sha256": log.export_sha256 or "",
        "audit_log_id": log.pk,
    }
