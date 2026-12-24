"""项目利润提成标准 Excel（.xlsx）模板生成与解析：隐藏 JSON 与 SHA-256 校验细节。"""

import base64
import csv
import hashlib
import io
import json
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from urllib.parse import quote
from zipfile import BadZipFile, ZipFile

import openpyxl
from django.http import HttpResponse
from ninja.errors import HttpError
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import ValidationError

from ..schemas_commissions import CommissionAssessment
from .commission_cost_upload import stage_cost_evidence
from .commission_performance import validate_assessment_fields
from .commission_workflow import MANAGE, authorize, period

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_UPLOAD_BYTES = 1024 * 1024
MAX_ZIP_ENTRIES = 256
MAX_UNCOMPRESSED_BYTES = 16 * 1024 * 1024
MAX_COST_ROWS = 2000
MAX_ASSESSMENT_ROWS = 10000
MAX_ABS_NUMBER = Decimal("999999999999")
AUTO_FETCHED_MARKER = "已自动获取"

COST_COLUMNS = (
    ("employee_theory", "员工理论成本"),
    ("part_time", "兼职实际支出"),
    ("overage", "超量提成"),
    ("subsidy", "项目补贴"),
    ("performance", "项目专项绩效"),
    ("other", "其他支出"),
)
COST_HEADER_MAP = {
    "项目名称": "project_name",
    "验收/试标标识（勿修改）": "subject",
    "验收/试标标识": "subject",
    "subject": "subject",
    "项目编号（勿修改）": "project_id",
    "项目编号": "project_id",
    "project_id": "project_id",
    "交付开始日": "period_start",
    "period_start": "period_start",
    "交付结束日": "period_end",
    "period_end": "period_end",
    "核定依据（必填）": "basis",
    "核定依据": "basis",
    "basis": "basis",
    **{label: key for key, label in COST_COLUMNS},
    **{key: key for key, _ in COST_COLUMNS},
}

ASSESSMENT_HEADERS = (
    "员工编号",
    "人员类别",
    "经理岗位系数",
    "经理基础达标分",
    "经理价值举证分",
    "绩效基数",
    "考核系数",
    "绩效金额",
    "本月无项目提成及保底（是/否）",
    "核定依据（必填）",
)
ASSESSMENT_HEADER_MAP = {
    "employee_no": "employee_no",
    "员工编号": "employee_no",
    "工号": "employee_no",
    "kind": "kind",
    "人员类别": "kind",
    "类别": "kind",
    "leverage": "leverage",
    "经理岗位系数": "leverage",
    "base_score": "base_score",
    "经理基础达标分": "base_score",
    "evidence_score": "evidence_score",
    "经理价值举证分": "evidence_score",
    "base_amount": "base_amount",
    "绩效基数": "base_amount",
    "基数": "base_amount",
    "factor": "factor",
    "考核系数": "factor",
    "系数": "factor",
    "amount": "amount",
    "绩效金额": "amount",
    "金额": "amount",
    "no_project_commission": "no_project_commission",
    "无项目提成": "no_project_commission",
    "本月无项目提成及保底（是/否）": "no_project_commission",
    "本月无项目提成及保底": "no_project_commission",
    "basis": "basis",
    "核定依据（必填）": "basis",
    "核定依据": "basis",
    "依据": "basis",
    "备注": "basis",
}
KIND_ALIASES = {
    "MANAGER": "MANAGER",
    "经理": "MANAGER",
    "经理（按平均提成测算）": "MANAGER",
    "STAFF": "STAFF",
    "专员/主管": "STAFF",
    "专员/主管（按基数和系数测算）": "STAFF",
    "专员": "STAFF",
    "主管": "STAFF",
    "NOT_APPLICABLE": "NOT_APPLICABLE",
    "不适用": "NOT_APPLICABLE",
    "不适用职能绩效": "NOT_APPLICABLE",
    "不适用职能绩效（记 0 元）": "NOT_APPLICABLE",
    "PROJECT_ONLY": "PROJECT_ONLY",
    "仅项目提成": "PROJECT_ONLY",
    "仅核对项目提成": "PROJECT_ONLY",
    "仅核对项目提成，不报职能绩效": "PROJECT_ONLY",
    "仅核对项目提成（不报职能绩效）": "PROJECT_ONLY",
}


