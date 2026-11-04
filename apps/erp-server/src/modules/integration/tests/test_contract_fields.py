"""Synthetic contract values only; no real records, Django or network fixtures."""

import json
from decimal import Decimal
from importlib import import_module, util

import pytest

MODULE = "modules.integration.use_cases.contract_fields"


def fields():
    assert util.find_spec(MODULE) is not None, "contract whitelist implementation is missing"
    return import_module(MODULE)


def test_allowlist_drops_unknown_and_monthly_expenses():
    api = fields()
    assert len(api.CONTRACT_FIELDS) == len(set(api.CONTRACT_FIELDS)) == 40
    raw = {
        "name_id": "样例合同",
        "2026-08费用": 99,
        "unexpected": {"password": "synthetic-secret", "nested": [object()]},
    }
    assert api.filter_contract_fields(raw, {"合同名称": "name_id"}) == {"合同名称": "样例合同"}


def test_preset_has_35_mapped_and_5_explicitly_unavailable_fields():
    api = fields()
    status = api.field_status(dict(api.KNOWN_SOURCE_MAPPING))
    assert len(status) == 40
    missing = {name for name, info in status.items() if info["status"] == "source_unavailable"}
    assert missing == {"合同扫描件附件", "合同月数", "月均费用", "预算科目", "本月费用"}
    assert len(api.KNOWN_SOURCE_MAPPING) == 35
    assert status["合同附件（超链接）"] == {
        "status": "mapped",
        "source_field_id": "fldYKjupUK",
    }
    assert status["本月费用"] == {"status": "source_unavailable", "source_field_id": None}
    assert api.filter_contract_fields({"合同名称": "not-a-source-id"}, {}) == {}
    with pytest.raises(TypeError):
        api.KNOWN_SOURCE_MAPPING["本月费用"] = "invented"


def test_all_65_monthly_columns_are_excluded_but_canonical_formulas_remain():
    api = fields()
    monthly = ["2026-08费用", "2026-09费用", "2026-10费用", "2026-11费用", "2026-12费用"]
    monthly += [f"{year}-{month:02d}费用" for year in range(2027, 2032) for month in range(1, 13)]
    assert len(monthly) == 65
    assert set(api.EXCLUDED_MONTHLY_FIELDS) == set(monthly)
    raw = dict.fromkeys(monthly, {"nested": "synthetic-secret"})
    raw.update({"months": 0, "average": None, "this_month": Decimal("0.00")})
    assert api.filter_contract_fields(
        raw, {"合同月数": "months", "月均费用": "average", "本月费用": "this_month"}
    ) == {"合同月数": "0", "月均费用": None, "本月费用": "0.00"}
    for name in monthly:
        with pytest.raises(api.ContractFieldError, match="contract_mapping_invalid"):
            api.filter_contract_fields({}, {name: "arbitrary_id"})


@pytest.mark.parametrize(
    "mapping",
    [
        [],
        {"unknown": "id"},
        {"合同名称": ""},
        {"合同名称": " "},
        {"合同名称": None},
        {"合同名称": "same", "合同编号": "same"},
        {"合同名称": "id" * 257},
        {"合同名称": {"secret": "value"}},
        {"合同名称": "2026-08费用"},
    ],
)
def test_invalid_mapping_has_safe_errors(mapping):
    api = fields()
    with pytest.raises(api.ContractFieldError) as caught:
        api.filter_contract_fields({}, mapping)
    assert caught.value.code == "contract_mapping_invalid"
    assert str(caught.value) == "contract_mapping_invalid"
    assert caught.value.__cause__ is None


def test_absent_null_zero_false_and_empty_are_distinct():
    api = fields()
    mapping = {
        "合同名称": "absent",
        "合同总金额": "amount",
        "人工已复核": "reviewed",
        "合同期": "term",
        "合同到期日期": "end",
    }
    result = api.filter_contract_fields(
        {"amount": 0, "reviewed": False, "term": "", "end": None}, mapping
    )
    assert result == {"合同总金额": "0", "人工已复核": False, "合同期": "", "合同到期日期": None}
    assert api.field_status(mapping)["合同到期日期"]["status"] == "mapped"


