"""Opt-in computed-result reader for the selected sheet, never a formula evaluator."""

import hashlib
import json
import math
from dataclasses import replace

from ..dto.project_tables import ProjectTableSourceError

MAX_GRID_CELLS = 2_000_000
MAX_BLOCK_CELLS = 20_000
MAX_OUTPUT_CHARS = 1_000_000
FORMULA_ERRORS = frozenset(
    {
        "#REF!",
        "#VALUE!",
        "#DIV/0!",
        "#NAME?",
        "#N/A",
        "#NUM!",
        "#ERROR!",
        "#SPILL!",
    }
)


def reject(code="calculated_source_incomplete"):
    raise ProjectTableSourceError(code)


def digest(values):
    return hashlib.sha256(
        json.dumps(values, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def decode_block(data, *, start, stop, columns):
    from .project_tables import _column, _formula_text

    raw = data.get("output") if isinstance(data, dict) else None
    if not isinstance(raw, str) or len(raw) > MAX_OUTPUT_CHARS:
        reject()
    try:
        output = json.loads(raw)
    except (ValueError, RecursionError):
        reject()
    if not isinstance(output, dict) or output.get("has_more") is not False:
        reject()
    revision = output.get("revision")
    if type(revision) not in (str, int) or not str(revision):
        reject()
    ranges = output.get("ranges")
    if not isinstance(ranges, list) or len(ranges) != 1 or not isinstance(ranges[0], dict):
        reject()
    block = ranges[0]
    span = f"A{start}:{_column(columns)}{stop}"
    indices = block.get("row_indices")
    if (
        block.get("truncated") is not False
        or block.get("range") != span
        or block.get("actual_range") != span
        or not isinstance(indices, list)
        or any(type(i) is not int for i in indices)
        or indices != list(range(start, stop + 1))
        or block.get("col_indices") != [_column(i) for i in range(1, columns + 1)]
    ):
        reject()
    cells = block.get("cells")
    if not isinstance(cells, list) or len(cells) != stop - start + 1:
        reject()
    values = []
    for row in cells:
        if not isinstance(row, list) or len(row) != columns:
            reject()
        decoded = []
        for cell in row:
            if not isinstance(cell, dict) or cell.get("error"):
                reject()
            if cell and "value" not in cell and not cell.get("formula"):
                reject()
            value = cell.get("value")
            if cell.get("formula") and value is None:
                reject("source_formula_not_expanded")
            if (
                value is not None
                and type(value) not in (str, int, float, bool)
                or isinstance(value, float)
                and not math.isfinite(value)
            ):
                reject()
            # Preserve computed error values verbatim. Business validation rejects
            # them in mapped fields, just as for ordinary Sheets; extra columns
            # (e.g. a lookup used only for display) must not block unrelated facts.
            if isinstance(value, str) and _formula_text(value):
                reject("source_formula_not_expanded")
            decoded.append(value)
        values.append(decoded)
    return values, str(revision)


def read_calculated_sheet(client, locator, metadata, *, schema_only, scope, field_mapping=None):
    from .project_tables import HEADER_SCAN_LIMIT, _snapshot, _validate

    grid = metadata["grid_properties"]
    columns, count = grid["column_count"], grid["row_count"]
    if columns * count > MAX_GRID_CELLS:
        reject("source_too_large")
    end = min(count, HEADER_SCAN_LIMIT) if schema_only else count
    step = min(1000, MAX_BLOCK_CELLS // columns)
    spans = [(start, min(start + step - 1, end)) for start in range(1, end + 1, step)]
    values, hashes, revision = [], [], None
    # Formula dependencies can recalculate without changing the destination revision.
    # Two full passes detect changed values, not just changed document metadata.
    for verify in (False, True):
        for index, (start, stop) in enumerate(spans):
            block, current = decode_block(
                client.read_calculated_cells(
                    locator.document_id, locator.table_id, start, stop, columns
                ),
                start=start,
                stop=stop,
                columns=columns,
            )
            if revision is not None and current != revision:
                reject("calculated_source_changed")
            revision = current
            checksum = digest(block)
            if verify:
                if hashes[index] != checksum:
                    reject("calculated_source_changed")
            else:
                hashes.append(checksum)
                values.extend(block)
        after = _validate(client, locator)
        if after.get("grid_properties") != grid:
            reject("calculated_source_changed")
    snapshot = _snapshot(values, scope, field_mapping=field_mapping)
    if not snapshot.headers:
        reject("invalid_headers")
    if any(header.strip() in FORMULA_ERRORS for header in snapshot.headers):
        reject("source_formula_not_expanded")
    # Even a complete value read is NOT evidence that missing records were deleted.
    return replace(
        snapshot,
        rows=() if schema_only else snapshot.rows,
        deletion_verified=False,
        original_table_verified=False,
        revision=revision,
        content_digest=digest(values),
        read_mode="CALCULATED",
    )