def _style_header(ws, headers, widths):
    fill = PatternFill("solid", fgColor="E8F1FB")
    font = Font(bold=True, color="1F2937")
    align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.append(list(headers))
    ws.row_dimensions[1].height = 28
    for idx, width in enumerate(widths, 1):
        cell = ws.cell(row=1, column=idx)
        cell.fill = fill
        cell.font = font
        cell.alignment = align
        col_letter = openpyxl.utils.get_column_letter(idx)
        ws.column_dimensions[col_letter].width = width


def _xlsx_response(wb, filename):
    buf = io.BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type=XLSX_MIME)
    resp["Cache-Control"] = "private, no-store"
    resp["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(filename)}"
    return resp


def _cell_text(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float, Decimal)):
        try:
            d = Decimal(str(value))
            text = format(d, "f")
            return text.rstrip("0").rstrip(".") if "." in text else text
        except InvalidOperation:
            return str(value).strip()
    return str(value).strip()


def _normalize_date(raw, row_no, label):
    text = _cell_text(raw).replace("/", "-")
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise HttpError(
            422, f"第 {row_no} 行的「{label}」格式无效，请使用 YYYY-MM-DD 格式"
        ) from None


def _safe_excel_text(value, *, neutralize_formula=False):
    text = ILLEGAL_CHARACTERS_RE.sub("", str(value or ""))[:32767]
    if neutralize_formula and text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        text = "'" + text
    return text


def _append_safe_row(ws, values, *, formula_guard_indices=()):
    row_idx = ws.max_row + 1
    for col_idx, val in enumerate(values, 1):
        if isinstance(val, str):
            text = _safe_excel_text(val, neutralize_formula=(col_idx - 1) in formula_guard_indices)
            cell = ws.cell(row=row_idx, column=col_idx, value=text)
            cell.data_type = "s"
        else:
            ws.cell(row=row_idx, column=col_idx, value=val)


def _read_xlsx_rows(raw, *, max_rows, invalid_msg, overflow_msg):
    try:
        with ZipFile(io.BytesIO(raw)) as zf:
            infos = zf.infolist()
            if (
                len(infos) > MAX_ZIP_ENTRIES
                or sum(item.file_size for item in infos) > MAX_UNCOMPRESSED_BYTES
            ):
                raise ValueError("xlsx zip limits exceeded")
        wb = openpyxl.load_workbook(
            io.BytesIO(raw), read_only=True, data_only=True, keep_links=False
        )
    except (BadZipFile, ValueError, KeyError, TypeError, OSError):
        raise HttpError(422, invalid_msg) from None
    except Exception:
        raise HttpError(422, invalid_msg) from None
    try:
        ws = wb.active
        if ws is None:
            raise HttpError(422, invalid_msg)
        rows = []
        max_non_empty = max_rows + 1
        max_physical = max_rows + 2000
        for physical_idx, row in enumerate(ws.iter_rows(values_only=True), 1):
            if physical_idx > max_physical:
                raise HttpError(422, overflow_msg)
            cells = [_cell_text(cell) for cell in row]
            if any(cells):
                rows.append(cells)
                if len(rows) > max_non_empty:
                    raise HttpError(422, overflow_msg)
        return rows
    finally:
        wb.close()


def _normalize_number(raw, row_no, label):
    text = _cell_text(raw).replace(",", "")
    if not text:
        return None
    try:
        val = Decimal(text)
    except InvalidOperation:
        raise HttpError(422, f"第 {row_no} 行的「{label}」不是有效数字：{text}") from None
    if not val.is_finite():
        raise HttpError(422, f"第 {row_no} 行的「{label}」不是有效数字：{text}")
    if val < 0:
        raise HttpError(422, f"第 {row_no} 行的「{label}」不能为负数")
    if val > MAX_ABS_NUMBER:
        raise HttpError(422, f"第 {row_no} 行的「{label}」超出允许数值范围")
    if isinstance(val.as_tuple().exponent, int) and val.as_tuple().exponent < -8:
        val = val.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)
    out = format(val, "f")
    return out.rstrip("0").rstrip(".") if "." in out else out


