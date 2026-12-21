"""个税、公积金预检专用只读入口；文件只在内存中打开，不按用户文件名访问路径。"""

import warnings
from dataclasses import dataclass, field
from enum import StrEnum
from io import BytesIO, StringIO
from pathlib import PurePath
from unicodedata import normalize
from zipfile import ZipFile

import xlrd
from openpyxl import load_workbook

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_EXPANDED_BYTES = 24 * 1024 * 1024
MAX_ROWS = 5000  # 包含标题、空行及表尾；同时限制稀疏行号。
MAX_COLUMNS = 52
MAX_CELL_CHARS = 4096
_OLE = bytes.fromhex("d0cf11e0a1b11ae1")
_BAD_CELL = object()


class ImportProblem(ValueError):
    """参数只能是本模块组定义的固定错误码，不传入单元格值或底层异常。"""


class Template(StrEnum):
    TAX_A = "TAX_A"
    TAX_B1 = "TAX_B1"
    TAX_B2 = "TAX_B2"
    TAX_B3 = "TAX_B3"
    FUND_CHONGQING = "FUND_CHONGQING"
    FUND_CHENGDU = "FUND_CHENGDU"


@dataclass(frozen=True, slots=True)
class TemplateSheet:
    template: Template
    rows: tuple[tuple, ...] = field(repr=False)
    # Excel 行号从 1 开始；金额的动态列索引从 0 开始。
    first_data_row: int
    remuneration_index: int | None = None


_TAX_A_SHEET = "个人所得税扣缴申报表"
_XLSX_SHEETS = {
    "正常工资明细表": Template.TAX_B1,
    "劳务报酬（一般劳务、其他劳务）": Template.TAX_B2,
    "Sheet1": Template.TAX_B3,
    "缴存人信息列表": Template.FUND_CHENGDU,
}
_CQ_HEADERS = (
    "序号",
    "职工账号",
    "",
    "职工姓名",
    "证件号码",
    "账户状态",
    "缴存基数(元)",
    "月缴存额(元)",
    "单位月缴存额(元)",
    "个人月缴存额(元)",
    "账户余额（元）",
    "单位缴存比例(%)",
    "职工缴存比例(%)",
    "联名卡银行",
    "联名卡号",
    "绑定手机",
    "是否公贷",
    "是否冻结",
    "是否可在线提取公贷",
    "是否可在线提取商贷",
)
_CD_HEADERS = (
    "单位客户号",
    "单位名称",
    "个人客户号",
    "缴存人姓名",
    "缴存人证件类型",
    "缴存人证件号码",
    "缴存人手机号码",
    "缴存状态",
    "缴至年月",
    "应缴年月",
    "申报的缴存基数",
    "核定的缴存基数",
    "单位缴存比例（%）",
    "个人缴存比例（%）",
    "单位月缴存额",
    "个人月缴存额",
    "月缴存额合计",
    "设立日期",
)
# 仅登记 §4.5 实证给出的列。两类劳务结果表的收入与所得项目列位置相反。
_TAX_HEADERS = {
    Template.TAX_A: (52, 5, 7, {1: "姓名", 3: "身份证件号码", 50: "应补/退税额"}),
    Template.TAX_B1: (35, 3, 4, {1: "姓名", 3: "证件号码", 32: "应补（退）税额"}),
    Template.TAX_B2: (11, 3, 3, {1: "姓名", 4: "所得项目", 8: "应（补）退税额"}),
    Template.TAX_B3: (17, 3, 3, {1: "姓名", 3: "所得项目", 14: "应补（退）税额"}),
}


def _label(value: object) -> str:
    if value is None:
        return ""
    return "".join(normalize("NFKC", value).split()) if isinstance(value, str) else "�"


def blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _bounded_rows(values) -> tuple[tuple, ...]:
    rows = []
    for number, row in enumerate(values, 1):
        if number > MAX_ROWS or len(row) > MAX_COLUMNS:
            raise ImportProblem("sheet_dimensions_exceeded")
        if any(isinstance(cell, str) and len(cell) > MAX_CELL_CHARS for cell in row):
            raise ImportProblem("cell_size_exceeded")
        rows.append(tuple(row))
    while rows and all(blank(value) for value in rows[-1]):
        rows.pop()
    return tuple(rows)


