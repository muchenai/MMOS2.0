import pytest

from modules.integration.attendance_headers import parse_attendance_values
from modules.integration.dto.project_tables import ATTENDANCE_COLUMNS, ProjectTableSourceError


def test_template_headers_preserve_values_and_ignore_extra_columns():
    headers = [" *" + name + "\n" for name in ATTENDANCE_COLUMNS]
    headers[headers.index(" *项目编号\n")] = "＊项目ID"
    headers[headers.index(" *项目名称\n")] = "所在项目"
    original = list(range(len(headers))) + ["外部"]
    names, rows = parse_attendance_values([headers + ["用工性质"], original])
    assert names == ATTENDANCE_COLUMNS
    assert list(rows[0].values.values()) == original[:-1]


@pytest.mark.parametrize(
    "kind,code",
    [
        ("duplicate", "invalid_attendance_headers"),
        ("missing", "missing_attendance_columns"),
        ("ambiguous", "ambiguous_attendance_headers"),
    ],
)
def test_canonical_header_failures(kind, code):
    headers = list(ATTENDANCE_COLUMNS)
    if kind == "duplicate":
        headers.append("＊项目ID")
    if kind == "missing":
        headers.remove("项目编号")
    rows = [headers, headers.copy()] if kind == "ambiguous" else [headers]
    with pytest.raises(ProjectTableSourceError, match=f"^{code}$"):
        parse_attendance_values(rows)
