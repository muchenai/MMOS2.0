import pytest

from modules.integration import services


@pytest.mark.parametrize("quantity_header", ["有效产出量", "已验收数量", None])
def test_base_blank_cells_clear_old_values_but_absent_columns_preserve_them(
    monkeypatch, quantity_header
):
    from decimal import Decimal
    from types import SimpleNamespace

    from modules.annotation.use_cases.output_mapping import map_snapshot
    from modules.annotation.use_cases.output_normalization import normalize
    from modules.integration.feishu.table_client import FeishuTableClient

    fields = {
        "项目名称": "Synthetic project",
        "日期": "2026-10-10",
        "姓名": "Synthetic external person",
        "人员类型": "外部",
        "工作类型": "标注",
        "出勤工时": "8",
    }
    headers = [*fields, *([quantity_header] if quantity_header else [])]

    def pages(self, path, params=None):
        if path.endswith("/tables"):
            return [{"table_id": "table1"}]
        if path.endswith("/views"):
            return [{"view_id": "view1"}]
        if path.endswith("/fields"):
            return [{"field_name": name} for name in headers]
        assert path.endswith("/records")
        return [{"record_id": "record1", "fields": fields}]

    monkeypatch.setattr(FeishuTableClient, "pages", pages)
    snapshot = services.read_project_table_source(
        services.ProjectTableLocator("BASE", "base1", "table1", "view1")
    )
    mapped = map_snapshot(snapshot, {"有效产出量": quantity_header} if quantity_header else {})
    old = SimpleNamespace(raw_fields={**fields, "有效产出量": "8"})
    project = SimpleNamespace(pk=1, project_name="Synthetic project", project_code="SYNTHETIC")
    result = normalize(project, mapped.rows[0], source_kind="BASE", old=old)

    assert result["effective_quantity"] == (None if quantity_header else Decimal("8"))
    assert result["raw_fields"]["有效产出量"] == (None if quantity_header else "8")


def test_sheet_single_dropdown_value_retains_its_display_name(monkeypatch):
    from modules.integration.dto.project_tables import ProjectTableLocator
    from modules.integration.feishu.table_client import FeishuTableClient
    from modules.integration.use_cases.project_tables import _sheet_range

    monkeypatch.setattr(
        FeishuTableClient,
        "get",
        lambda *a, **kw: {"valueRange": {"values": [["项目名称"], [["Project A"]]]}},
    )
    result = _sheet_range(
        FeishuTableClient(),
        ProjectTableLocator("SHEETS", "abc", "s1"),
        "s1!A1:A2",
        "UnformattedValue",
    )
    assert result["values"] == [["项目名称"], ["Project A"]]


def test_sheets_rich_text_and_images_keep_numeric_values(monkeypatch):
    from modules.integration.dto.project_tables import ProjectTableLocator
    from modules.integration.feishu.table_client import FeishuTableClient
    from modules.integration.use_cases.project_tables import _sheet_range

    values = [
        [
            [{"type": "text", "text": "备注", "segmentStyle": {"bold": True}}],
            "日期",
            "有效产出量",
            "截图",
        ],
        ["正常", 46303, 1.25, {"type": "embed-image", "fileToken": "synthetic-image", "text": ""}],
    ]
    monkeypatch.setattr(
        FeishuTableClient, "get", lambda *args, **kwargs: {"valueRange": {"values": values}}
    )
    result = _sheet_range(
        FeishuTableClient(),
        ProjectTableLocator("SHEETS", "abc", "s1"),
        "s1!A1:D2",
        "UnformattedValue",
    )
    assert result["values"] == [
        ["备注", "日期", "有效产出量", "截图"],
        ["正常", 46303, 1.25, "[图片附件]"],
    ]


def test_invalid_url_does_not_call_upstream():
    with pytest.raises(ValueError):
        services.resolve_project_table_source("https://evil.example/sheets/abc?sheet=s1")


def test_missing_columns_are_snapshot_metadata():
    from modules.integration.dto.project_tables import ProjectTableSnapshot

    snapshot = ProjectTableSnapshot(("工号",), (), True, "SCHEMA", ())
    assert "有效产出量" in snapshot.missing_columns