def _validate_headers(template: Template, rows: tuple[tuple, ...]) -> TemplateSheet:
    if template in (Template.FUND_CHONGQING, Template.FUND_CHENGDU):
        cq = template == Template.FUND_CHONGQING
        n, headers = (3, _CQ_HEADERS) if cq else (2, _CD_HEADERS)
        if len(rows) < n or tuple(map(_label, rows[n - 1])) != tuple(map(_label, headers)):
            raise ImportProblem("header_mismatch")
        width = len(headers)
        sheet = TemplateSheet(template, rows, n + 1)
    else:
        width, start, end, fixed = _TAX_HEADERS[template]
        headers = [tuple(map(_label, row)) for row in rows[start - 1 : end]]
        if len(headers) != end - start + 1 or max(map(len, headers)) != width:
            raise ImportProblem("header_mismatch")
        for index, label in fixed.items():
            positions = {
                col for row in headers for col, text in enumerate(row) if text == _label(label)
            }
            # 两层/三层表头的分组标题不能冒充真正的明细列名；纵向合并的空格除外。
            leaf = next(
                (row[index] for row in reversed(headers) if len(row) > index and row[index]), None
            )
            if positions != {index} or leaf != _label(label):
                raise ImportProblem("header_mismatch")
        remuneration = None
        if template in (Template.TAX_B2, Template.TAX_B3):
            positions = [col for col, text in enumerate(headers[0]) if text == "劳务报酬"]
            remuneration = 3 if template == Template.TAX_B2 else 4
            if positions != [remuneration]:
                raise ImportProblem("remuneration_header_unconfirmed")
        first = end + 1
        if template == Template.TAX_A:
            if (
                len(rows) < 8
                or len(rows[7]) != 52
                or not all(
                    not isinstance(value, bool) and (value == i or value == str(i))
                    for i, value in enumerate(rows[7], 1)
                )
            ):
                raise ImportProblem("column_number_row_mismatch")
            first = 9
        sheet = TemplateSheet(template, rows, first, remuneration)
    if any(any(not blank(v) for v in row[width:]) for row in rows):
        raise ImportProblem("unexpected_column")
    return sheet


def _check_zip(content: bytes) -> None:
    with ZipFile(BytesIO(content)) as archive:
        parts = archive.infolist()
        if len(parts) > 256 or sum(part.file_size for part in parts) > MAX_EXPANDED_BYTES:
            raise ImportProblem("archive_limit_exceeded")
        names = set(archive.namelist())
        if len(names) != len(parts) or "[Content_Types].xml" not in names:
            raise ImportProblem("invalid_workbook")
        for part in parts:
            name = part.filename.lower()
            if part.flag_bits & 1 or name.endswith("vbaproject.bin"):
                raise ImportProblem("unsupported_workbook_content")
            if name.endswith((".xml", ".rels")):
                # 兼容 UTF-16/32 字节序；本用途的 OOXML 不需要 DTD 或自定义实体。
                xml = archive.read(part).replace(b"\x00", b"")
                if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
                    raise ImportProblem("unsupported_workbook_content")
                if name == "[content_types].xml" and (
                    b"spreadsheetml.sheet.main+xml" not in xml or b"macroEnabled" in xml
                ):
                    raise ImportProblem("unsupported_workbook_content")


def _looks_like_tax_b3(rows: tuple[tuple, ...]) -> bool:
    markers = {"姓名", "所得项目", "劳务报酬", "应补（退）税额", "应（补）退税额"}
    for row in rows[:5]:
        for cell in row:
            if isinstance(cell, str) and cell.strip() in markers:
                return True
    return False


