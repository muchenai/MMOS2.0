"""以财务批准的四份空白 BIFF8 模板为底稿，保留表头、批注、数据验证和隐藏说明页。"""

from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
from struct import error as StructError
from struct import pack, pack_into, unpack_from

import xlrd
from xlrd.compdoc import CompDoc, CompDocError
from xlwt.BIFFRecords import LabelSSTRecord, NumberRecord, SharedStringTable
from xlwt.CompoundDoc import XlsDoc

TEMPLATES = {
    "工资薪金": "wages.xls",
    "连续劳务": "cumulative.xls",
    "非连续劳务": "labor.xls",
    "一次性补偿": "compensation.xls",
}
DIRECTORY = Path(__file__).resolve().parents[1] / "filing_templates"


@lru_cache(maxsize=4)
def _template(kind):
    content = (DIRECTORY / TEMPLATES[kind]).read_bytes()
    book = xlrd.open_workbook(file_contents=content, formatting_info=True)
    sheet, notes = book.sheets()
    labels = notes.col_values(0)
    start = labels.index("证照类型填写范围") + 1
    types = tuple(
        name for name in labels[start : labels.index("金额栏数据格式填写说明")] if name.strip()
    )
    projects = tuple(labels[4:7]) if kind in ("连续劳务", "非连续劳务") else ()
    return content, tuple(sheet.row_values(0)), types, projects


PROJECTS = {kind: list(_template(kind)[3]) for kind in ("连续劳务", "非连续劳务")}
DOCUMENT_TYPES = _template("工资薪金")[2]


def template_digest(kind):
    return sha256(_template(kind)[0]).hexdigest()


def is_filing_template(content: bytes) -> bool:
    """只识别首张业务表的完整表头。解析失败交原有上传校验处理。"""
    if not content.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
        return False
    try:
        with xlrd.open_workbook(file_contents=content, on_demand=True, logfile=StringIO()) as book:
            if not book.nsheets:
                return False
            first = book.sheet_by_index(0)
            if not first.nrows:
                return False
            headers = tuple(first.row_values(0))
            return any(headers == _template(k)[1] for k in TEMPLATES)
    except (
        xlrd.XLRDError,
        IndexError,
        ValueError,
        TypeError,
        AssertionError,
        StructError,
        CompDocError,
    ):
        return False


def _records(stream, start):
    while True:
        code, size = unpack_from("<HH", stream, start)
        end = start + 4 + size
        yield code, stream[start:end]
        if code == 0x000A:  # EOF
            return
        start = end


def render_filing(kind: str, rows: list[list]) -> bytes:
    """只拼装随版本发布的两页原件，不允许上传文件参与二进制拼装。

    xlwt 普通 Workbook 重建会丢失 E1 批注。保留原件的工作表记录，用
    xlwt 写单元格、共享字符串及复合文档，重算两个 BOUNDSHEET 偏移。
    """
    if not rows or len(rows) > 65535:
        raise ValueError("申报文件明细须为 1 至 65535 行")
    raw, headers, _, _ = _template(kind)
    book = xlrd.open_workbook(file_contents=raw, formatting_info=True)
    stream = CompDoc(raw, logfile=StringIO()).get_named_stream("Workbook")
    globals_ = list(_records(stream, 0))
    offsets = [unpack_from("<I", rec, 4)[0] for code, rec in globals_ if code == 0x85]
    strings = SharedStringTable("utf8")
    sheets = []
    for sheet_index, start in enumerate(offsets):
        sheet = book.sheet_by_index(sheet_index)
        buf = BytesIO()
        for code, rec in _records(stream, start):
            if code in (0x20B, 0xD7):  # INDEX、DBCELL 是指向原始数据块的可选索引。
                continue
            if sheet_index == 0:
                if code in (0x201, 0xBE):  # BLANK / MULBLANK 预留空行
                    continue
                if code == 0x208 and unpack_from("<H", rec, 4)[0] != 0:
                    continue
                if code == 0x200:  # DIMENSIONS 的结束行不含尾行。
                    rec = rec[:8] + pack("<I", len(rows) + 1) + rec[12:]
            if code == 0xFD:
                r, c, style = unpack_from("<HHH", rec, 4)
                idx = strings.add_str(sheet.cell_value(r, c))
                rec = LabelSSTRecord(r, c, style, idx).get()
            buf.write(rec)
            if sheet_index == 0 and code == 0xFD and c == len(headers) - 1:
                for row_no, values in enumerate(rows, 1):
                    for col, value in enumerate(values):
                        if value in (None, ""):
                            continue
                        xf = sheet.colinfo_map[col].xf_index
                        if isinstance(value, Decimal):
                            record = NumberRecord(row_no, col, xf, float(value))
                        else:
                            record = LabelSSTRecord(row_no, col, xf, strings.add_str(value))
                        buf.write(record.get())
        sheets.append(buf.getvalue())
    data = bytearray()
    pointers = []
    for code, rec in globals_:
        if code == 0xFF:  # EXTSST 旧字符串索引
            continue
        if code == 0x85:
            pointers.append(len(data) + 4)
        data.extend(strings.get_biff_record() if code == 0xFC else rec)
    for offset, sheet_data in zip(pointers, sheets, strict=True):
        pack_into("<I", data, offset, len(data))
        data.extend(sheet_data)
    result = BytesIO()
    XlsDoc().save(result, bytes(data))
    return result.getvalue()