def build_cost_evidence_template(actor, month):
    from modules.annotation import services as annotation

    authorize(actor, MANAGE)
    _, start, end = period(month)
    source = annotation.profit_commission_sources(start=start, end_exclusive=end)
    seen = {}
    for row in source["lines"]:
        if row["subject"] not in seen:
            seen[row["subject"]] = row

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "待核定成本表"
    headers = (
        "项目名称",
        "验收/试标标识（勿修改）",
        "项目编号（勿修改）",
        "交付开始日",
        "交付结束日",
        *(label for _, label in COST_COLUMNS),
        "核定依据（必填）",
    )
    widths = (28, 22, 16, 14, 14, 16, 16, 14, 14, 16, 14, 30)
    _style_header(ws, headers, widths)
    for row in seen.values():
        missing = [k for k, v in row["costs"].items() if v is None]
        if not missing:
            continue
        _append_safe_row(
            ws,
            [
                row["project_name"],
                row["subject"],
                row["project_id"],
                row["period_start"] or "",
                row["period_end"] or "",
                *(
                    "" if row["costs"].get(key) is None else AUTO_FETCHED_MARKER
                    for key, _ in COST_COLUMNS
                ),
                "",
            ],
            formula_guard_indices=(0, 1),
        )

    guide = wb.create_sheet("填写说明")
    guide.column_dimensions["A"].width = 88
    for line in (
        f"【{month} 项目利润提成 — 待核定成本模板填写说明】",
        "1. 请仅填写「待核定成本表」工作表中的空白成本项；标注为「已自动获取」的单元格无需修改。",
        (
            "2. 金额按本次验收/试标的完整交付期间填写（不要只填单张发票的分摊额），"
            "支持 0 元，不允许填负数。"
        ),
        (
            "3. 每行均须填写「核定依据（必填）」（例如财务审批单号、成本台账说明等）；"
            "0 元项也须注明依据。"
        ),
        (
            "4. 请勿修改「验收/试标标识（勿修改）」「项目编号（勿修改）」两列，"
            "交付日期请保持 YYYY-MM-DD 格式。"
        ),
        "5. 填写完成后保存为 .xlsx 文件，回到系统页面直接上传即可，无需手工计算或填写任何校验码。",
    ):
        guide.append([line])
    return _xlsx_response(wb, f"{month}-待核定成本模板.xlsx")


