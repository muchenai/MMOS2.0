"""标准补发表 V1。仅读取静态单元格，原 Excel 公式只作为旁证，不求值、不取缓存。"""

import re
import warnings
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePath

from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from .statutory_import_workbooks import _check_zip

SHEET = "标准补发表"
GUIDE = "填写说明"
MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_BYTES = 1024 * 1024
MAX_ROWS = 500
FIELDS = (
    ("工资归属月", "必填文本 YYYY-MM，所有行必须等于导入时选中的工资月。"),
    ("人员ID", "与员工编号至少填一项；两项均填须属于同一人。长 ID 请填完整文本。"),
    ("员工编号", "按完整文本精确匹配，保留前导零、大小写；不得填姓名。"),
    ("证件号码", "可不填。若填写须为完整文本，并与该人员薪资证件一致；不按证件另找人员。"),
    ("预期调整版本", "必填整数：无调整填 0，已有调整填月薪试算行详情的版本号；过期须重新核对。"),
    ("AR补发金额", "必填非负金额，最多两位小数；没有补发明确填 0，不能使用 Excel 公式或缓存值。"),
    ("AR已核四则", "非零必填。不带等号，以具体数字、括号及四则运算精确算出 AR，例如 (45+5)/2。"),
    ("AR原Excel公式", "选填。与源表一致的含等号公式，仅留档，不执行；不能代替已核四则。"),
    ("AS补发应报税金额", "必填非负金额，最多两位小数；没有应报税补发明确填 0。此项不等于 AR。"),
    ("AS已核四则", "非零必填。不带等号，例如 10+2.50；结果须与 AS 金额逐分一致。"),
    ("AS原Excel公式", "选填。同 AR 原公式，只作来源证据，不依赖 Excel 计算结果。"),
    ("核对事由", "必填，最多 500 字；请勿填写证件、卡号等敏感信息。"),
)
HEADERS = tuple(label for label, _ in FIELDS)


def template_bytes():
    book = Workbook()
    sheet = book.active
    sheet.title = SHEET
    sheet.append(HEADERS)
    sheet.freeze_panes = "A2"
    for i, (header, _) in enumerate(FIELDS, 1):
        column = sheet.column_dimensions[get_column_letter(i)]
        column.width = max(18, len(header) * 2 + 3)
        column.number_format = "@"
        sheet.cell(2, i).number_format = "@"
        sheet.cell(1, i).font = Font(bold=True)
    guide = book.create_sheet(GUIDE)
    guide.append(("字段", "填写规则（标准补发表 V1）"))
    for field in FIELDS:
        guide.append(field)
    guide.append(
        (
            "整批规则",
            f"仅收 .xlsx，最多 {MAX_ROWS} 行、1 MiB；每个工资月每人一行。任一行有误整批不写入。",
        )
    )
    guide.append(
        ("调整边界", "仅更新 AR 和 AS，保留待岗补贴 AM、离职赔偿 AQ 及其审批依据、扣款 AT。")
    )
    guide.column_dimensions["A"].width = 25
    guide.column_dimensions["B"].width = 105
    with BytesIO() as output:
        book.save(output)
        return output.getvalue()


@dataclass(frozen=True, slots=True, repr=False)
class ArrearsRow:
    number: int
    person_id: int | None
    employee_no: str
    document: str
    version: int
    ar: str
    ar_checked: str
    ar_original: str
    taxable: str
    as_checked: str
    as_original: str
    reason: str


def row_error(n, issue, status=422):
    # issue 仅使用领域固定文案，不拼接上传者输入、库异常或单元格原文。
    return HttpError(status, f"第 {n} 行：{issue}")


