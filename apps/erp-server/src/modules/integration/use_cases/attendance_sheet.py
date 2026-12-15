"""Read a selected attendance subtable with consistent, immutable source evidence."""

import hashlib
import json

from ..attendance_headers import parse_attendance_values
from ..dto.project_tables import ProjectTableSnapshot, ProjectTableSourceError
from ..feishu.table_client import FeishuTableClient, segment
from .project_tables import _column, _id, _sheets, _validate_values, fail


def _parse(values):
    return parse_attendance_values(values)


def _revision(value):
    if isinstance(value, bool) or not isinstance(value, (str, int)) or str(value).strip() == "":
        fail("source_revision_changed")
    return str(value)


def _sheet_metadata(client, locator):
    _id(locator.document_id)
    _id(locator.table_id)
    sheets = _sheets(client, locator.document_id)
    if any(not isinstance(sheet, dict) for sheet in sheets):
        fail("upstream_invalid")
    found = [sheet for sheet in sheets if sheet.get("sheet_id") == locator.table_id]
    if len(found) != 1:
        fail("sheet_not_found")
    return found[0]


def read_attendance_sheet_source(locator):
    """Read SHEETS only. No writes, employee matching, or business-value coercion."""
    if locator.kind != "SHEETS":
        fail("unsupported_source")
    with FeishuTableClient() as client:
        metadata = _sheet_metadata(client, locator)
        grid = metadata.get("grid_properties")
        if not isinstance(grid, dict):
            fail("upstream_invalid")
        count, columns = grid.get("row_count"), grid.get("column_count")
        if (
            isinstance(count, bool)
            or isinstance(columns, bool)
            or not isinstance(count, int)
            or not isinstance(columns, int)
            or not 1 <= count <= 100000
            or not 1 <= columns <= 1000
            or count * columns > 1000000
        ):
            fail("source_too_large")
        revision = None

        def read_range(start, stop):
            nonlocal revision
            span = f"{locator.table_id}!A{start}:{_column(columns)}{stop}"
            data = client.get(
                f"sheets/v2/spreadsheets/{segment(locator.document_id)}/values/{segment(span)}",
                {"valueRenderOption": "ToString"},
            )
            value_range = data.get("valueRange")
            if not isinstance(value_range, dict):
                fail("upstream_invalid")
            if value_range.get("range") != span:
                fail("incomplete_source")
            current_revision = _revision(value_range.get("revision"))
            if revision is not None and revision != current_revision:
                fail("source_revision_changed")
            revision = current_revision
            block = value_range.get("values")
            _validate_values(block)
            if len(block) > stop - start + 1 or any(len(row) > columns for row in block):
                fail("upstream_invalid")
            # Sheets may omit trailing blank rows. Preserve their absolute positions.
            return block + [[] for _ in range(stop - start + 1 - len(block))]

        values = []
        for start in range(1, count + 1, 1000):
            values.extend(read_range(start, min(start + 999, count)))
        read_range(1, 1)
        after = _sheet_metadata(client, locator)
    if after.get("grid_properties") != grid:
        fail("source_revision_changed")
    headers, rows = _parse(values)
    # Hash the raw selected grid, including instruction rows and positional blanks.
    # Serialization is local only; never log the underlying attendance contents.
    content = json.dumps(values, ensure_ascii=False, separators=(",", ":"), default=str)
    return ProjectTableSnapshot(
        headers,
        rows,
        True,
        "SOURCE",
        (),
        revision=revision,
        content_digest=hashlib.sha256(content.encode("utf-8")).hexdigest(),
    )


