"""Attendance source structure; never normalize business cell values."""

from .dto.project_tables import (
    ATTENDANCE_COLUMNS,
    ATTENDANCE_SOURCE_COLUMNS,
    ATTENDANCE_SOURCE_FIELDS,
    ProjectTableRow,
    ProjectTableSourceError,
)

HEADER_ROW_INDEX = 2


def parse_attendance_values(values):
    """Read the b80c9d source template from its exact third-row header."""
    if len(values) <= HEADER_ROW_INDEX or all(_blank(v) for v in values[HEADER_ROW_INDEX]):
        raise ProjectTableSourceError("attendance_headers_not_found")

    header = values[HEADER_ROW_INDEX]
    missing = [
        canonical
        for index, (source, canonical) in enumerate(
            zip(ATTENDANCE_SOURCE_COLUMNS, ATTENDANCE_SOURCE_FIELDS, strict=True)
        )
        if index >= len(header) or header[index] != source
    ]
    if missing:
        raise ProjectTableSourceError("missing_attendance_columns", missing_columns=missing)
    if any(not _blank(value) for value in header[len(ATTENDANCE_SOURCE_COLUMNS) :]):
        raise ProjectTableSourceError("invalid_attendance_headers")

    rows = []
    for source_row, row in enumerate(values[HEADER_ROW_INDEX + 1 :], start=HEADER_ROW_INDEX + 2):
        if all(_blank(value) for value in row):
            continue
        mapped = {
            name: row[index] if index < len(row) else None
            for index, name in enumerate(ATTENDANCE_SOURCE_FIELDS)
        }
        populated_columns = tuple(
            ATTENDANCE_SOURCE_FIELDS[index]
            if index < len(ATTENDANCE_SOURCE_FIELDS)
            else f"__unnamed_column_{index + 1}"
            for index, value in enumerate(row)
            if not _blank(value)
        )
        rows.append(
            ProjectTableRow(
                "", mapped, source_row=source_row, original_nonempty_columns=populated_columns
            )
        )
    return ATTENDANCE_COLUMNS, tuple(rows)


def _blank(value):
    return value is None or isinstance(value, str) and not value.strip()
