from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from modules.annotation.use_cases.operations import sources


def test_cost_lineage_reads_saved_legacy_snapshots_but_never_falls_back_for_id_snapshots():
    fact = SimpleNamespace(person_id=12)
    old = {"snapshot": {"role_costs": {"A:2026-10": ["2026-07-01", "hash"]}}}
    assert sources.position_cost_lineage(old, fact, "A", date(2026, 10, 16)) == [
        "2026-07-01",
        "hash",
    ]
    current = {
        "snapshot": {
            "position_cost_identity": True,
            "roles": {"12": {"position_id": 5, "company_id": 7}},
            "role_costs": {
                "A:2026-10": ["2026-07-01", "wrong"],
                "5:7:2026-10": ["2026-09-01", "right"],
            },
        }
    }
    assert sources.position_cost_lineage(current, fact, "A", date(2026, 10, 16)) == [
        "2026-09-01",
        "right",
    ]
    del current["snapshot"]["role_costs"]["5:7:2026-10"]
    assert sources.position_cost_lineage(current, fact, "A", date(2026, 10, 16)) is None


def test_source_normalizer_retains_canonical_columns_and_ignores_removed_columns():
    from modules.annotation.use_cases.output_normalization import normalize
    from modules.integration.services import ProjectTableRow

    project = SimpleNamespace(pk=1, project_code="P1", project_name="项目一")
    row = ProjectTableRow(
        "row1",
        {
            "项目名称": "项目一",
            "日期": "2026-10-16",
            "姓名": "外部甲",
            "人员类型": "兼职",
            "工作类型": "标注",
            "出勤工时": "8",
            "备注": "备注一",
            "子任务名称": "已移除列",
            "质检通过量": 9.25,
            "外部人员类型": "兼职",
        },
    )
    result = normalize(project, row, source_kind="BASE")
    assert result["raw_fields"]["人员类型"] == "兼职"
    assert result["normalized_fields"]["人员类型"] == "兼职"
    assert result["normalized_fields"]["备注"] == "备注一"
    for removed in ("子任务名称", "质检通过量", "外部人员类型"):
        assert removed not in result["raw_fields"]
        assert removed not in result["normalized_fields"]


def test_canonical_source_uses_collector_normalized_values_and_missing_fence():
    fact = SimpleNamespace(
        raw_fields={"人员类型": [{"text": "兼职"}]},
        normalized_fields={"人员类型": "兼职"},
        missing_columns=[],
    )
    assert sources.source_field_value(fact, "人员类型") == "兼职"
    fact.missing_columns = ["人员类型"]
    assert sources.source_field_value(fact, "人员类型") is None


def test_blank_source_type_uses_only_verified_person_type():
    fact = SimpleNamespace(person_type="", person_id=12)
    assert sources._classification(fact, "INTERNAL") == "internal"
    assert sources._classification(fact, "EXTERNAL") == "external"
    assert sources._classification(fact, None) == "unknown"
    unlinked = SimpleNamespace(person_type="", person_id=None)
    assert sources._classification(unlinked, "INTERNAL") == "unknown"


def test_explicit_source_person_type_conflict_is_not_overridden():
    fact = SimpleNamespace(person_type="EXTERNAL", person_id=12)
    assert sources._classification(fact, "INTERNAL") == "unknown"
    fact.person_type = "未分类"
    assert sources._classification(fact, "INTERNAL") == "internal"


def test_hr_identity_wins_over_employment_labels_but_not_vendor_category():
    for label in ("Full-time 全职", "QA", "线上实习生"):
        fact = SimpleNamespace(person_type=label, person_id=12, raw_fields={})
        assert sources._classification(fact, "INTERNAL") == "internal"
        assert sources._classification(fact, "EXTERNAL") == "external"
    fact.person_type = "兼职"
    assert sources._classification(fact, "INTERNAL") == "unknown"


def test_source_numeric_parser_enforces_existing_api_technical_bounds():
    for value in ("1e1000000", "1e-1000000", "0e1000000", "9" * 257):
        assert sources._decimal(value) is None
    assert sources._decimal("-1e-256") == Decimal("-1e-256")
    assert sources._decimal("1e256") == Decimal("1e256")
