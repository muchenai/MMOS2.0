import importlib

import pytest


def _adapter():
    try:
        return importlib.import_module("modules.integration.feishu.contract_values")
    except ModuleNotFoundError as exc:
        if exc.name == "modules.integration.feishu.contract_values":
            pytest.fail("native contract value adapter is missing")
        raise


def test_native_values_project_only_configured_fields():
    adapter = _adapter()
    mapping = {"合同名称": "fldName", "合同总金额": "fldAmount", "合同附件（超链接）": "fldUrl"}
    metadata = [
        {"field_id": "fldName", "field_name": "Name", "type": 1},
        {"field_id": "fldAmount", "field_name": "Amount", "type": 2},
        {"field_id": "fldUrl", "field_name": "Link", "type": 15},
    ]
    schema = adapter.validate_metadata(mapping, metadata)
    result = adapter.normalize_record(
        mapping,
        schema,
        {
            "Name": [{"type": "text", "text": "Hello"}],
            "Amount": 0,
            "Link": {"link": "https://example.com/a", "text": "open"},
            "2027-01费用": {"secret": "discard"},
        },
    )
    assert result == {
        "合同名称": "Hello",
        "合同总金额": "0",
        "合同附件（超链接）": {"url": "https://example.com/a", "text": "open"},
    }


def test_native_metadata_rejects_duplicate_names_and_incompatible_type():
    adapter = _adapter()
    mapping = {"合同名称": "a", "合同总金额": "b"}
    for metadata in (
        [
            {"field_id": "a", "field_name": "x", "type": 1},
            {"field_id": "b", "field_name": "x", "type": 2},
        ],
        [
            {"field_id": "a", "field_name": "x", "type": 1},
            {"field_id": "b", "field_name": "y", "type": 1},
        ],
    ):
        with pytest.raises(ValueError, match="contract_metadata_invalid"):
            adapter.validate_metadata(mapping, metadata)


def test_native_lookup_url_and_safe_row_error():
    adapter = _adapter()
    mapping = {"双签合同附件": "lookup"}
    schema = adapter.validate_metadata(
        mapping, [{"field_id": "lookup", "field_name": "Links", "type": 19, "ui_type": "Lookup"}]
    )
    assert adapter.normalize_record(
        mapping,
        schema,
        {"Links": {"type": 15, "value": [{"link": "https://example.com", "text": "signed"}]}},
    ) == {"双签合同附件": [{"url": "https://example.com", "text": "signed"}]}
    with pytest.raises(ValueError, match="contract_value_invalid") as failure:
        adapter.normalize_record(
            mapping, schema, {"Links": {"type": 15, "value": [{"secret": "do not expose"}]}}
        )
    assert failure.value.field == "双签合同附件"
    assert failure.value.__context__ is None


def test_invalid_metadata_is_sanitized_and_no_raw_value_leaks():
    adapter = _adapter()
    for metadata in (
        [{"field_id": [], "field_name": "secret", "type": 1}],
        [{"field_id": "a", "field_name": "bad\ud800", "type": 1}],
    ):
        with pytest.raises(ValueError, match="contract_metadata_invalid"):
            adapter.validate_metadata({"合同名称": "a"}, metadata)


def test_native_formula_requires_type_compatible_result():
    adapter = _adapter()
    mapping = {"是否物资采购": "f"}
    schema = adapter.validate_metadata(
        mapping, [{"field_id": "f", "field_name": "Formula", "type": 20}]
    )
    with pytest.raises(ValueError, match="contract_value_invalid"):
        adapter.normalize_record(
            mapping, schema, {"Formula": {"type": 7, "value": ["not a boolean"]}}
        )


def test_metadata_rejects_multiple_user_and_retyped_lookup():
    adapter = _adapter()
    with pytest.raises(ValueError, match="contract_metadata_invalid"):
        adapter.validate_metadata(
            {"负责人": "a"},
            [{"field_id": "a", "field_name": "Owner", "type": 11, "property": {"multiple": True}}],
        )
    with pytest.raises(ValueError, match="contract_metadata_invalid"):
        adapter.validate_metadata(
            {"双签合同附件": "a"},
            [{"field_id": "a", "field_name": "Link", "type": 19, "ui_type": "Other"}],
        )