def upload_cost_evidence_excel(actor, month, *, uploaded_file, idempotency_key):
    authorize(actor, MANAGE)
    period(month)
    raw = uploaded_file.read(MAX_UPLOAD_BYTES + 1)
    if not raw:
        raise HttpError(422, "上传的 Excel 文件为空，请核对后重新选择")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HttpError(422, "成本 Excel 文件不得超过 1MB")
    rows_iter = _read_xlsx_rows(
        raw,
        max_rows=MAX_COST_ROWS,
        invalid_msg="无法读取该 Excel 文件，请下载最新 .xlsx 模板填写后重新上传",
        overflow_msg=f"单次成本 Excel 最多支持 {MAX_COST_ROWS} 行",
    )
    if len(rows_iter) < 2:
        raise HttpError(422, "成本表格中至少需要包含表头和 1 行有效数据")
    headers = [COST_HEADER_MAP.get(_cell_text(cell), "") for cell in rows_iter[0]]
    required_cols = {"subject", "project_id", "period_start", "period_end", "basis"}
    if not required_cols.issubset(set(headers)):
        raise HttpError(
            422,
            "表头缺少必要列，请使用系统下载的标准成本模板（须包含验收/试标标识、项目编号、交付起止日及核定依据）",
        )

    parsed_rows = []
    for row_idx, values in enumerate(rows_iter[1:], start=2):
        if not any(_cell_text(v) for v in values):
            continue
        rec = {}
        for col_idx, key in enumerate(headers):
            if key and col_idx < len(values):
                rec[key] = values[col_idx]
        subject = _cell_text(rec.get("subject"))
        if not subject:
            raise HttpError(422, f"第 {row_idx} 行缺少「验收/试标标识」，请勿删除模板标识列")
        try:
            pid_dec = Decimal(_cell_text(rec.get("project_id")))
            if (
                not pid_dec.is_finite()
                or pid_dec != pid_dec.to_integral_value()
                or pid_dec <= 0
                or pid_dec >= 2**63
            ):
                raise ValueError
            project_id = int(pid_dec)
        except (InvalidOperation, ValueError, OverflowError):
            raise HttpError(422, f"第 {row_idx} 行的「项目编号」无效，请保持模板原值") from None
        p_start = _normalize_date(rec.get("period_start"), row_idx, "交付开始日")
        p_end = _normalize_date(rec.get("period_end"), row_idx, "交付结束日")
        if p_start > p_end:
            raise HttpError(422, f"第 {row_idx} 行的「交付开始日」晚于「交付结束日」")
        costs = {}
        for key, label in COST_COLUMNS:
            cell_str = _cell_text(rec.get(key))
            if not cell_str or cell_str == AUTO_FETCHED_MARKER:
                continue
            costs[key] = _normalize_number(cell_str, row_idx, label)
        if not costs:
            raise HttpError(422, f"第 {row_idx} 行未填写任何待核定成本金额")
        basis = _cell_text(rec.get("basis"))
        if not basis:
            raise HttpError(422, f"第 {row_idx} 行缺少「核定依据（必填）」")
        parsed_rows.append(
            {
                "subject": subject,
                "project_id": project_id,
                "period_start": p_start,
                "period_end": p_end,
                "costs": costs,
                "basis": basis,
            }
        )
    if not parsed_rows:
        raise HttpError(422, "未读取到有效的待核定成本行，请填写后重新上传")

    canonical = {
        "schema_version": 1,
        "state": "CONFIRMED",
        "salary_month": month,
        "source_ref": "excel-upload",
        "rows": parsed_rows,
    }
    json_bytes = json.dumps(canonical, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    sha256 = hashlib.sha256(json_bytes).hexdigest()
    return stage_cost_evidence(
        actor,
        month,
        idempotency_key=idempotency_key,
        sha256=sha256,
        content_base64=base64.b64encode(json_bytes).decode("ascii"),
    )


def build_assessments_template(actor, month):
    authorize(actor, MANAGE)
    period(month)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "职能绩效模板"
    widths = (16, 16, 15, 16, 16, 14, 12, 14, 24, 30)
    _style_header(ws, ASSESSMENT_HEADERS, widths)

    guide = wb.create_sheet("填写说明")
    guide.column_dimensions["A"].width = 92
    for line in (
        f"【{month} 职能绩效批量导入模板填写说明】",
        "1. 人员类别可选值：经理、专员/主管、不适用、仅项目提成。",
        (
            "2. 选「经理」时，必填：经理岗位系数、经理基础达标分、经理价值举证分；"
            "留空专员/主管相关列。"
        ),
        (
            "3. 选「专员/主管」时，必填：绩效基数、考核系数、绩效金额"
            "（绩效基数 × 考核系数须等于绩效金额）；留空经理相关列。"
        ),
        "4. 选「不适用」或「仅项目提成」时，无需填写上述 6 个数值列，请保持留空。",
        (
            "5. 「本月无项目提成及保底（是/否）」：如该员工本月确认无项目提成及 "
            "Offer 保底请填「是」，否则留空或填「否」。"
        ),
        "6. 每行必须填写「员工编号」和「核定依据（必填）」。",
    ):
        guide.append([line])
    return _xlsx_response(wb, f"{month}-职能绩效导入模板.xlsx")


def _read_matrix(uploaded_file):
    raw = uploaded_file.read(MAX_UPLOAD_BYTES + 1)
    if not raw:
        raise HttpError(422, "上传的文件为空，请核对后重新选择")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HttpError(422, "文件大小不得超过 1MB")
    name = (uploaded_file.name or "").lower()
    if name.endswith(".csv"):
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise HttpError(422, "CSV 文件需使用 UTF-8 编码保存") from None
        matrix = []
        for row in csv.reader(io.StringIO(text)):
            cells = [cell.strip() for cell in row]
            if any(cells):
                matrix.append(cells)
                if len(matrix) > MAX_ASSESSMENT_ROWS + 1:
                    raise HttpError(422, f"单次导入最多支持 {MAX_ASSESSMENT_ROWS:,} 行")
        return matrix
    return _read_xlsx_rows(
        raw,
        max_rows=MAX_ASSESSMENT_ROWS,
        invalid_msg="无法读取该文件，请上传标准 .xlsx 或 UTF-8 .csv 模板文件",
        overflow_msg=f"单次导入最多支持 {MAX_ASSESSMENT_ROWS:,} 行",
    )


def parse_assessments_file(actor, month, *, uploaded_file):
    authorize(actor, MANAGE)
    period(month)
    matrix = _read_matrix(uploaded_file)
    if len(matrix) < 2:
        raise HttpError(422, "表格至少需包含表头和 1 行数据")
    headers = [ASSESSMENT_HEADER_MAP.get(cell.strip(), "") for cell in matrix[0]]
    if "employee_no" not in headers or "basis" not in headers:
        raise HttpError(
            422,
            "表格缺少必要列，请使用系统下载的职能绩效模板（须包含「员工编号」和「核定依据」列）",
        )
    if len(matrix) - 1 > 10000:
        raise HttpError(422, "单次导入最多支持 10,000 行")

    parsed = []
    for row_idx, cells in enumerate(matrix[1:], start=2):
        rec = {}
        for col_idx, key in enumerate(headers):
            if key and col_idx < len(cells) and cells[col_idx].strip():
                rec[key] = cells[col_idx].strip()
        employee_no = rec.get("employee_no", "")
        if not employee_no:
            raise HttpError(422, f"第 {row_idx} 行缺少「员工编号」")
        raw_kind = rec.get("kind", "专员/主管")
        kind = KIND_ALIASES.get(raw_kind) or KIND_ALIASES.get(raw_kind.upper())
        if not kind:
            raise HttpError(
                422,
                f"第 {row_idx} 行的「人员类别」无效（{raw_kind}），"
                "可选：经理、专员/主管、不适用、仅项目提成",
            )
        basis = rec.get("basis", "")
        if not basis:
            raise HttpError(422, f"第 {row_idx} 行缺少「核定依据」")
        flag_raw = rec.get("no_project_commission", "").lower()
        no_proj = flag_raw in {"true", "1", "是", "y", "yes"}
        item = {
            "employee_no": employee_no,
            "kind": kind,
            "no_project_commission": no_proj,
            "basis": basis,
        }
        for num_key, label in (
            ("leverage", "经理岗位系数"),
            ("base_score", "经理基础达标分"),
            ("evidence_score", "经理价值举证分"),
            ("base_amount", "绩效基数"),
            ("factor", "考核系数"),
            ("amount", "绩效金额"),
        ):
            if num_key in rec:
                item[num_key] = _normalize_number(rec[num_key], row_idx, label)
        try:
            validate_assessment_fields(item)
            validated = CommissionAssessment.model_validate(item).model_dump(mode="json")
        except HttpError as exc:
            raise HttpError(exc.status_code, f"第 {row_idx} 行：{exc.message}") from None
        except ValidationError:
            raise HttpError(422, f"第 {row_idx} 行数值格式无效，请核对后重新上传") from None
        parsed.append(validated)
    return {"rows": parsed}