@sensitive_variables()
def _row(n, cells, month):
    def text(i):
        value = cells[i]
        if value is None:
            return ""
        if not isinstance(value, str):
            raise row_error(n, f"{HEADERS[i]}必须填写文本")
        return value

    def integer(i, lower, upper):
        value = cells[i]
        if type(value) is int and value > 999_999_999_999_999:
            raise row_error(n, f"{HEADERS[i]}过长，须使用完整文本以免 Excel 丢失精度")
        if not re.fullmatch(r"0|[1-9][0-9]{0,18}", str(value)) or not lower <= int(value) <= upper:
            raise row_error(n, f"{HEADERS[i]}须为范围内的整数")
        return int(value)

    def amount(i):
        if type(cells[i]) not in (str, float, int):
            raise row_error(n, f"{HEADERS[i]}须明确填写非负金额或 0")
        return str(cells[i])

    def original(i):
        value = text(i)
        if value and (not value.startswith("=") or len(value) > 1024 or "\x00" in value):
            raise row_error(n, f"{HEADERS[i]}应是以等号开头、最多 1024 字的来源公式")
        return value

    if cells[0] != month:
        raise row_error(n, "工资归属月与本次导入月份不一致，或未按 YYYY-MM 填写文本")
    pid = None if cells[1] in (None, "") else integer(1, 1, 2**63 - 1)
    no, doc = text(2), text(3)
    if (not pid and not no) or no != no.strip() or len(no) > 64 or "\x00" in no:
        raise row_error(n, "须提供人员 ID 或准确的文本工号")
    if doc and (
        not re.fullmatch(r"[A-Za-z0-9]{8,32}", doc) or re.fullmatch(r"[0-9]+[Ee][0-9]+", doc)
    ):
        raise row_error(n, "证件号码须为未经遮挡或科学计数转换的完整文本")
    return ArrearsRow(
        n,
        pid,
        no,
        doc,
        integer(4, 0, 2_147_483_646),
        amount(5),
        text(6),
        original(7),
        amount(8),
        text(9),
        original(10),
        text(11),
    )


@sensitive_variables()
def upload_bytes(upload):
    if not upload or PurePath(upload.name or "").suffix.lower() != ".xlsx":
        raise HttpError(422, "请使用标准 .xlsx 补发表")
    if getattr(upload, "size", 0) > MAX_BYTES:
        raise HttpError(422, "标准补发表不得超过 1 MiB")
    raw = upload.read(MAX_BYTES + 1)
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES or not raw.startswith(b"PK\x03\x04"):
        raise HttpError(422, "文件大小或格式不符合标准 .xlsx 补发表")
    return raw


@sensitive_variables()
def parse_rows(raw, month):
    try:
        _check_zip(raw)  # 与薪税导入共用 OOXML 压缩包边界，不允许宏或 DTD。
        with warnings.catch_warnings(action="ignore", category=UserWarning):
            book = load_workbook(BytesIO(raw), read_only=True, data_only=False, keep_links=False)
        try:
            if SHEET not in book.sheetnames or set(book.sheetnames) - {SHEET, GUIDE}:
                raise HttpError(422, "工作簿须包含标准补发表，不接受其他数据工作表")
            ws = book[SHEET]
            if (ws.max_column or 0) > len(HEADERS) or (ws.max_row or 0) > MAX_ROWS + 1:
                raise HttpError(422, "补发表行列超出标准范围")
            ws.reset_dimensions()  # 不以文件自报尺寸截断数据。
            rows = ws.iter_rows()
            if tuple(c.value for c in next(rows, ())) != HEADERS:
                raise HttpError(422, "标准补发表表头或顺序不符，请重新下载模板")
            out = []
            for n, row in enumerate(rows, 2):
                if n > MAX_ROWS + 1 or len(row) > len(HEADERS):
                    raise row_error(n, "补发表行列超出标准范围")
                if any(
                    c.data_type == "e" or (c.data_type == "f" and i not in (7, 10))
                    for i, c in enumerate(row)
                ):
                    raise row_error(
                        n, "金额和已核四则不能使用 Excel 公式或错误值；原公式只填入原 Excel 公式栏"
                    )
                values = [cell.value for cell in row]
                if any(v is not None and v != "" for v in values):
                    out.append(_row(n, values + [None] * (len(HEADERS) - len(values)), month))
            if not out:
                raise HttpError(422, "补发表没有数据行")
            return out
        finally:
            book.close()
    except HttpError:
        raise
    except Exception:
        # 不把解析库可能携带的单元格、文件名或证件带入日志、回执。
        raise HttpError(422, "标准补发表损坏、包含不受支持的内容或超出安全读取范围") from None
