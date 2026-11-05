"""Formula-backed source reads must not manufacture deletion evidence."""

from urllib.parse import unquote

import pytest

from modules.integration import services
from modules.integration.feishu.table_client import FeishuTableClient


def install_sheet(monkeypatch, values, *, formulas=None, tail=None, formula_revision=3):
    calls = []
    columns = max(2, max((len(row) for row in values), default=2))
    count = max(2, len(values))

    def read(self, path, params=None):
        if path.endswith("/sheets/query"):
            return {
                "sheets": [
                    {
                        "sheet_id": "sheet1",
                        "grid_properties": {"row_count": count, "column_count": columns},
                    }
                ]
            }
        span = unquote(path.rsplit("/", 1)[1])
        mode = params["valueRenderOption"]
        calls.append((span, mode))
        first, last = span.split("!")[1].split(":")
        start = int(first.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
        stop = int(last.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
        header_read = start == stop == 1
        if mode == "Formula":
            result = (values if formulas is None else formulas)[start - 1 : stop]
        elif mode == "UnformattedValue":
            result = (
                (values[:1] if tail is None else tail) if header_read else values[start - 1 : stop]
            )
        else:
            result = (
                values[:1]
                if header_read
                else values[:1] + [[row[0], 'IF(A2="","",45100)', *row[2:]] for row in values[1:]]
            )
        return {
            "valueRange": {
                "values": result,
                "revision": formula_revision if mode == "Formula" else 3,
                "range": span,
            }
        }

    monkeypatch.setattr(FeishuTableClient, "get", read)
    return calls


def read_source(**kwargs):
    return services.read_project_table_source(
        services.ProjectTableLocator("SHEETS", "doc", "sheet1"), **kwargs
    )


def test_sheet_reads_formula_results_and_verifies_them_consistently(monkeypatch):
    calls = install_sheet(
        monkeypatch,
        [["工号", "日期", "产出量"], ["0001", 45100, 12.5], ["0002", 45100, ""]],
    )
    result = read_source()
    assert result.headers == ("工号", "日期", "产出量")
    assert dict(result.rows[0].values) == {"工号": "0001", "日期": 45100, "产出量": 12.5}
    assert result.rows[1].values["产出量"] == ""
    assert result.deletion_verified
    assert ("sheet1!A1:C3", "Formula") in calls
    assert calls.count(("sheet1!A1:C1", "UnformattedValue")) == 1
    assert all(mode != "ToString" for _, mode in calls)


@pytest.mark.parametrize("schema_only", [False, True])
@pytest.mark.parametrize(
    "formula",
    [
        '=IMPORTRANGE("https://tenant.feishu.cn/sheets/secret", "Sheet!A:B")',
        'IMPORTRANGE("doc", "Sheet!A:B")',
        '=ARRAYFORMULA(IF(A2:A="", "", A2:A))',
        '=IFERROR(IMPORTRANGE("doc", "Sheet!A:B"), "")',
    ],
)
def test_cross_sheet_and_array_headers_fail_even_with_cached_header_values(
    monkeypatch, schema_only, formula
):
    install_sheet(monkeypatch, [["工号", "日期"]], formulas=[[formula]])
    with pytest.raises(services.ProjectTableSourceError, match="^unsupported_source_formula$"):
        read_source(schema_only=schema_only)


@pytest.mark.parametrize("formula", ['IF(A1="", "", "工号")', "=INDEX(A1:B2, 1, 1)"])
def test_unexpanded_formula_header_is_not_a_valid_empty_source(monkeypatch, formula):
    install_sheet(monkeypatch, [[formula, "日期"]])
    with pytest.raises(services.ProjectTableSourceError, match="^source_formula_not_expanded$"):
        read_source()


@pytest.mark.parametrize("values", [[], [[]], [["", None]]])
def test_no_header_never_authorizes_deletion(monkeypatch, values):
    install_sheet(monkeypatch, values)
    with pytest.raises(services.ProjectTableSourceError, match="^output_headers_not_found$"):
        read_source()


def test_unknown_columns_and_confirmed_custom_header_names_are_preserved(monkeypatch):
    install_sheet(monkeypatch, [["员工编号", "记录日期", "备注"], ["0001", 45100, "未匹配字段"]])
    result = read_source()
    assert result.headers == ("员工编号", "记录日期", "备注")
    assert result.rows[0].values["员工编号"] == "0001"


def test_changed_header_values_prevent_deletion_even_when_revision_matches(monkeypatch):
    install_sheet(
        monkeypatch,
        [["工号", "日期"], ["0001", 45100]],
        tail=[["日期", "工号"]],
    )
    result = read_source()
    assert not result.deletion_verified


@pytest.mark.parametrize("revision", [None, 4])
def test_formula_header_probe_must_share_revision_before_deleting(monkeypatch, revision):
    install_sheet(monkeypatch, [["工号", "日期"], ["0001", 45100]], formula_revision=revision)
    assert not read_source().deletion_verified


def test_computed_scalar_header_is_allowed(monkeypatch):
    install_sheet(
        monkeypatch,
        [["工号", "日期"], ["0001", 45100]],
        formulas=[['IF(TRUE,"工号", "")', "日期"]],
    )
    assert read_source().deletion_verified


def test_all_paginated_ranges_use_computed_values(monkeypatch):
    calls = install_sheet(
        monkeypatch,
        [["工号", "日期"], ["0001", 45100]] + [[]] * 998 + [["0002", 45101]],
    )
    result = read_source()
    assert [row.values["日期"] for row in result.rows] == [45100, 45101]
    assert result.deletion_verified
    assert ("sheet1!A1001:B1001", "Formula") in calls
    assert ("sheet1!A1001:B1001", "UnformattedValue") in calls


def test_attendance_profile_still_finds_headers_below_instructions(monkeypatch):
    install_sheet(
        monkeypatch,
        [
            ["填写说明"],
            [
                "员工编号",
                "成员",
                "员工类型（线上/线下）",
                "工资天数",
                "出勤总天数",
                "提成/绩效（特殊项目，非人事核算）",
                "项目负责人",
                "项目编号",
                "项目名称",
                "其他额外发放金额（如有，请在列备注）",
                "备注",
            ],
            ["0001", "合成人员", "线上", 20],
        ],
    )
    result = read_source(header_profile="ATTENDANCE")
    assert "项目名称" in result.headers and len(result.headers) == 11
    assert result.rows[0].values["工资天数"] == 20


@pytest.mark.parametrize("values", ["not-an-array", [None], [[{"nested": "value"}]]])
def test_malformed_formula_probe_fails_closed(monkeypatch, values):
    install_sheet(monkeypatch, [["工号", "日期"], ["0001", 45100]], formulas=values)
    with pytest.raises(services.ProjectTableSourceError, match="^upstream_invalid$"):
        read_source()


@pytest.mark.parametrize("row_number", [2, 1001])
@pytest.mark.parametrize("function", ["IMPORTRANGE", "ARRAYFORMULA"])
def test_formula_below_static_headers_cannot_be_a_verified_empty_source(
    monkeypatch, row_number, function
):
    headers = ["工号", "日期"]
    computed = [headers] + [[] for _ in range(row_number - 1)]
    formulas = (
        [headers] + [[] for _ in range(row_number - 2)] + [[f'{function}("source", "sheet!A:B")']]
    )
    install_sheet(monkeypatch, computed, formulas=formulas)
    with pytest.raises(services.ProjectTableSourceError, match="^unsupported_source_formula$"):
        read_source()


def test_schema_preview_checks_formulas_within_header_discovery_window(monkeypatch):
    calls = install_sheet(
        monkeypatch,
        [["工号", "日期"], []],
        formulas=[["工号", "日期"], ['IMPORTRANGE("source", "sheet!A:B")']],
    )
    with pytest.raises(services.ProjectTableSourceError, match="^unsupported_source_formula$"):
        read_source(schema_only=True)
    assert all(span == "sheet1!A1:B2" for span, _ in calls)


def test_ordinary_formula_in_unknown_column_does_not_block_matching_data(monkeypatch):
    install_sheet(
        monkeypatch,
        [["工号", "日期", "未知列"], ["0001", 45100, 'IF(A2="", "", A2)']],
        formulas=[["工号", "日期", "未知列"], ["0001", 45100, 'IF(A2="", "", A2)']],
    )
    result = read_source()
    assert result.rows[0].values["工号"] == "0001"
    assert result.rows[0].values["日期"] == 45100
    assert result.deletion_verified


@pytest.mark.parametrize("evidence_field", ["range", "revision"])
def test_later_formula_page_requires_matching_evidence_for_deletion(monkeypatch, evidence_field):
    install_sheet(
        monkeypatch,
        [["工号", "日期"], ["0001", 45100]] + [[]] * 998 + [["0002", 45101]],
    )
    original = FeishuTableClient.get

    def changed(self, path, params=None):
        result = original(self, path, params)
        if params == {"valueRenderOption": "Formula"} and "A1001" in path:
            result["valueRange"][evidence_field] = (
                "other!A1001:B1001" if evidence_field == "range" else 4
            )
        return result

    monkeypatch.setattr(FeishuTableClient, "get", changed)
    result = read_source()
    assert len(result.rows) == 2
    assert not result.deletion_verified


def test_array_formula_in_unknown_column_still_blocks_incomplete_source(monkeypatch):
    install_sheet(
        monkeypatch,
        [["工号", "日期", "未知列"], ["0001", 45100, None]],
        formulas=[
            ["工号", "日期", "未知列"],
            ["0001", 45100, 'IMPORTRANGE("source", "sheet!A:B")'],
        ],
    )
    with pytest.raises(services.ProjectTableSourceError, match="^unsupported_source_formula$"):
        read_source()


@pytest.mark.parametrize(
    "value,expected",
    [
        ('HLOOKUP("key", A1:C2, 2, FALSE)', True),
        ('TEXT(A2,"yyyy-mm-dd")', True),
        ('COUNTIF(A:A,"done")', True),
        ("=A2+1", True),
        ("项目汇总", False),
        ("0001", False),
        (None, False),
        (42, False),
    ],
)
def test_public_formula_check_is_shared_with_business_validation(value, expected):
    check = getattr(services, "is_project_table_formula", None)
    assert callable(check)
    assert check(value) is expected
