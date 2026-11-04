"""Bounded OUTPUT discovery preserves physical rows and authoritative ranges."""

from io import BytesIO

import pytest
from openpyxl import Workbook

from modules.integration import services
from modules.integration.use_cases import project_tables

HEADERS = ["日期", "工号", "项目名称", "产出量"]


@pytest.mark.parametrize("prefix", [[], [[]], [["填写说明"], []]])
def test_output_header_location_preserves_physical_row(prefix):
    result = project_tables._snapshot(
        prefix + [HEADERS, [], ["2026-10-01", "0001", "Output", 2]], "SOURCE"
    )
    assert result.headers == tuple(HEADERS)
    assert result.rows[0].source_row == len(prefix) + 3
    assert result.rows[0].record_key == ""
    assert result.rows[0].values["工号"] == "0001"


@pytest.mark.parametrize(
    "values,code",
    [
        ([["说明"], ["未知列"]], "output_headers_not_found"),
        ([HEADERS, HEADERS], "ambiguous_output_headers"),
        ([["说明"], HEADERS + [" 工号 "]], "invalid_headers"),
        ([[]] * 100 + [HEADERS], "output_headers_not_found"),
    ],
)
def test_unrecognized_ambiguous_duplicate_and_out_of_bounds_headers_reject(values, code):
    with pytest.raises(services.ProjectTableSourceError, match=f"^{code}$"):
        project_tables._snapshot(values, "SOURCE")


def test_confirmed_aliases_locate_header_without_positional_guesses():
    mapping = {"日期": "统计日", "工号": "员工编码", "项目名称": "项目"}
    result = project_tables._snapshot(
        [["说明"], [], [" 统计日 ", "员工编码", "项目"], ["2026-10-01", "0001", "Output"]],
        "SOURCE",
        field_mapping=mapping,
    )
    assert result.headers == ("统计日", "员工编码", "项目")
    assert result.rows[0].source_row == 4


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_file_third_row_header_retains_columns_and_rows(monkeypatch, extension):
    if extension == "csv":
        data = "说明\n\n日期,工号,项目名称,产出量\n2026-10-01,0001,Output,2\n".encode()
    else:
        book = Workbook()
        for row in [["说明"], [], HEADERS, ["2026-10-01", "0001", "Output", 2]]:
            book.active.append(row)
        stream = BytesIO()
        book.save(stream)
        data = stream.getvalue()
    monkeypatch.setattr(project_tables.default_storage, "open", lambda *a: BytesIO(data))
    result = services.inspect_project_output_file("key", f"source.{extension}")
    assert result.headers == tuple(HEADERS)
    assert result.rows[0].source_row == 4
    assert str(result.rows[0].values["产出量"]) == "2"


@pytest.mark.parametrize(
    "sheet_name,code",
    [("", "empty_output_file"), ("Sheet", "empty_output_file"), ("missing", "worksheet_not_found")],
)
def test_blank_workbook_distinguishes_empty_and_missing_sheet(monkeypatch, sheet_name, code):
    stream = BytesIO()
    Workbook().save(stream)
    monkeypatch.setattr(
        project_tables.default_storage, "open", lambda *a: BytesIO(stream.getvalue())
    )
    with pytest.raises(services.ProjectTableSourceError, match=f"^{code}$"):
        services.inspect_project_output_file("key", "blank.xlsx", sheet_name)


@pytest.mark.parametrize("data", [b"", b"\n\n", b" , \n"])
def test_blank_csv_is_empty_file(monkeypatch, data):
    monkeypatch.setattr(project_tables.default_storage, "open", lambda *a: BytesIO(data))
    with pytest.raises(services.ProjectTableSourceError, match="^empty_output_file$"):
        services.inspect_project_output_file("key", "blank.csv")


def test_header_only_file_is_not_empty(monkeypatch):
    monkeypatch.setattr(
        project_tables.default_storage, "open", lambda *a: BytesIO(",".join(HEADERS).encode())
    )
    result = services.inspect_project_output_file("key", "headers.csv")
    assert result.headers == tuple(HEADERS)
    assert result.rows == ()