def test_textual_numbers_and_new_source_selects_are_not_coerced():
    api = fields()
    assert api.filter_contract_fields(
        {
            "seats": "0010",
            "price": "12.3400/台",
            "quantity": "0",
            "kind": "框架协议",
            "status": "租赁/服务合同",
            "processing": "未来新增状态",
        },
        {
            "工位数": "seats",
            "单价": "price",
            "数量（面积/台数等）": "quantity",
            "合同类型": "kind",
            "合同状态": "status",
            "智能文档处理状态": "processing",
        },
    ) == {
        "工位数": "0010",
        "单价": "12.3400/台",
        "数量（面积/台数等）": "0",
        "合同类型": "框架协议",
        "合同状态": "租赁/服务合同",
        "智能文档处理状态": "未来新增状态",
    }


@pytest.mark.parametrize(
    "value,want",
    [
        (Decimal("12345678901234567890.123400"), "12345678901234567890.123400"),
        ("0.000001", "0.000001"),
        (-2, "-2"),
        (1.25, "1.25"),
    ],
)
def test_decimal_results_serialize_without_rounding(value, want):
    api = fields()
    assert api.filter_contract_fields({"n": value}, {"合同总金额": "n"}) == {"合同总金额": want}


@pytest.mark.parametrize(
    "value,want",
    [
        ("2026/11/03", "2026-11-03"),
        ("2026-11-03", "2026-11-03"),
        ("2026-11-03T08:30:00+08:00", "2026-11-03T00:30:00Z"),
        (0, "1970-01-01T00:00:00Z"),
    ],
)
def test_dates_have_explicit_safe_normalization(value, want):
    api = fields()
    assert api.filter_contract_fields({"d": value}, {"签订日期": "d"}) == {"签订日期": want}


def test_three_attachment_slots_remain_independent_and_are_defensive_projections():
    api = fields()
    raw = {
        "scan": [
            {
                "file_token": "scan-token",
                "name": "scan.pdf",
                "type": "application/pdf",
                "size": 0,
                "url": "https://files.example.test/scan",
                "private": {"secret": 1},
            }
        ],
        "signed": [{"text": "双方盖章", "url": "https://example.test/signed"}],
        "extra": [{"token": "extra-token", "name": "extra.pdf", "mobile": "sensitive"}],
        "link": {"text": "合同附件", "url": "https://example.test/extra", "secret": "drop"},
    }
    result = api.filter_contract_fields(
        raw,
        {
            "合同扫描件": "scan",
            "双签合同附件": "signed",
            "合同扫描件附件": "extra",
            "合同附件（超链接）": "link",
        },
    )
    assert result == {
        "合同扫描件": [
            {
                "token": "scan-token",
                "name": "scan.pdf",
                "mime": "application/pdf",
                "size": 0,
                "url": "https://files.example.test/scan",
            }
        ],
        "双签合同附件": [{"text": "双方盖章", "url": "https://example.test/signed"}],
        "合同扫描件附件": [{"token": "extra-token", "name": "extra.pdf"}],
        "合同附件（超链接）": {"text": "合同附件", "url": "https://example.test/extra"},
    }
    result["合同扫描件"][0]["name"] = "changed"
    raw["signed"][0]["url"] = "https://example.test/changed"
    assert raw["scan"][0]["name"] == "scan.pdf"
    assert result["双签合同附件"][0]["url"] == "https://example.test/signed"


def test_explicit_name_alias_uses_source_id_only():
    api = fields()
    assert api.filter_contract_fields(
        {"fldYKjupUK": "https://example.test/contract", "合同附件": "https://example.test/wrong"},
        {"合同附件（超链接）": "fldYKjupUK"},
    ) == {"合同附件（超链接）": "https://example.test/contract"}


