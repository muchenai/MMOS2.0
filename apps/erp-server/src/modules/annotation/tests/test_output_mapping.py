import pytest

from modules.annotation.use_cases.output_mapping import map_snapshot, preview_mapping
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
