"""Synthetic template structure only; no source payroll records."""

from urllib.parse import unquote

import pytest

from modules.integration import services
from modules.integration.dto.project_tables import (
    ATTENDANCE_COLUMNS,
    ProjectTableLocator,
    ProjectTableRow,
    ProjectTableSnapshot,
    ProjectTableSourceError,
)
from modules.integration.feishu.table_client import FeishuTableClient

HEADERS = [
    "员工编号*",
    "成员*",
    "员工类型\n（线上/线下）*",
    "出勤总天数*",
    "提成/绩效\n（特殊项目，非人事核算）",
    "项目负责人*",
    "项目编号*",
    "所在项目*",
    "其他额外发放金额\n（如有，请在I列备注）",
    "备注",
]

B80C9D_HEADERS = HEADERS


def template():
    return [
        ["合成模板填写说明"],
        [],
        HEADERS.copy(),
        ["SYN001", "合成人员甲", "线上", "#DIV/0!", None, "", "SYN-P1", "合成项目", "", "原始备注"],
        [None, " \n"],
        ["SYN002", "合成人员乙", "线下", None, None, "", "SYN-P2", "合成项目乙", "", ""],
    ]


def install_sheet(
    monkeypatch,
    values,
    *,
    count=None,
    columns=11,
    revision="802",
    mutate=None,
    render_options=("UnformattedValue",),
):
    calls = []
    query_count = 0

    def get(self, path, params=None):
        nonlocal query_count
        assert path.startswith("sheets/")  # No write-capable adapter path.
        if path.endswith("/sheets/query"):
            query_count += 1
            grid = {"row_count": count or len(values), "column_count": columns}
            result = {
                "sheets": [{"sheet_id": "other"}, {"sheet_id": "sheet", "grid_properties": grid}]
            }
            if mutate:
                mutate("metadata", query_count, result)
            return result
        span = unquote(path.rsplit("/", 1)[1])
        assert params["valueRenderOption"] in render_options
        assert span.startswith("sheet!")
        calls.append(span)
        first, last = span.split("!")[1].split(":")
        start = int(first.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
        stop = int(last.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
        result = {
            "valueRange": {"range": span, "revision": revision, "values": values[start - 1 : stop]}
        }
        if mutate:
            mutate("values", len(calls), result)
        return result

    monkeypatch.setattr(FeishuTableClient, "get", get)
    return calls


def read():
    assert callable(getattr(services, "read_attendance_sheet_source", None)), (
        "attendance reader missing"
    )
    return services.read_attendance_sheet_source(ProjectTableLocator("SHEETS", "doc", "sheet"))


def test_exact_template_preserves_values_and_actual_rows(monkeypatch):
    install_sheet(monkeypatch, template())
    result = read()
    assert result.headers == ATTENDANCE_COLUMNS
    assert [row.source_row for row in result.rows] == [4, 6]
    assert result.rows[0].values["员工编号"] == "SYN001"
    assert result.rows[0].values["出勤总天数"] == "#DIV/0!"
    assert result.rows[0].values["提成/绩效（特殊项目，非人事核算）"] is None
    assert result.revision == "802"
    assert result.complete and result.scope == "SOURCE" and result.errors == ()
    assert len(result.content_digest) == 64
    with pytest.raises(TypeError):
        result.rows[0].values["成员"] = "changed"


def test_import_reads_computed_employee_number_and_preserves_raw_precision(monkeypatch):
    values = template()
    values[3][:4] = [
        "000472",
        [{"type": "text", "text": "合成"}, {"type": "text", "text": "人员甲"}],
        ["线下"],
        0.875,
    ]
    # Only UnformattedValue returns the FILTER result without display rounding.
    calls = install_sheet(monkeypatch, values)
    row = read().rows[0]
    assert calls == ["sheet!A1:K6", "sheet!A1:K1"]
    assert row.source_row == 4
    assert row.values["员工编号"] == "000472"
    assert row.values["成员"] == "合成人员甲"
    assert row.values["员工类型（线上/线下）"] == "线下"
    assert row.values["出勤总天数"] == 0.875


def test_b80c9d_third_row_is_the_strict_source_header(monkeypatch):
    values = [
        ["孟力经理 10月人员出勤绩效统计表"],
        ["填写说明"],
        B80C9D_HEADERS.copy(),
        [
            "SYN001",
            "合成人员甲",
            "线上",
            "20",
            "",
            "源负责人",
            "SYN-P1",
            "合成项目",
            "",
            "原始备注",
        ],
    ]
    install_sheet(monkeypatch, values, columns=15)

    result = read()

    assert result.headers == ATTENDANCE_COLUMNS
    assert result.rows[0].source_row == 4
    assert result.rows[0].values["员工编号"] == "SYN001"
    assert result.rows[0].values["出勤总天数"] == "20"
    assert result.rows[0].values["项目名称"] == "合成项目"
    assert "工资天数" not in result.rows[0].values


def test_complete_header_on_any_row_other_than_third_is_ignored(monkeypatch):
    values = [[], [], [], B80C9D_HEADERS.copy(), ["SYN001"]]
    install_sheet(monkeypatch, values, columns=15)

    with pytest.raises(ProjectTableSourceError, match="^attendance_headers_not_found$"):
        read()


def test_b80c9d_header_text_is_not_normalized(monkeypatch):
    values = [[], [], B80C9D_HEADERS.copy(), ["SYN001"]]
    values[2][0] = "员工编号"
    install_sheet(monkeypatch, values, columns=15)

    with pytest.raises(ProjectTableSourceError, match="^missing_attendance_columns$"):
        read()


@pytest.mark.parametrize("schema_only", [False, True])
def test_single_project_reader_uses_exact_template_without_coercing_values(
    monkeypatch, schema_only
):
    values = template()
    values[3][0] = " SYN001 "
    values[3][1] = "合成*人员\n甲"
    install_sheet(monkeypatch, values, render_options=("Formula", "UnformattedValue"))
    result = services.read_project_table_source(
        ProjectTableLocator("SHEETS", "doc", "sheet"),
        header_profile="ATTENDANCE",
        schema_only=schema_only,
    )
    assert result.headers == ATTENDANCE_COLUMNS
    if schema_only:
        assert result.rows == ()
    else:
        assert result.rows[0].values["员工编号"] == " SYN001 "
        assert result.rows[0].values["成员"] == "合成*人员\n甲"
        assert result.rows[0].values["出勤总天数"] == "#DIV/0!"
        assert result.rows[0].values["提成/绩效（特殊项目，非人事核算）"] is None


@pytest.mark.parametrize("schema_only", [False, True])
@pytest.mark.parametrize("reader", ["selected_sheet", "single_project"])
@pytest.mark.parametrize(
    "index, name",
    [
        (0, "员工编号"),
        (0, " 员工编号"),
        (2, "员工类型(线上/线下)"),
        (7, "项目名称"),
        (8, "其他额外发放金额（如有，请在K列备注）"),
    ],
)
def test_attendance_readers_reject_noncanonical_headers(
    monkeypatch, schema_only, reader, index, name
):
    values = template()
    values[2][index] = name
    install_sheet(monkeypatch, values, render_options=("Formula", "UnformattedValue"))
    with pytest.raises(ProjectTableSourceError, match="^missing_attendance_columns$"):
        if reader == "selected_sheet":
            read()
        else:
            services.read_project_table_source(
                ProjectTableLocator("SHEETS", "doc", "sheet"),
                header_profile="ATTENDANCE",
                schema_only=schema_only,
            )


def test_old_snapshot_constructors_keep_evidence_defaults():
    row = ProjectTableRow("key", {"工号": "SYN001"}, "parent", "DETAIL")
    snapshot = ProjectTableSnapshot(("工号",), (row,), True, "SOURCE", (), True, True)
    assert getattr(row, "source_row", "missing") is None
    assert getattr(snapshot, "revision", "missing") == ""
    assert getattr(snapshot, "content_digest", "missing") == ""


def test_second_read_block_keeps_unreturned_blank_rows_and_sheet_selection(monkeypatch):
    values = (
        template()[:4]
        + [[] for _ in range(996)]
        + [["SYN003", "合成人员丙", "", "", "", "源负责人", "SYN-P3", "合成项目丙", "", ""]]
    )

    def trim_blanks(kind, number, result):
        if kind == "values" and number == 1:
            result["valueRange"]["values"] = result["valueRange"]["values"][:4]

    calls = install_sheet(monkeypatch, values, mutate=trim_blanks)
    result = read()
    assert [row.source_row for row in result.rows] == [4, 1001]
    assert result.rows[-1].values["项目编号"] == "SYN-P3"
    assert calls == ["sheet!A1:K1000", "sheet!A1001:K1001", "sheet!A1:K1"]


@pytest.mark.parametrize(
    "name", ["额外发放金额", "其他额外发放金额（如有，请在J列备注）", "任意未知字段"]
)
def test_unknown_headers_fail_without_fuzzy_mapping(monkeypatch, name):
    values = template()
    values[2][9] = name
    install_sheet(monkeypatch, values)
    with pytest.raises(ProjectTableSourceError, match="^missing_attendance_columns$"):
        read()


def test_duplicate_headers_fail(monkeypatch):
    values = template()
    values[2].append("员工编号")
    install_sheet(monkeypatch, values)
    with pytest.raises(ProjectTableSourceError, match="^invalid_attendance_headers$"):
        read()


@pytest.mark.parametrize("index", range(len(HEADERS)))
@pytest.mark.parametrize("reader", ["selected_sheet", "single_project"])
def test_missing_any_template_column_fails_whole_read(monkeypatch, index, reader):
    values = template()
    values[2][index] = ""
    install_sheet(monkeypatch, values, render_options=("Formula", "UnformattedValue"))
    with pytest.raises(ProjectTableSourceError, match="^missing_attendance_columns$"):
        if reader == "selected_sheet":
            read()
        else:
            services.read_project_table_source(
                ProjectTableLocator("SHEETS", "doc", "sheet"), header_profile="ATTENDANCE"
            )


def test_reordered_headers_fail_whole_read(monkeypatch):
    values = [[], [], list(reversed(HEADERS)), ["SYN001"]]
    install_sheet(monkeypatch, values, columns=15)

    with pytest.raises(ProjectTableSourceError, match="^missing_attendance_columns$"):
        read()


def test_missing_employee_or_project_and_instruction_like_rows_are_not_discarded(monkeypatch):
    values = [[], [], HEADERS.copy(), [None, "合成人员", "线上"], ["请填写员工编号"]]
    install_sheet(monkeypatch, values)
    result = read()
    assert [row.source_row for row in result.rows] == [4, 5]
    assert result.rows[0].values["员工编号"] is None
    assert result.rows[0].values["项目编号"] is None
    assert result.rows[1].values["员工编号"] == "请填写员工编号"


@pytest.mark.parametrize("values", [[], [["只有标题"]], [[], ["填写说明"]], [[], [], [None, " "]]])
def test_missing_headers_fail_even_for_empty_sheet(monkeypatch, values):
    install_sheet(monkeypatch, values, count=max(1, len(values)))
    with pytest.raises(ProjectTableSourceError, match="^attendance_headers_not_found$"):
        read()


def test_repeated_complete_headers_do_not_override_the_third_row(monkeypatch):
    install_sheet(monkeypatch, [HEADERS.copy(), HEADERS.copy(), ["SYN001"]])
    with pytest.raises(ProjectTableSourceError, match="^missing_attendance_columns$"):
        read()


@pytest.mark.parametrize("number", [1, 2, 3])
def test_version_drift_or_missing_revision_fails_whole_snapshot(monkeypatch, number):
    values = template() + [[] for _ in range(995)]

    def drift(kind, call, result):
        if kind == "values" and call == number:
            result["valueRange"]["revision"] = None if number == 1 else "803"

    install_sheet(monkeypatch, values, mutate=drift)
    with pytest.raises(ProjectTableSourceError, match="^source_revision_changed$"):
        read()


def test_grid_change_after_read_fails(monkeypatch):
    def change(kind, number, result):
        if kind == "metadata" and number == 2:
            result["sheets"][1]["grid_properties"]["row_count"] += 1

    install_sheet(monkeypatch, template(), mutate=change)
    with pytest.raises(ProjectTableSourceError, match="^source_revision_changed$"):
        read()


@pytest.mark.parametrize("failure", ["range", "overflow", "malformed"])
def test_incomplete_or_malformed_range_fails(monkeypatch, failure):
    def change(kind, number, result):
        if kind != "values" or number != 1:
            return
        vr = result["valueRange"]
        if failure == "range":
            vr["range"] = "other!A1:K6"
        elif failure == "overflow":
            vr["values"].append([])
        else:
            vr["values"] = [[{"unsafe": "body"}]]

    install_sheet(monkeypatch, template(), mutate=change)
    with pytest.raises(ProjectTableSourceError, match="^(incomplete_source|upstream_invalid)$"):
        read()


def test_grid_limit_fails_before_values(monkeypatch):
    calls = install_sheet(monkeypatch, template(), count=100001)
    with pytest.raises(ProjectTableSourceError, match="^source_too_large$"):
        read()
    assert calls == []


def test_base_is_rejected_without_reading_upstream(monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError("must reject before upstream")

    monkeypatch.setattr(FeishuTableClient, "get", unexpected)
    assert callable(getattr(services, "read_attendance_sheet_source", None)), (
        "attendance reader missing"
    )
    with pytest.raises(ProjectTableSourceError, match="^unsupported_source$"):
        services.read_attendance_sheet_source(ProjectTableLocator("BASE", "doc", "table", "view"))


@pytest.mark.parametrize("metadata", [{"sheets": [None]}, {"sheets": [7]}])
def test_malformed_sheet_metadata_uses_safe_error_code(monkeypatch, metadata):
    monkeypatch.setattr(FeishuTableClient, "get", lambda *args, **kwargs: metadata)
    with pytest.raises(ProjectTableSourceError, match="^upstream_invalid$"):
        read()


def test_digest_is_stable_and_changes_with_content_or_row_position(monkeypatch):
    values = template()
    install_sheet(monkeypatch, values)
    first = read().content_digest
    assert read().content_digest == first
    values[3][1] = "合成人员变更"
    assert read().content_digest != first
    values[3][1] = "合成人员甲"
    values.insert(3, [])
    assert read().content_digest != first


def test_output_profile_stays_literal_and_does_not_require_attendance_evidence(monkeypatch):
    install_sheet(
        monkeypatch,
        [["工号*", "日期\n"], ["SYN001", "2026-09-01"]],
        columns=2,
        revision=None,
        render_options=("Formula", "UnformattedValue"),
    )
    result = services.read_project_table_source(ProjectTableLocator("SHEETS", "doc", "sheet"))
    assert result.headers == ("工号*", "日期")
    assert dict(result.rows[0].values) == {"工号*": "SYN001", "日期": "2026-09-01"}