def test_users_project_only_opaque_id_and_display_name():
    api = fields()
    raw = {
        "owner": [
            {
                "id": "ou_synthetic",
                "name": "样例人员",
                "email": "private@example.test",
                "mobile": "private",
                "avatar_url": "https://example.test/avatar",
            }
        ],
        "creator": {"id": "ou_creator", "name": "创建人", "department": {"sensitive": True}},
    }
    assert api.filter_contract_fields(raw, {"负责人": "owner", "创建人": "creator"}) == {
        "负责人": [{"id": "ou_synthetic", "name": "样例人员"}],
        "创建人": [{"id": "ou_creator", "name": "创建人"}],
    }


@pytest.mark.parametrize("value", [False, 0, "0.00", [1, "源结果", False, None]])
def test_formulas_preserve_source_result_without_recalculation(value):
    api = fields()
    expected = "0" if type(value) is int else value
    if isinstance(value, list):
        expected = ["1", "源结果", False, None]
    assert api.filter_contract_fields({"f": value}, {"是否物资采购": "f"}) == {
        "是否物资采购": expected
    }


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "data:text/html,private",
        "//example.test/a",
        "https://user:pass@example.test/a",
        "https://example.test/\nprivate",
        "file:///private",
        "https://",
        " https://example.test/a",
        "https://example.test:bad/a",
        "https://example.test\\@evil.test/a",
    ],
)
@pytest.mark.parametrize("field", ["申请编号", "合同附件（超链接）", "双签合同附件", "合同扫描件"])
def test_unsafe_urls_fail_with_sanitized_row_error(url, field):
    api = fields()
    value = [url] if field == "双签合同附件" else url
    if field == "合同扫描件":
        value = [{"token": "synthetic", "url": url}]
    with pytest.raises(api.ContractFieldError) as caught:
        api.filter_contract_fields({"id": value}, {field: "id"})
    assert caught.value.code == "contract_value_invalid"
    assert caught.value.field == field
    assert str(caught.value) == "contract_value_invalid"
    assert url not in repr(caught.value)
    assert caught.value.__cause__ is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("合同名称", {"text": "undocumented"}),
        ("工位数", 1),
        ("人工已复核", 0),
        ("合同总金额", True),
        ("合同总金额", float("nan")),
        ("合同总金额", "Infinity"),
        ("合同总金额", "1e100000"),
        ("合同总金额", "0.0000000000001"),
        ("签订日期", "2026-02-30"),
        ("签订日期", "2026-11-03T10:00:00"),
        ("签订日期", True),
        ("签订日期", 10**30),
        ("合同扫描件", {"token": "synthetic"}),
        ("合同扫描件", [{"token": "synthetic", "size": -1}]),
        ("合同扫描件", [{"token": "synthetic", "size": True}]),
        ("合同扫描件", [{"file_token": "a", "token": "b"}]),
        ("负责人", [{"name": "missing-id"}]),
        ("负责人", [{"id": "a"}, {"id": "b"}]),
        ("双签合同附件", [{"token": "not-url-lookup"}]),
        ("双签合同附件", {"value": [{"url": "https://example.test/unknown-shape"}]}),
        ("双签合同附件", [["https://example.test/deep"]]),
        ("是否物资采购", {"value": 1, "private": "synthetic-secret"}),
        ("是否物资采购", [[[[1]]]]),
        ("是否物资采购", [1] * 101),
        ("合同名称", "x" * 100_001),
        ("合同扫描件", [{"token": "x"}] * 101),
    ],
    ids=lambda value: type(value).__name__,
)
def test_bad_known_values_fail_closed_without_raw_exception_context(field, value):
    api = fields()
    with pytest.raises(api.ContractFieldError) as caught:
        api.filter_contract_fields({"id": value}, {field: "id"})
    assert caught.value.code == "contract_value_invalid"
    assert caught.value.field == field
    assert caught.value.args == ("contract_value_invalid",)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_invalid_raw_container_is_sanitized():
    api = fields()
    with pytest.raises(api.ContractFieldError, match="contract_row_invalid"):
        api.filter_contract_fields([{"sensitive": "not-a-record"}], {})