def _read_xlsx(content: bytes) -> TemplateSheet:
    _check_zip(content)
    book = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
    try:
        if len(book.sheetnames) > 16:
            raise ImportProblem("sheet_count_exceeded")
        # 不能因另一工作表可识别而忽略同文件中表头已损坏的目标工作表；
        # 但若同文件已有明确命名模板工作表，且默认 Sheet1 无任何税表表头特征，则忽略该附带 Sheet1。
        candidates: list[tuple[str, Template, tuple[tuple, ...]]] = []
        for ws in book.worksheets:
            title = ws.title.strip()
            template = _XLSX_SHEETS.get(title)
            if template is None:
                continue
            if (ws.max_row or 0) > MAX_ROWS or (ws.max_column or 0) > MAX_COLUMNS:
                raise ImportProblem("sheet_dimensions_exceeded")
            ws.reset_dimensions()  # 不信任文件声明的过小范围，以实际行列再次检查。
            rows = _bounded_rows(
                tuple(_BAD_CELL if cell.data_type in {"e", "f"} else cell.value for cell in row)
                for row in ws.iter_rows()
            )
            if rows:
                candidates.append((title, template, rows))
        has_named_sheet = any(title != "Sheet1" for title, _, _ in candidates)
        found = []
        for title, template, rows in candidates:
            if has_named_sheet and title == "Sheet1" and not _looks_like_tax_b3(rows):
                continue
            found.append(_validate_headers(template, rows))
            if len(found) > 1:
                raise ImportProblem("ambiguous_template")
        if not found:
            raise ImportProblem("unknown_template")
        return found[0]
    finally:
        book.close()


def _read_xls(content: bytes) -> TemplateSheet:
    with StringIO() as diagnostics:
        book = xlrd.open_workbook(
            file_contents=content, on_demand=True, ragged_rows=True, logfile=diagnostics
        )
        try:
            if not 1 <= book.nsheets <= 16:
                raise ImportProblem("sheet_count_exceeded")
            found = []
            failure = "unknown_template"
            for index, name in enumerate(book.sheet_names()):
                if name.strip() == _TAX_A_SHEET:
                    template = Template.TAX_A
                elif index == 0:
                    template = Template.FUND_CHONGQING
                else:
                    continue
                ws = book.sheet_by_index(index)
                if ws.nrows > MAX_ROWS or ws.ncols > MAX_COLUMNS:
                    raise ImportProblem("sheet_dimensions_exceeded")
                rows = _bounded_rows(
                    tuple(
                        cell.value
                        if cell.ctype in {xlrd.XL_CELL_NUMBER, xlrd.XL_CELL_TEXT}
                        else None
                        if cell.ctype in {xlrd.XL_CELL_BLANK, xlrd.XL_CELL_EMPTY}
                        else _BAD_CELL
                        for cell in ws.row(r)
                    )
                    for r in range(ws.nrows)
                )
                try:
                    found.append(_validate_headers(template, rows))
                except ImportProblem as exc:
                    if template == Template.TAX_A:
                        raise
                    # 税 A 不一定在首表；无重庆表头的封面不当作公积金明细。
                    failure = str(exc)
            if len(found) != 1:
                raise ImportProblem("ambiguous_template" if found else failure)
            return found[0]
        finally:
            book.release_resources()


def read_template(filename: str, content: bytes) -> TemplateSheet:
    if not isinstance(content, bytes) or not 0 < len(content) <= MAX_FILE_BYTES:
        raise ImportProblem("file_size_invalid")
    ext = PurePath(filename).suffix.lower()
    if ext not in {".xlsx", ".xls"}:
        raise ImportProblem("unsupported_extension")
    if content.startswith(_OLE):
        from .filing_templates import is_filing_template

        if is_filing_template(content):
            raise ImportProblem("filing_template_instead_of_result")
    signature = b"PK\x03\x04" if ext == ".xlsx" else _OLE
    if not content.startswith(signature):
        raise ImportProblem("file_format_mismatch")
    try:
        with warnings.catch_warnings(action="ignore", category=UserWarning):
            return _read_xlsx(content) if ext == ".xlsx" else _read_xls(content)
    except ImportProblem:
        raise
    except Exception:
        # 第三方异常可能包含证件、金额或单元格原文；只在此输入边界归一化。
        raise ImportProblem("invalid_workbook") from None
