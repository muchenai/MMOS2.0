from types import SimpleNamespace

import pytest

from modules.annotation.use_cases.output_mapping import map_snapshot, preview_mapping
from modules.annotation.use_cases.output_normalization import normalize
from modules.integration.dto.project_tables import ProjectTableRow, ProjectTableSnapshot


def test_inspected_aliases_are_suggested_without_applying_until_explicit_mapping():
    headers = ("日期", "产出量（实际）", "被抽检量（质检填写）", "子项目", "备注")
    snapshot = ProjectTableSnapshot(
        headers,
        (
            ProjectTableRow(
                "row1", dict(zip(headers, ("2026-10-22", "10", "3", "子项", "说明"), strict=True))
            ),
        ),
        True,
        "SOURCE",
        (),
    )

    preview = preview_mapping(headers, {})
    assert preview["suggested_mapping"] == {
        "产出量": "产出量（实际）",
        "被抽检量": "被抽检量（质检填写）",
    }
    assert preview["field_mapping"] == {}
    assert preview["mapped_columns"] == ["日期", "备注"]
    assert map_snapshot(snapshot, {}) is snapshot

    mapped = map_snapshot(snapshot, preview["suggested_mapping"])
    assert mapped.headers == ("日期", "备注", "产出量", "被抽检量")
    assert mapped.rows[0].values == {
        "日期": "2026-10-22",
        "备注": "说明",
        "产出量": "10",
        "被抽检量": "3",
    }


def test_preview_marks_document_required_columns_separately_from_optional_columns():
    preview = preview_mapping(("日期", "姓名", "项目名称", "工作类型", "出勤工时", "工号"), {})

    assert preview["required_columns"] == ["日期", "姓名", "项目名称", "工作类型", "出勤工时"]
    assert preview["missing_required_columns"] == []


@pytest.mark.parametrize(
    ("headers", "mapping"),
    [
        (("实际产量", "产出量（实际）"), {}),
        (("产出量", "产出量（实际）"), {}),
        (("实际产量",), {"目标产量": "实际产量"}),
    ],
)
def test_ambiguous_canonical_or_already_used_alias_is_not_suggested(headers, mapping):
    assert preview_mapping(headers, mapping)["suggested_mapping"] == {}


def test_mapped_snapshot_preserves_physical_row_and_full_source_evidence():
    from modules.integration.use_cases.project_tables import _snapshot

    mapping = {"日期": "统计日", "工号": "员工编码", "项目名称": "项目"}
    snapshot = _snapshot(
        [["说明"], [], ["统计日", "员工编码", "项目", ""], ["2026-10-01", "E1", "Output", "extra"]],
        "SOURCE",
        field_mapping=mapping,
    )
    mapped = map_snapshot(snapshot, mapping)
    assert mapped.rows[0].source_row == 4
    assert mapped.rows[0].record_key == ""
    assert "__unnamed_column_4" in mapped.rows[0].original_nonempty_columns


def test_source_aliases_flow_through_preview_save_and_sync(output_fixture, monkeypatch):
    from types import SimpleNamespace

    from modules.annotation import services
    from modules.annotation.use_cases.output_sync import read_source
    from modules.integration import services as integration
    from modules.integration.use_cases.project_tables import _snapshot

    f = output_fixture
    mapping = {"日期": "统计日", "工号": "员工编码", "项目名称": "项目"}

    headers = [mapping.get(key, key) for key in integration.OUTPUT_COLUMNS]

    def read(*args, **kwargs):
        return _snapshot(
            [["说明"], [], headers],
            "SCHEMA",
            field_mapping=kwargs.get("field_mapping"),
        )

    monkeypatch.setattr(integration, "read_project_table_source", read)
    data = dict(
        version=0,
        table_url="https://tenant.feishu.cn/sheets/doc?sheet=s",
        field_mapping=mapping,
        mapping_confirmed=True,
    )
    assert services.preview_output_source(f.actor, f.project.pk, data)["actual_columns"] == headers
    saved = services.save_output_source(f.actor, f.project.pk, data)
    assert saved["status"] == "CONFIGURED"
    snapshot = read_source(
        SimpleNamespace(
            frozen_source={
                "kind": "FEISHU",
                "locator": {"kind": "SHEETS", "document_id": "doc", "table_id": "s"},
                "field_mapping": mapping,
            }
        )
    )
    assert snapshot.headers == tuple(headers)


def test_special_person_note_is_retained_as_optional_output_field():
    project = SimpleNamespace(pk=1, project_code="P1", project_name="Project A")
    row = ProjectTableRow(
        "row1",
        {
            "项目名称": "Project A",
            "日期": "2026-10-22",
            "人员类型": "项目汇总",
            "特殊人员备注": "特殊安排",
        },
    )

    normalized = normalize(project, row, source_kind="SHEETS")

    assert normalized["raw_fields"]["特殊人员备注"] == "特殊安排"
    assert normalized["normalized_fields"]["特殊人员备注"] == "特殊安排"


@pytest.mark.parametrize("previous, retained", [(None, None), ("", None), ("  ", None), ("7", 7)])
def test_removed_output_column_does_not_count_retained_base_value(previous, retained):
    from modules.annotation.use_cases.output_effective_quantity import OutputAcceptanceScope
    from modules.annotation.use_cases.output_queries import summarize_output_rows

    project = SimpleNamespace(pk=1, project_name="Project A", project_code="P1")
    row = ProjectTableRow(
        "record1",
        {
            "项目名称": project.project_name,
            "日期": "2026-10-10",
            "人员类型": "外部",
            "姓名": "外部甲",
            "工作类型": "标注",
            "出勤工时": "8",
            "有效产出量": "4",
        },
    )
    old = SimpleNamespace(raw_fields={"产出量": previous})
    fields = normalize(project, row, source_kind="BASE", old=old)
    assert fields["raw_fields"]["产出量"] == previous
    assert fields["output_quantity"] == retained
    fact = SimpleNamespace(**fields, project_id=project.pk, missing_columns=["产出量"])
    summary = summarize_output_rows(
        project.pk, [fact], include_completeness=True, acceptance_scope=OutputAcceptanceScope([])
    )
    assert summary["totals"] == {"attendance_hours": "8"}
    assert summary["incomplete_metrics"] == ["output_quantity", "effective_quantity"]