def test_schema_only_uses_bounded_header_discovery_without_returning_rows(monkeypatch):
    from modules.integration.dto.project_tables import ProjectTableLocator
    from modules.integration.feishu.table_client import FeishuTableClient

    calls = []

    def fake(self, path, params=None):
        calls.append((path, params))
        if path.endswith("/sheets/query"):
            return {
                "sheets": [
                    {"sheet_id": "s1", "grid_properties": {"row_count": 100, "column_count": 2}}
                ]
            }
        return {"valueRange": {"values": [["工号", "日期"]]}}

    monkeypatch.setattr(FeishuTableClient, "get", fake)
    result = services.read_project_table_source(
        ProjectTableLocator("SHEETS", "abc", "s1"), schema_only=True
    )
    assert result.headers == ("工号", "日期")
    assert result.rows == ()
    assert calls[-1][0].endswith("s1%21A1%3AB100")


@pytest.mark.parametrize(
    "url",
    [
        "https://tenant.feishu.cn.evil.example/sheets/abc?sheet=s1",
        "https://user@tenant.feishu.cn/sheets/abc?sheet=s1",
        "http://tenant.feishu.cn/sheets/abc?sheet=s1",
        "https://tenant.feishu.cn/sheets/abc?sheet=s1&sheet=s2",
    ],
)
def test_rejects_invalid_or_unselected_sources(url):
    with pytest.raises(ValueError):
        services.resolve_project_table_source(url)


@pytest.mark.parametrize("wiki", [False, True])
def test_resolves_sheet_membership(monkeypatch, wiki):
    from modules.integration.feishu.table_client import FeishuTableClient

    def fake(self, path, params=None):
        if path == "wiki/v2/spaces/get_node":
            return {"node": {"obj_type": "sheet", "obj_token": "abc"}}
        return {"sheets": [{"sheet_id": "s1"}]}

    monkeypatch.setattr(FeishuTableClient, "get", fake)
    source = "wiki/node" if wiki else "sheets/abc"
    result = services.resolve_project_table_source(f"https://tenant.feishu.cn/{source}?sheet=s1")
    assert (result.kind, result.document_id, result.table_id) == ("SHEETS", "abc", "s1")


def test_base_view_must_have_unique_parent(monkeypatch):
    from modules.integration.feishu.table_client import FeishuTableClient

    def fake(self, path, params=None):
        if path.endswith("/views"):
            return [{"view_id": "v1"}]
        return [{"table_id": "t1"}, {"table_id": "t2"}]

    monkeypatch.setattr(FeishuTableClient, "pages", fake)
    with pytest.raises(ValueError, match="ambiguous_source"):
        services.resolve_project_table_source("https://tenant.feishu.cn/base/abc?view=v1")


def test_base_schema_never_reads_records(monkeypatch):
    from modules.integration.dto.project_tables import ProjectTableLocator
    from modules.integration.feishu.table_client import FeishuTableClient

    def fake(self, path, params=None):
        if path.endswith("/tables"):
            return [{"table_id": "t1"}]
        if path.endswith("/views"):
            return [{"view_id": "v1"}]
        if path.endswith("/fields"):
            return [{"field_name": "工号"}]
        raise AssertionError("records fetched")

    monkeypatch.setattr(FeishuTableClient, "pages", fake)
    snapshot = services.read_project_table_source(
        ProjectTableLocator("BASE", "abc", "t1", "v1"), schema_only=True
    )
    assert snapshot.headers == ("工号",)


def test_csv_preserves_employee_text_and_missing_values(monkeypatch):
    from io import BytesIO

    from modules.integration.use_cases import project_tables

    monkeypatch.setattr(
        project_tables.default_storage, "open", lambda *args: BytesIO("工号,日期\n0001,\n".encode())
    )
    snapshot = services.inspect_project_output_file("key", "source.csv")
    assert snapshot.rows[0].values["工号"] == "0001"
    assert "产出量" not in snapshot.rows[0].values