def _extract_hidden_from_xlsx(
    xlsx_bytes: bytes, *, sheet_title: str
) -> tuple[list[int], list[int]]:
    """从飞书导出的 .xlsx 工作簿解析目标工作表的全部隐藏行号与隐藏列号（1-based）。"""
    from io import BytesIO
    from zipfile import BadZipFile

    import openpyxl
    from openpyxl.utils import column_index_from_string
    from openpyxl.utils.exceptions import InvalidFileException

    try:
        wb = openpyxl.load_workbook(BytesIO(xlsx_bytes), read_only=False, data_only=True)
    except (BadZipFile, InvalidFileException, ValueError, KeyError, OSError, EOFError) as exc:
        raise ProjectTableSourceError("export_xlsx_invalid") from exc
    try:
        ws = None
        if sheet_title and sheet_title in wb.sheetnames:
            ws = wb[sheet_title]
        elif len(wb.sheetnames) == 1:
            ws = wb[wb.sheetnames[0]]
        else:
            # 容错：去除首尾空白精确匹配工作表名
            cleaned_target = (sheet_title or "").strip()
            for name in wb.sheetnames:
                if name.strip() == cleaned_target:
                    ws = wb[name]
                    break
        if ws is None:
            raise ProjectTableSourceError("export_sheet_not_found")

        hidden_rows: set[int] = set()
        for row_idx, dim in ws.row_dimensions.items():
            if getattr(dim, "hidden", False) is True and isinstance(row_idx, int) and row_idx >= 1:
                hidden_rows.add(row_idx)

        hidden_cols: set[int] = set()
        for col_key, dim in ws.column_dimensions.items():
            if getattr(dim, "hidden", False) is not True:
                continue
            col_min = getattr(dim, "min", None)
            col_max = getattr(dim, "max", None)
            if isinstance(col_min, int) and isinstance(col_max, int) and 1 <= col_min <= col_max:
                for idx in range(col_min, min(col_max, col_min + 200) + 1):
                    hidden_cols.add(idx)
            elif isinstance(col_key, str) and col_key.isalpha():
                hidden_cols.add(column_index_from_string(col_key))
        return sorted(hidden_rows), sorted(hidden_cols)
    finally:
        wb.close()


def inspect_attendance_sheet_structure(locator, *, transport=None) -> dict:
    """只读读取飞书考勤源表的表头第 3 行（A3–J3）与全部隐藏行/隐藏列（无论是否含数据）。

    - 表头第 3 行直接经飞书 Sheets v2 values 接口读取；
    - 隐藏行与隐藏列通过飞书云文档导出 .xlsx 并以 openpyxl 解析 row_dimensions/column_dimensions；
    - 若导出或读取失败，绝不静默返回空列表，而是显式返回 FAILED 状态与错误码供预检输出人工核查警告。
    """
    if locator.kind != "SHEETS":
        fail("unsupported_source")
    with FeishuTableClient(transport=transport) as client:
        metadata = _sheet_metadata(client, locator)
        spreadsheet_title = ""
        try:
            meta_v2 = client.get(f"sheets/v2/spreadsheets/{segment(locator.document_id)}/metainfo")
        except ProjectTableSourceError:
            meta_v2 = {}
        props = meta_v2.get("properties") if isinstance(meta_v2, dict) else None
        if isinstance(props, dict):
            spreadsheet_title = str(props.get("title") or "")
        sheet_title = str(metadata.get("title") or locator.table_id)
        grid = (
            metadata.get("grid_properties")
            if isinstance(metadata.get("grid_properties"), dict)
            else {}
        )
        col_count = int(grid.get("column_count") or 10)
        col_count = max(10, min(col_count, 50))

        header_row: list[object] | None = None
        header_scan_status = "OK"
        header_scan_error = ""
        try:
            span = f"{locator.table_id}!A3:{_column(col_count)}3"
            data = client.get(
                f"sheets/v2/spreadsheets/{segment(locator.document_id)}/values/{segment(span)}",
                {"valueRenderOption": "ToString"},
            )
            vr = data.get("valueRange") if isinstance(data, dict) else None
            vals = vr.get("values") if isinstance(vr, dict) else None
            if isinstance(vals, list) and vals and isinstance(vals[0], list):
                header_row = vals[0]
            else:
                header_row = None
                header_scan_status = "FAILED"
                header_scan_error = "header_row_empty"
        except ProjectTableSourceError as exc:
            header_row = None
            header_scan_status = "FAILED"
            header_scan_error = str(exc)

        hidden_rows: list[int] = []
        hidden_cols: list[int] = []
        hidden_scan_status = "OK"
        hidden_scan_error = ""
        try:
            xlsx_bytes = client.export_spreadsheet_xlsx(
                locator.document_id,
                poll_interval=0.0 if transport is not None else 0.5,
            )
            hidden_rows, hidden_cols = _extract_hidden_from_xlsx(
                xlsx_bytes, sheet_title=sheet_title
            )
        except ProjectTableSourceError as exc:
            hidden_scan_status = "FAILED"
            hidden_scan_error = str(exc)

    return {
        "document_id": locator.document_id,
        "table_id": locator.table_id,
        "spreadsheet_title": spreadsheet_title or locator.document_id,
        "sheet_title": sheet_title,
        "header_row": header_row,
        "header_scan_status": header_scan_status,
        "header_scan_error": header_scan_error,
        "hidden_rows": hidden_rows,
        "hidden_columns": hidden_cols,
        "hidden_scan_status": hidden_scan_status,
        "hidden_scan_error": hidden_scan_error,
    }
