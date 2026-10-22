"""Read a selected attendance subtable with consistent, immutable source evidence."""

import hashlib
import json
import re

from ..dto.project_tables import ATTENDANCE_COLUMNS, ProjectTableRow, ProjectTableSnapshot
from ..feishu.table_client import FeishuTableClient, segment
from .project_tables import _column, _id, _sheets, _validate_values, fail

_KEY_COLUMNS = {"员工编号", "成员", "项目编号", "所在项目"}


def _normalize_header(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        return None
    name = re.sub(r"[\s*＊]", "", value).translate(str.maketrans("()", "（）"))
    aliases = {
        "其他额外发放金额（如有，请在I列备注）": ATTENDANCE_COLUMNS[9],
        "其他额外发放金额（如有，请在K列备注）": ATTENDANCE_COLUMNS[9],
    }
    return aliases.get(name, name)


def _parse(values):
    # The template has instruction rows; recognize only explicit business column names.
    candidates = []
    for index, row in enumerate(values[:100]):
        names = [_normalize_header(value) for value in row]
        score = len(set(names).intersection(ATTENDANCE_COLUMNS))
        if score:
            candidates.append((score, index, names))
    if not candidates:
        fail("attendance_headers_not_found")
    highest = max(candidate[0] for candidate in candidates)
    best = [candidate for candidate in candidates if candidate[0] == highest]
    if len(best) != 1:
        fail("ambiguous_attendance_headers")
    _, header_index, names = best[0]
    positions = [(index, name) for index, name in enumerate(names) if name != ""]
    headers = tuple(name for _, name in positions)
    if any(name not in ATTENDANCE_COLUMNS for name in headers) or len(set(headers)) != len(headers):
        fail("invalid_attendance_headers")
    if not _KEY_COLUMNS.issubset(headers):
        fail("missing_attendance_key_columns")
    rows = []
    for source_row, row in enumerate(values[header_index + 1 :], start=header_index + 2):
        if not any(
            value is not None and (not isinstance(value, str) or value.strip()) for value in row
        ):
            continue
        mapped = {name: row[index] if index < len(row) else None for index, name in positions}
        rows.append(ProjectTableRow("", mapped, source_row=source_row))
    return headers, tuple(rows)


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
    client = FeishuTableClient()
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