@pytest.mark.parametrize("contents", [b"name\n=cmd()", b"name\n\x00bad", b"\xff"])
def test_rejects_active_or_invalid_csv(monkeypatch, contents):
    from io import BytesIO

    from modules.integration.use_cases import project_tables

    monkeypatch.setattr(project_tables.default_storage, "open", lambda *args: BytesIO(contents))
    with pytest.raises(ValueError, match="invalid_output_file"):
        services.inspect_project_output_file("key", "source.csv")


def test_xlsx_multiple_populated_sheets_require_selection(monkeypatch):
    from io import BytesIO

    from openpyxl import Workbook

    from modules.integration.use_cases import project_tables

    book = Workbook()
    book.active.append(["工号"])
    book.active.append(["0001"])
    book.create_sheet("other").append(["姓名"])
    stream = BytesIO()
    book.save(stream)
    monkeypatch.setattr(
        project_tables.default_storage, "open", lambda *args: BytesIO(stream.getvalue())
    )
    with pytest.raises(ValueError, match="worksheet_selection_required"):
        services.inspect_project_output_file("key", "source.xlsx")
    assert (
        services.inspect_project_output_file("key", "source.xlsx", "Sheet").rows[0].values["工号"]
        == "0001"
    )


def test_explicit_base_table_and_view_membership(monkeypatch):
    from modules.integration.feishu.table_client import FeishuTableClient

    def fake(self, path, params=None):
        if path.endswith("/tables"):
            return [{"table_id": "t1"}]
        return [{"view_id": "v1"}]

    monkeypatch.setattr(FeishuTableClient, "pages", fake)
    locator = services.resolve_project_table_source(
        "https://tenant.feishu.cn/base/abc?table=t1&view=v1"
    )
    assert (locator.kind, locator.table_id, locator.view_id) == ("BASE", "t1", "v1")
    with pytest.raises(ValueError, match="view_not_found"):
        services.resolve_project_table_source("https://tenant.feishu.cn/base/abc?table=t1&view=v2")


def test_pagination_repeated_cursor_fails_closed(monkeypatch):
    from modules.integration.feishu.table_client import FeishuTableClient

    monkeypatch.setattr(
        FeishuTableClient,
        "get",
        lambda *args: {"items": [], "has_more": True, "page_token": "repeat"},
    )
    with pytest.raises(ValueError, match="incomplete_pagination"):
        FeishuTableClient().pages("bitable/v1/apps/abc/tables")


def test_snapshot_rows_are_recursively_read_only():
    from modules.integration.dto.project_tables import ProjectTableRow

    row = ProjectTableRow("rec1", {"关联": [{"id": "other"}]})
    with pytest.raises(TypeError):
        row.values["关联"][0]["id"] = "changed"


def test_xlsx_uncached_formula_remains_null(monkeypatch):
    from io import BytesIO

    from openpyxl import Workbook

    from modules.integration.use_cases import project_tables

    book = Workbook()
    book.active.append(["工号"])
    book.active.append(["=1+1"])
    stream = BytesIO()
    book.save(stream)
    monkeypatch.setattr(
        project_tables.default_storage, "open", lambda *args: BytesIO(stream.getvalue())
    )
    snapshot = services.inspect_project_output_file("key", "source.xlsx")
    assert snapshot.rows == ()


@pytest.mark.parametrize(
    "domain", ["tenant.larkoffice.com", "tenant.larksuite.com", "tenant.feishu.cn"]
)
def test_official_lark_domains(monkeypatch, domain):
    from modules.integration.feishu.table_client import FeishuTableClient

    monkeypatch.setattr(FeishuTableClient, "get", lambda *args: {"sheets": [{"sheet_id": "s1"}]})
    assert (
        services.resolve_project_table_source(f"https://{domain}/sheets/abc?sheet=s1").table_id
        == "s1"
    )


