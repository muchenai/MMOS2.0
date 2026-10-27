from decimal import Decimal
from types import SimpleNamespace

from modules.annotation.use_cases.operations import sources


def test_qc_mapping_never_uses_effective_without_explicit_mapping():
    fact = SimpleNamespace(effective_quantity=Decimal(12), raw_fields={"通过": "9.25"})
    assert sources.mapped_quantity(fact, "") is None
    assert sources.mapped_quantity(fact, "normalized:effective_quantity") == Decimal(12)
    assert sources.mapped_quantity(fact, "raw:通过") == Decimal("9.25")


def test_qc_mapping_rejects_malformed_nonfinite_and_rich_values():
    for value in ["NaN", "Inf", {"value": 12}, [12], "twelve", True, ""]:
        assert (
            sources.mapped_quantity(SimpleNamespace(raw_fields={"通过": value}), "raw:通过") is None
        )


def test_source_normalizer_retains_explicit_qc_and_category_columns():
    from modules.annotation.use_cases.output_normalization import normalize
    from modules.integration.services import ProjectTableRow

    project = SimpleNamespace(pk=1, project_code="P1")
    row = ProjectTableRow(
        "row1",
        {
            "日期": "2026-10-16",
            "姓名": "外部甲",
            "人员类型": "EXTERNAL",
            "质检通过量": 9.25,
            "外部人员类型": "兼职",
        },
    )
    result = normalize(project, row, source_kind="BASE")
    assert result["raw_fields"]["质检通过量"] == 9.25
    assert result["normalized_fields"]["质检通过量"] == "9.25"
    assert result["raw_fields"]["外部人员类型"] == "兼职"


def test_required_mapped_column_missing_does_not_reuse_preserved_old_value():
    fact = SimpleNamespace(
        effective_quantity=Decimal(99),
        raw_fields={"质检通过量": "99"},
        missing_columns=["有效产出量", "质检通过量"],
    )
    assert sources.mapped_quantity(fact, "normalized:effective_quantity") is None
    assert sources.mapped_quantity(fact, "raw:质检通过量") is None


def test_canonical_source_uses_collector_normalized_values_and_missing_fence():
    fact = SimpleNamespace(
        raw_fields={"外部人员类型": [{"text": "兼职"}], "质检通过量": " 9 "},
        normalized_fields={"外部人员类型": "兼职", "质检通过量": "9"},
        missing_columns=[],
    )
    assert sources.source_field_value(fact, "外部人员类型") == "兼职"
    assert sources.mapped_quantity(fact, "raw:质检通过量") == Decimal(9)
    fact.normalized_fields["质检通过量"] = None
    assert sources.mapped_quantity(fact, "raw:质检通过量") is None
    fact.missing_columns = ["外部人员类型", "质检通过量"]
    assert sources.source_field_value(fact, "外部人员类型") is None
    assert sources.mapped_quantity(fact, "raw:质检通过量") is None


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
    assert sources._classification(fact, "INTERNAL") == "unknown"


def test_source_numeric_parser_enforces_existing_api_technical_bounds():
    for value in ("1e1000000", "1e-1000000", "0e1000000", "9" * 257):
        assert sources._decimal(value) is None
        assert (
            sources.mapped_quantity(
                SimpleNamespace(raw_fields={"质检通过量": value}), "raw:质检通过量"
            )
            is None
        )
    assert sources._decimal("-1e-256") == Decimal("-1e-256")
    assert sources._decimal("1e256") == Decimal("1e256")