def test_metadata_digest_changes_with_formula_result_type():
    adapter = _adapter()
    mapping = {"是否物资采购": "f"}
    a = adapter.validate_metadata(
        mapping, [{"field_id": "f", "field_name": "Formula", "type": 20, "property": {"type": 2}}]
    )
    b = adapter.validate_metadata(
        mapping, [{"field_id": "f", "field_name": "Formula", "type": 20, "property": {"type": 7}}]
    )
    assert adapter.metadata_digest(a) != adapter.metadata_digest(b)


def test_native_formula_metadata_result_type_object():
    adapter = _adapter()
    mapping = {"是否物资采购": "f"}
    schema = adapter.validate_metadata(
        mapping,
        [
            {
                "field_id": "f",
                "field_name": "是否物资采购",
                "type": 20,
                "property": {"type": {"data_type": 1}},
            }
        ],
    )
    assert schema["f"]["result_type"] == 1
    values = adapter.normalize_record(
        mapping,
        schema,
        {
            "是否物资采购": {"type": 1, "value": [{"type": "text", "text": "true"}]},
        },
    )
    assert values["是否物资采购"] == "true"


def test_native_text_preserves_url_segment_display_text_without_fetching():
    adapter = _adapter()
    mapping = {"AI提取结果": "f"}
    schema = adapter.validate_metadata(mapping, [{"field_id": "f", "field_name": "AI", "type": 1}])
    assert adapter.normalize_record(
        mapping,
        schema,
        {
            "AI": [
                {"type": "text", "text": "来源："},
                {"type": "url", "text": "合同原文", "link": "https://example.com/contract"},
                {"type": "text", "text": "\n已提取"},
            ]
        },
    ) == {"AI提取结果": "来源：合同原文\n已提取"}


@pytest.mark.parametrize(
    "segment",
    [
        {"type": "url", "text": "missing link"},
        {"type": "url", "text": "bad link", "link": True},
        {"type": "url", "link": "https://example.com"},
        {"type": "mention", "text": "unsupported"},
    ],
)
def test_native_text_rejects_malformed_or_unknown_segments(segment):
    adapter = _adapter()
    mapping = {"AI提取结果": "f"}
    schema = adapter.validate_metadata(mapping, [{"field_id": "f", "field_name": "AI", "type": 1}])
    with pytest.raises(ValueError, match="contract_value_invalid"):
        adapter.normalize_record(mapping, schema, {"AI": [segment]})


@pytest.mark.parametrize(
    "result", [{}, {"data_type": None}, {"data_type": True}, {"data_type": "1"}]
)
def test_native_formula_metadata_rejects_invalid_result_type_object(result):
    adapter = _adapter()
    with pytest.raises(ValueError, match="contract_metadata_invalid"):
        adapter.validate_metadata(
            {"是否物资采购": "f"},
            [
                {
                    "field_id": "f",
                    "field_name": "是否物资采购",
                    "type": 20,
                    "property": {"type": result},
                }
            ],
        )


def test_formula_result_must_match_metadata_result_type():
    adapter = _adapter()
    mapping = {"是否物资采购": "f"}
    schema = adapter.validate_metadata(
        mapping, [{"field_id": "f", "field_name": "Formula", "type": 20, "property": {"type": 7}}]
    )
    with pytest.raises(ValueError, match="contract_value_invalid"):
        adapter.normalize_record(mapping, schema, {"Formula": {"type": 2, "value": [1]}})


def test_metadata_rejects_collision_with_unmapped_field():
    adapter = _adapter()
    with pytest.raises(ValueError, match="contract_metadata_invalid"):
        adapter.validate_metadata(
            {"合同名称": "a"},
            [
                {"field_id": "a", "field_name": "Name", "type": 1},
                {"field_id": "unmapped", "field_name": "Name", "type": 1},
            ],
        )


def test_each_excluded_monthly_source_name_cannot_be_mapped():
    from modules.integration.feishu.contract_values import validate_metadata
    from modules.integration.use_cases.contract_fields import EXCLUDED_MONTHLY_FIELDS

    for name in EXCLUDED_MONTHLY_FIELDS:
        with pytest.raises(ValueError, match="contract_metadata_invalid"):
            validate_metadata(
                {"合同总金额": "a"}, [{"field_id": "a", "field_name": name, "type": 2}]
            )
    schema = validate_metadata(
        {"合同名称": "a"},
        [
            {"field_id": "a", "field_name": "Name", "type": 1},
            {"field_id": "excluded", "field_name": "2026-08费用", "type": 2},
        ],
    )
    assert schema["a"]["name"] == "Name"