def test_blank_header_positions_are_skipped_without_shifting_values(monkeypatch):
    from io import BytesIO

    from modules.integration.use_cases import project_tables

    monkeypatch.setattr(
        project_tables.default_storage,
        "open",
        lambda *args: BytesIO("工号,,产出量,\n0001,ignored,5,\n".encode()),
    )
    snapshot = services.inspect_project_output_file("key", "source.csv")
    assert snapshot.headers == ("工号", "产出量")
    assert dict(snapshot.rows[0].values) == {"工号": "0001", "产出量": "5"}


@pytest.mark.parametrize("schema_only", [True, False])
@pytest.mark.parametrize(
    "value_range",
    [
        None,
        [],
        "not-object",
        {},
        {"values": None},
        {"values": {}},
        {"values": "not-array"},
        {"values": [None]},
        {"values": [7]},
        {"values": [{"工号": "bad row object", "日期": "bad row object"}]},
        {"values": ["工号"]},
        {"values": [[{"name": "工号"}]]},
        {"values": [[["工号"]]]},
        {"values": [["工号"], {"工号": "0001"}]},
        {"values": [["工号"], [{"bad": "nested body"}]]},
    ],
)
def test_malformed_sheets_values_fail_closed(monkeypatch, schema_only, value_range):
    from modules.integration.dto.project_tables import ProjectTableLocator, ProjectTableSourceError
    from modules.integration.feishu.table_client import FeishuTableClient

    def fake(self, path, params=None):
        if path.endswith("/sheets/query"):
            return {
                "sheets": [
                    {"sheet_id": "s1", "grid_properties": {"row_count": 2, "column_count": 2}}
                ]
            }
        return {"valueRange": value_range}

    monkeypatch.setattr(FeishuTableClient, "get", fake)
    with pytest.raises(ProjectTableSourceError, match="^upstream_invalid$"):
        services.read_project_table_source(
            ProjectTableLocator("SHEETS", "abc", "s1"), schema_only=schema_only
        )


@pytest.mark.parametrize("values", [None, {}, "", [["工号"], 5], [[{"工号": "nested"}]]])
def test_snapshot_rejects_invalid_outer_or_inner_shapes(values):
    from modules.integration.dto.project_tables import ProjectTableSourceError
    from modules.integration.use_cases.project_tables import _snapshot

    with pytest.raises(ProjectTableSourceError, match="^upstream_invalid$"):
        _snapshot(values, "SCHEMA")


