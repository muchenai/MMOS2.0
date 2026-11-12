"""Attendance source structure; never normalize business cell values."""

import re

from .dto.project_tables import ATTENDANCE_COLUMNS, ProjectTableRow, ProjectTableSourceError


def normalize_attendance_header(value):
    """Historical header normalization, excluded from new attendance imports."""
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


def parse_attendance_values(values):
    """Read the complete, exact v231 template, preserving physical source rows."""
    candidates = []
    for index, row in enumerate(values[:100]):
        # Blank columns may separate fields. A nonblank name is always literal:
        # stars, surrounding spaces, line breaks and old aliases are not accepted.
        names = ["" if _blank(value) else value for value in row]
        score = len(set(names).intersection(ATTENDANCE_COLUMNS))
        if score:
            candidates.append((score, index, names))
    if not candidates:
        raise ProjectTableSourceError("attendance_headers_not_found")
    highest = max(candidate[0] for candidate in candidates)
    best = [candidate for candidate in candidates if candidate[0] == highest]
    if len(best) != 1:
        raise ProjectTableSourceError("ambiguous_attendance_headers")
    _, header_index, names = best[0]
    positions = [(index, name) for index, name in enumerate(names) if name != ""]
    headers = tuple(name for _, name in positions)
    missing = [name for name in ATTENDANCE_COLUMNS if name not in headers]
    if any(name not in ATTENDANCE_COLUMNS for name in headers) or len(set(headers)) != len(headers):
        raise ProjectTableSourceError("invalid_attendance_headers", missing_columns=missing)
    if set(headers) != set(ATTENDANCE_COLUMNS):
        raise ProjectTableSourceError("missing_attendance_columns", missing_columns=missing)
    rows = []
    for source_row, row in enumerate(values[header_index + 1 :], start=header_index + 2):
        if all(_blank(value) for value in row):
            continue
        mapped = {name: row[index] if index < len(row) else None for index, name in positions}
        populated_columns = tuple(
            names[index] if index < len(names) and names[index] else f"__unnamed_column_{index + 1}"
            for index, value in enumerate(row)
            if not _blank(value)
        )
        # No instruction-row signature has been verified below the header. Keep
        # every nonblank row so missing identities and malformed data stay visible.
        rows.append(
            ProjectTableRow(
                "", mapped, source_row=source_row, original_nonempty_columns=populated_columns
            )
        )
    return headers, tuple(rows)


def _blank(value):
    return value is None or isinstance(value, str) and not value.strip()
