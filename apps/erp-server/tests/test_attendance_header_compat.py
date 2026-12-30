"""Parser-level contract for the b80c9d attendance template: exact third-row header only."""

from pathlib import Path

import pytest
from openpyxl import load_workbook

from modules.integration.attendance_headers import parse_attendance_values
from modules.integration.dto.project_tables import (
    ATTENDANCE_COLUMNS,
    ATTENDANCE_SOURCE_COLUMNS,
    ATTENDANCE_SOURCE_FIELDS,
    ProjectTableSourceError,
)


def template(header=None, *rows):
    header = list(ATTENDANCE_SOURCE_COLUMNS) if header is None else header
    return [["考勤模板填写说明"], [], header, *rows]


def test_downloadable_template_has_exact_headers_and_no_example_attendance():
    path = Path(__file__).parents[2] / "web-admin/public/attendance-month-template.xlsx"
    workbook = load_workbook(path, read_only=True)
    try:
        values = list(workbook.active.values)
    finally:
        workbook.close()
    assert values[2] == ATTENDANCE_SOURCE_COLUMNS
    assert parse_attendance_values(values) == (ATTENDANCE_COLUMNS, ())


def test_template_headers_preserve_values_and_ignore_extra_columns():
    original = list(range(len(ATTENDANCE_SOURCE_COLUMNS)))
    # Physically formatted trailing columns are allowed only while their header cell is blank.
    names, rows = parse_attendance_values(
        template([*ATTENDANCE_SOURCE_COLUMNS, "", None], [*original, "外部"])
    )
    assert names == ATTENDANCE_COLUMNS
    assert len(rows) == 1
    assert rows[0].source_row == 4
    assert rows[0].values == dict(zip(ATTENDANCE_SOURCE_FIELDS, original, strict=True))
    assert "工资天数" not in rows[0].values


def test_duplicate_trailing_header_is_invalid():
    with pytest.raises(ProjectTableSourceError, match="^invalid_attendance_headers$"):
        parse_attendance_values(template([*ATTENDANCE_SOURCE_COLUMNS, "项目编号*"]))


@pytest.mark.parametrize("replacement", ["", "＊项目ID", "项目编号"])
def test_missing_or_aliased_template_column_is_missing(replacement):
    header = list(ATTENDANCE_SOURCE_COLUMNS)
    header[header.index("项目编号*")] = replacement
    with pytest.raises(ProjectTableSourceError, match="^missing_attendance_columns$") as error:
        parse_attendance_values(template(header))
    assert error.value.missing_columns == ("项目编号",)


def test_header_like_rows_before_the_third_row_do_not_compete():
    header = list(ATTENDANCE_SOURCE_COLUMNS)
    names, rows = parse_attendance_values([header, header.copy(), header.copy(), ["SYN001"]])
    assert names == ATTENDANCE_COLUMNS
    assert [(row.source_row, row.values["员工编号"]) for row in rows] == [(4, "SYN001")]