@pytest.mark.parametrize("value", ["0e100000", Decimal("-0e100000")])
def test_zero_exponents_cannot_expand_unbounded_decimal_output(value):
    api = fields()
    with pytest.raises(api.ContractFieldError, match="contract_value_invalid"):
        api.filter_contract_fields({"n": value}, {"合同总金额": "n"})


def test_every_canonical_slot_can_represent_null_without_becoming_unavailable():
    api = fields()
    names = (
        "合同编号",
        "申请编号",
        "合同名称",
        "合同类型",
        "合同扫描件",
        "双签合同附件",
        "合同附件（超链接）",
        "申请事由",
        "工位数",
        "合同状态",
        "签订日期",
        "合同开始日期",
        "合同到期日期",
        "甲方名称",
        "乙方名称",
        "甲方银行账户信息",
        "乙方银行账户信息（含账号、开户行、名称）",
        "单价",
        "数量（面积/台数等）",
        "合同总金额",
        "标的物（项目/用途/地点）",
        "合同主要条款（付款周期/单价/计价方式/付款周期及方式等）",
        "负责人",
        "创建人",
        "创建时间",
        "最后更新时间",
        "合同期",
        "AI提取结果",
        "合同扫描件附件",
        "人工已复核",
        "智能文档处理错误",
        "智能文档处理文件ID",
        "智能文档处理状态",
        "合同月数",
        "月均费用",
        "预算科目",
        "本月费用",
        "采购发生月份",
        "采购发生金额",
        "是否物资采购",
    )
    mapping = {name: f"source_{index}" for index, name in enumerate(names)}
    result = api.filter_contract_fields(dict.fromkeys(mapping.values()), mapping)
    assert result == dict.fromkeys(names)
    assert all(info["status"] == "mapped" for info in api.field_status(mapping).values())


@pytest.mark.parametrize("encoded", [r'"\ud800"', r'"\udc00"'], ids=["high", "low"])
@pytest.mark.parametrize(
    "field",
    ["合同名称", "合同附件（超链接）", "双签合同附件", "合同扫描件", "负责人", "是否物资采购"],
)
def test_lone_surrogates_from_json_raise_sanitized_row_error(encoded, field):
    api = fields()
    text = json.loads(encoded)
    values = {
        "合同名称": text,
        "合同附件（超链接）": {"url": f"https://example.test/{text}"},
        "双签合同附件": [{"url": "https://example.test/signed", "text": text}],
        "合同扫描件": [{"token": "synthetic", "name": text}],
        "负责人": [{"id": "ou_synthetic", "name": text}],
        "是否物资采购": [text],
    }
    with pytest.raises(api.ContractFieldError) as caught:
        api.filter_contract_fields({"id": values[field]}, {field: "id"})
    assert caught.value.code == "contract_value_invalid"
    assert caught.value.field == field
    assert caught.value.args == ("contract_value_invalid",)
    assert str(caught.value) == "contract_value_invalid"
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_valid_supplementary_unicode_survives_and_can_be_utf8_encoded():
    api = fields()
    text = "样例😀𠀀"
    # JSON's valid UTF-16 surrogate pair decodes to an ordinary Unicode scalar.
    assert json.loads(r'"\ud83d\ude00"') == "😀"
    result = api.filter_contract_fields(
        {
            "name": text,
            "file": [{"token": "synthetic", "name": text}],
            "owner": [{"id": "ou_synthetic", "name": text}],
            "formula": [text],
        },
        {"合同名称": "name", "合同扫描件": "file", "负责人": "owner", "是否物资采购": "formula"},
    )
    assert result == {
        "合同名称": "样例😀𠀀",
        "合同扫描件": [{"token": "synthetic", "name": "样例😀𠀀"}],
        "负责人": [{"id": "ou_synthetic", "name": "样例😀𠀀"}],
        "是否物资采购": ["样例😀𠀀"],
    }
    assert json.loads(json.dumps(result, ensure_ascii=False).encode("utf-8")) == result