@pytest.mark.parametrize("schema_only", [True, False])
@pytest.mark.parametrize("aliases", [True, False])
def test_sheets_preview_and_full_read_share_header_selection(monkeypatch, schema_only, aliases):
    from modules.integration.tests.test_project_table_formulas import install_sheet

    mapping = {"日期": "统计日", "工号": "员工编码", "项目名称": "项目"} if aliases else {}
    headers = [mapping.get(name, name) for name in HEADERS]
    calls = install_sheet(monkeypatch, [["说明"], [], headers, ["2026-10-01", "0001", "Output", 2]])
    result = services.read_project_table_source(
        services.ProjectTableLocator("SHEETS", "doc", "sheet1"),
        schema_only=schema_only,
        field_mapping=mapping,
    )
    assert result.headers == tuple(headers)
    if schema_only:
        assert not result.rows and not result.deletion_verified
    else:
        assert result.rows[0].source_row == 4
        assert result.deletion_verified
        assert ("sheet1!A1:D1", "UnformattedValue") in calls


@pytest.mark.parametrize("schema_only", [True, False])
def test_calculated_result_preserves_third_row_alias_header(monkeypatch, settings, schema_only):
    from modules.integration.tests.test_calculated_sheet_results import fixture, read

    mapping = {"日期": "统计日", "工号": "员工编码", "项目名称": "项目"}
    headers = ["统计日", "员工编码", "项目"]
    fixture(monkeypatch, settings, values=[["说明"], [], headers, ["2026-10-01", "0001", "Output"]])
    result = read(schema_only=schema_only, field_mapping=mapping)
    assert result.headers == tuple(headers)
    assert result.rows == () if schema_only else result.rows[0].source_row == 4
    assert result.read_mode == "CALCULATED" and not result.deletion_verified


def test_header_revision_change_blocks_deletion_even_when_original_first_row_is_unchanged(
    monkeypatch,
):
    from modules.integration.feishu.table_client import FeishuTableClient
    from modules.integration.tests.test_project_table_formulas import install_sheet

    install_sheet(monkeypatch, [["说明"], [], HEADERS, ["2026-10-01", "0001", "Output", 2]])
    original = FeishuTableClient.get

    def changed(self, path, params=None):
        result = original(self, path, params)
        if path.endswith("sheet1%21A1%3AD1"):
            # Editing the real row-3 header advances the document revision,
            # although the original row-1 readback contains identical text.
            result["valueRange"]["revision"] = 4
        return result

    monkeypatch.setattr(FeishuTableClient, "get", changed)
    snapshot = services.read_project_table_source(
        services.ProjectTableLocator("SHEETS", "doc", "sheet1")
    )
    assert snapshot.headers == tuple(HEADERS)
    assert not snapshot.deletion_verified


def test_header_at_scan_boundary_is_supported():
    snapshot = project_tables._snapshot(
        [[]] * 99 + [HEADERS, ["2026-10-01", "0001", "Output", 2]], "SOURCE"
    )
    assert snapshot.rows[0].source_row == 101


def test_omitted_trailing_block_rows_do_not_shift_later_source_rows(monkeypatch):
    from modules.integration.feishu.table_client import FeishuTableClient
    from modules.integration.tests.test_project_table_formulas import install_sheet

    values = [HEADERS] + [[]] * 999 + [["2026-10-01", "0001", "Output", 2]]
    install_sheet(monkeypatch, values)
    original = FeishuTableClient.get

    def compact(self, path, params=None):
        result = original(self, path, params)
        if path.endswith("sheet1%21A1%3AD1000"):
            result["valueRange"]["values"] = [HEADERS]
        return result

    monkeypatch.setattr(FeishuTableClient, "get", compact)
    snapshot = services.read_project_table_source(
        services.ProjectTableLocator("SHEETS", "doc", "sheet1")
    )
    assert snapshot.rows[0].source_row == 1001
