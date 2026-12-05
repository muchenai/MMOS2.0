"""Read a selected attendance subtable with consistent, immutable source evidence."""

import hashlib
import json

from ..attendance_headers import parse_attendance_values
from ..dto.project_tables import ProjectTableSnapshot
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