ATTENDANCE_HEADERS = [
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


def test_attendance_header_profile_requires_the_third_row():
    from modules.integration.use_cases.project_tables import _snapshot

    result = _snapshot(
        [["填写说明"], [], ATTENDANCE_HEADERS.copy(), ["E1", "Alice", "线上", "20"]],
        "SOURCE",
        header_profile="ATTENDANCE",
    )
    assert result.headers == tuple(services.ATTENDANCE_COLUMNS)
    assert len(result.rows) == 1
    assert result.rows[0].values["员工编号"] == "E1"
    assert result.rows[0].values["项目名称"] is None
    assert result.rows[0].source_row == 4


def test_attendance_schema_profile_locates_header_without_returning_wage_rows(monkeypatch):
    from modules.integration.feishu.table_client import FeishuTableClient

    def fake(self, path, params=None):
        if path.endswith("/sheets/query"):
            return {
                "sheets": [
                    {"sheet_id": "s1", "grid_properties": {"row_count": 4, "column_count": 11}}
                ]
            }
        return {
            "valueRange": {
                "values": [
                    ["填写说明"],
                    [],
                    ATTENDANCE_HEADERS.copy(),
                    ["E1", "Alice", "线上", "20"],
                ]
            }
        }

    monkeypatch.setattr(FeishuTableClient, "get", fake)
    result = services.read_project_table_source(
        services.ProjectTableLocator("SHEETS", "abc", "s1"),
        schema_only=True,
        header_profile="ATTENDANCE",
    )
    assert result.headers == tuple(services.ATTENDANCE_COLUMNS)
    assert result.rows == ()


@pytest.mark.parametrize(
    "values,code",
    [
        ([], "attendance_headers_not_found"),
        ([[], [], ["工资天数"], ["20"]], "missing_attendance_columns"),
        ([[], [], ATTENDANCE_HEADERS[:-1], ["E1", "Alice", "20"]], "missing_attendance_columns"),
        ([[], [], [" 员工编号 ", " 工资天数 "], ["E1", "20"]], "missing_attendance_columns"),
    ],
)
def test_attendance_partial_or_decorated_headers_fail(values, code):
    from modules.integration.use_cases.project_tables import _snapshot

    with pytest.raises(services.ProjectTableSourceError, match=f"^{code}$"):
        _snapshot(values, "SOURCE", header_profile="ATTENDANCE")


def test_attendance_equal_headers_before_third_row_are_ignored():
    from modules.integration.use_cases.project_tables import _snapshot

    with pytest.raises(services.ProjectTableSourceError, match="^missing_attendance_columns$"):
        _snapshot(
            [ATTENDANCE_HEADERS.copy(), ATTENDANCE_HEADERS.copy(), ["E1", "20"]],
            "SOURCE",
            header_profile="ATTENDANCE",
        )


@pytest.mark.parametrize("alias", ["成员", "成员* ", " 成员\n "])
def test_attendance_duplicate_or_alias_columns_cannot_overwrite_identity(alias):
    from modules.integration.use_cases.project_tables import _snapshot

    headers = ATTENDANCE_HEADERS.copy()
    headers[1] = alias
    with pytest.raises(services.ProjectTableSourceError, match="^missing_attendance_columns$"):
        _snapshot(
            [[], [], headers, ["E1", "E2", "synthetic"]],
            "SOURCE",
            header_profile="ATTENDANCE",
        )


def test_attendance_headers_keep_empty_column_offsets_and_unnamed_evidence():
    from modules.integration.use_cases.project_tables import _snapshot

    snapshot = _snapshot(
        [
            ["合成说明"],
            [],
            ATTENDANCE_HEADERS.copy(),
            [
                "E1",
                "合成人员",
                "线上",
                "20",
                None,
                "源负责人",
                "SYN-P1",
                "合成项目",
                "",
                "原始备注",
            ],
        ],
        "SOURCE",
        header_profile="ATTENDANCE",
    )
    assert snapshot.headers == tuple(services.ATTENDANCE_COLUMNS)
    assert snapshot.rows[0].values["员工编号"] == "E1"
    assert snapshot.rows[0].values["成员"] == "合成人员"
    assert snapshot.rows[0].values["出勤总天数"] == "20"
    assert snapshot.rows[0].values["项目名称"] == "合成项目"
    assert snapshot.rows[0].original_nonempty_columns == (
        "员工编号",
        "成员",
        "员工类型（线上/线下）",
        "出勤总天数",
        "项目负责人",
        "项目编号",
        "项目名称",
        "备注",
    )


def test_multiple_sheets_require_explicit_selection(monkeypatch):
    from modules.integration.feishu.table_client import FeishuTableClient

    monkeypatch.setattr(
        FeishuTableClient,
        "get",
        lambda *a, **kw: {"sheets": [{"sheet_id": "s1"}, {"sheet_id": "s2"}]},
    )
    with pytest.raises(services.ProjectTableSourceError, match="source_selection_required"):
        services.resolve_project_table_source("https://test.feishu.cn/sheets/doc1")


def test_output_headers_follow_document_required_fields_and_conditional_identity():
    from modules.annotation.use_cases.output_source_validation import validate_output_headers

    validate_output_headers(("日期", "姓名", "项目名称", "工作类型", "出勤工时", "工号"))
    validate_output_headers(("日期", "姓名", "项目名称", "工作类型", "出勤工时", "人员类型"))

    with pytest.raises(services.ProjectTableSourceError) as error:
        validate_output_headers(("日期", "姓名", "项目名称", "工作类型", "工号"))
    assert error.value.missing_columns == ("出勤工时",)

    with pytest.raises(services.ProjectTableSourceError) as error:
        validate_output_headers(("日期", "姓名", "项目名称", "工作类型", "出勤工时"))
    assert set(error.value.missing_columns) == {"工号", "人员类型"}
