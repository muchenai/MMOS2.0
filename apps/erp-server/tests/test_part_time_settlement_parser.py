import re
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

from openpyxl import Workbook


def underreported_dimensions(content):
    source = ZipFile(BytesIO(content))
    buffer = BytesIO()
    with ZipFile(buffer, "w") as target:
        for name in source.namelist():
            value = source.read(name)
            if name == "xl/worksheets/sheet1.xml":
                value = re.sub(rb'<dimension ref="[^"]+"', b'<dimension ref="A1:D2"', value)
            target.writestr(name, value)
    source.close()
    return buffer.getvalue()


def test_actual_xml_rows_and_sparse_short_rows_ignore_dimension_metadata():
    from modules.annotation.use_cases.part_time_settlement_parser import parse_settlement_workbook

    content = workbook([["合成", "000000000000000000", 1], [], ["合成", "111111111111111111", 2]])
    result = parse_settlement_workbook(underreported_dimensions(content))
    assert [line.row_number for line in result.lines] == [2, 4]
    assert result.identity_scan_complete
    assert result.issues == ()


def workbook(rows, *, title="打款明细（请在此表填写）"):
    book = Workbook()
    sheet = book.active
    sheet.title = title
    sheet.append(["自由职业者姓名(必填)", "身份证号(必填)", "明细金额(单位:元)(必填)", "备注"])
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def test_parser_retains_original_duplicate_rows_and_positions():
    from modules.annotation.use_cases.part_time_settlement_parser import parse_settlement_workbook

    result = parse_settlement_workbook(
        workbook([["合成", "000000000000000000", "12.30", "备注"]] * 2)
    )
    assert [(row.row_number, row.amount) for row in result.lines] == [
        (2, Decimal("12.30")),
        (3, Decimal("12.30")),
    ]
    assert result.identity_scan_complete
    assert result.issues == ()
    assert "000000000000000000" not in repr(result)


def test_bad_money_still_observes_identity_and_numeric_identity_is_incomplete():
    from modules.annotation.use_cases.part_time_settlement_parser import parse_settlement_workbook

    result = parse_settlement_workbook(
        workbook(
            [["合成", "000000000000000000", "1.234", None], ["另一人", 123456789012345678, 1, None]]
        )
    )
    assert not result.lines
    assert len(result.identities) == 1
    assert not result.identity_scan_complete
    assert {issue.code for issue in result.issues} == {"amount_precision", "identity_text_required"}


def test_wrong_sheet_is_observable_and_rows_over_one_thousand_are_read():
    from modules.annotation.use_cases.part_time_settlement_parser import parse_settlement_workbook

    result = parse_settlement_workbook(workbook([], title="填表说明"))
    assert result.issues[0].code == "sheet_missing"
    assert not result.identity_scan_complete
    result = parse_settlement_workbook(workbook([["合成", "000000000000000000", 0, None]] * 1002))
    assert len(result.lines) == 1002
