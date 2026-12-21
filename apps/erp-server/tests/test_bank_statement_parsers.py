"""Synthetic statements retain bank layouts, never customer transaction values."""

from io import BytesIO

import pytest
from openpyxl import Workbook

from modules.annotation.use_cases.bank_imports.parsers import StatementError, parse_statement


def workbook(headers, rows, *, header_row=1, metadata=None):
    book = Workbook()
    sheet = book.active
    for cell, value in (metadata or {}).items():
        sheet[cell] = value
    for offset, value in enumerate(headers, 1):
        sheet.cell(header_row, offset, value)
    for index, row in enumerate(rows, header_row + 1):
        for offset, value in enumerate(row, 1):
            sheet.cell(index, offset, value)
    output = BytesIO()
    book.save(output)
    return output.getvalue()


ICBC = [
    "凭证号",
    "对方账号",
    "交易时间",
    "转入",
    "转出",
    "余额",
    "对方单位",
    "用途",
    "摘要",
    "附言",
]
RURAL = [
    "序号",
    "交易流水号",
    "交易日期",
    "币种",
    "收入金额",
    "支出金额",
    "余额",
    "交易账号",
    "对方银行",
    "对方账户名",
    "对方账号",
    "交易渠道",
    "用途",
    "备注",
    "摘要",
]
BOC = [
    "交易类型",
    "付款人开户行",
    "付款人开户行号",
    "付款人开户行名称",
    "付款人账号",
    "付款人名称",
    "收款人开户行",
    "收款人开户行号",
    "收款人账号",
    "收款人名称",
    "交易日期",
    "交易时间",
    "币种",
    "交易金额",
    "账户余额",
    "交易渠道",
    "业务类型",
    "交易流水号",
    "交易码",
    "参考号",
    "凭证号",
    "凭证种类",
    "记录标识号",
    "摘要",
    "用途",
    "附言",
]
CMB = (
    [
        "账号",
        "名称",
        "币种",
        "交易日",
        "交易时间",
        "起息日",
        "交易类型",
        "借方金额",
        "贷方金额",
        "余额",
        "摘要",
        "流水号",
    ]
    + [f"字段{i}" for i in range(13, 20)]
    + ["收付方名称", "收付方账号"]
    + [f"字段{i}" for i in range(22, 30)]
    + ["冲账标志"]
)


def test_icbc_repeat_voucher_is_not_unique_and_exact_decimal():
    source = workbook(
        ICBC,
        [
            [
                "重复凭证",
                "00123",
                "2026-11-01 09:01:02",
                "1,234.50",
                "",
                "2234.50",
                "",
                "测试",
                "入款",
                "",
            ],
            [
                "重复凭证",
                "00456",
                "2026-11-01 09:01:02",
                "1,234.50",
                "",
                "3469.00",
                "甲",
                "",
                "入款",
                "",
            ],
        ],
        header_row=2,
    )
    result = parse_statement(source, account_number="000999")
    assert result.format == "ICBC"
    assert len(result.rows) == 2
    assert str(result.rows[0].income) == "1234.50"
    assert result.rows[0].counterparty_account == "00123"
    assert result.rows[0].reliable_reference == ""


def test_icbc_without_own_account_uses_selected_account():
    result = parse_statement(
        workbook(ICBC, [["p", "00123", "2026-11-01", 1, "", 1, "客户", "", "", ""]]),
        account_number="000999",
    )
    assert result.rows[0].valid
    assert result.rows[0].counterparty_account == "00123"


def test_icbc_own_account_column_must_match_selected_account():
    source = workbook(
        [*ICBC, "本方账号"], [["p", "00123", "2026-11-01", 1, "", 1, "客户", "", "", "", "000888"]]
    )
    with pytest.raises(StatementError, match="不一致"):
        parse_statement(source, account_number="000999")


def test_rural_text_accounts_currency_and_error_rows():
    source = workbook(
        RURAL,
        [
            [
                1,
                "r1",
                "20261101",
                "人民币",
                "10.01",
                "",
                "10.01",
                "000999",
                "",
                "甲",
                "00123",
                "",
                "",
                "",
                "测试",
            ],
            [2, "r2", "20261102", "USD", 1, "", 2, "000999", "", "甲", "00123", "", "", "", "测试"],
            [3, "r3", "20261102", "CNY", 1, 1, 2, "000999", "", "甲", "00123", "", "", "", "测试"],
        ],
    )
    result = parse_statement(source, account_number="000999")
    assert result.rows[0].valid
    assert not result.rows[1].valid
    assert "币种" in result.rows[1].error
    assert not result.rows[2].valid


def test_foreign_own_account_rejected():
    source = workbook(
        RURAL,
        [[1, "r1", "20261101", "CNY", 1, "", 1, "000888", "", "甲", "00123", "", "", "", "测试"]],
    )
    with pytest.raises(StatementError, match="账户"):
        parse_statement(source, account_number="000999")


def test_precision_lost_numeric_account_not_silently_accepted():
    source = workbook(
        RURAL,
        [
            [
                1,
                "r1",
                "20261101",
                "CNY",
                1,
                "",
                1,
                "000999",
                "",
                "甲",
                123456789012345678,
                "",
                "",
                "",
                "测试",
            ]
        ],
    )
    result = parse_statement(source, account_number="000999")
    assert not result.rows[0].valid
    assert "文本" in result.rows[0].error


def test_missing_own_account_and_overlong_identifier_are_error_rows():
    source = workbook(
        RURAL,
        [
            [1, "r1", "20261101", "CNY", 1, "", 1, "", "", "甲", "00123", "", "", "", "测试"],
            [
                2,
                "r2",
                "20261101",
                "CNY",
                1,
                "",
                2,
                "000999",
                "",
                "甲",
                "1" * 101,
                "",
                "",
                "",
                "测试",
            ],
        ],
    )
    result = parse_statement(source, account_number="000999")
    assert all(not row.valid for row in result.rows)


def test_boc_direction_crosschecks_own_account():
    row = [
        "来账",
        "",
        "",
        "",
        "00123",
        "甲",
        "",
        "",
        "000999",
        "公司",
        "20261101",
        "090102",
        "CNY",
        "10.02",
        "100.02",
        "",
        "",
        "b1",
        "",
        "",
        "",
        "",
        "record1",
        "测试",
        "",
        "",
    ]
    result = parse_statement(
        workbook(BOC, [row], header_row=9, metadata={"B2": "查询账号：000999"}),
        account_number="000999",
    )
    assert result.rows[0].valid
    assert result.rows[0].transaction_at.hour == 9
    assert str(result.rows[0].income) == "10.02"
    row[0] = "往账"
    assert (
        not parse_statement(workbook(BOC, [row], header_row=9), account_number="000999")
        .rows[0]
        .valid
    )


def test_cmb_trimmed_export_warns_and_keeps_rows():
    row = (
        [
            "000999",
            "公司",
            "CNY",
            "20261101",
            "09:01:02",
            "20261101",
            "转入",
            "",
            "10.03",
            "110.03",
            "测试",
            "c1",
        ]
        + [""] * 7
        + ["甲", "00123"]
        + [""] * 8
        + [""]
    )
    result = parse_statement(
        workbook(CMB, [row], header_row=13, metadata={"A5": "交易笔数：321"}),
        account_number="000999",
    )
    assert result.format == "CMB"
    assert result.rows[0].valid
    assert result.warnings


def test_bad_archive_is_safe_error():
    with pytest.raises(StatementError, match="xlsx"):
        parse_statement(b"not an archive", account_number="000999")


def test_boc_actual_bilingual_currency_and_after_balance_headers():
    headers = [name + "[ Trade Label ]" for name in BOC]
    headers[12] = "交易货币[ Trade Currency ]"
    headers[14] = "交易后余额[ After-transaction balance ]"
    row = [
        "来账",
        "",
        "",
        "",
        "00123",
        "甲",
        "",
        "",
        "000999",
        "公司",
        "20261101",
        "090102",
        "CNY",
        "10.02",
        "100.02",
        "",
        "",
        "b1",
        "",
        "",
        "",
        "",
        "record1",
        "测试",
        "",
        "",
    ]
    result = parse_statement(workbook(headers, [row], header_row=9), account_number="000999")
    assert result.rows[0].valid
    assert str(result.rows[0].bank_balance) == "100.02"


def test_cmb_exact_account_column_wins_over_account_name_when_reordered():
    headers = ["账号名称"] + CMB
    row = (
        [
            "公司",
            "000999",
            "公司",
            "CNY",
            "20261101",
            "09:01:02",
            "20261101",
            "转入",
            "",
            "10.03",
            "110.03",
            "测试",
            "c1",
        ]
        + [""] * 7
        + ["甲", "00123"]
        + [""] * 8
        + [""]
    )
    assert parse_statement(workbook(headers, [row]), account_number="000999").rows[0].valid


def test_icbc_actual_amount_headers():
    headers = [
        "转入金额" if item == "转入" else "转出金额" if item == "转出" else item for item in ICBC
    ]
    assert (
        parse_statement(
            workbook(headers, [["p", "00123", "2026-11-01", 1, "", 1, "甲", "", "测试", ""]]),
            account_number="000999",
        )
        .rows[0]
        .valid
    )


def test_boc_signed_outflow_and_separate_query_account_metadata():
    row = [
        "往账",
        "",
        "",
        "",
        "000999",
        "公司",
        "",
        "",
        "00123",
        "甲",
        "20261101",
        "090102",
        "CNY",
        "-10.02",
        "100.02",
        "",
        "",
        "b1",
        "",
        "",
        "",
        "",
        "record1",
        "测试",
        "",
        "",
    ]
    source = workbook(
        BOC,
        [row],
        header_row=9,
        metadata={"A2": "查询账号[ Account ]", "B2": "000999", "A3": "总笔数[ Count ]", "B3": 1},
    )
    result = parse_statement(source, account_number="000999")
    assert result.rows[0].valid and str(result.rows[0].expense) == "10.02"
    with pytest.raises(StatementError, match="账户"):
        parse_statement(source, account_number="000888")


def test_separate_cmb_count_metadata_warns():
    row = (
        [
            "000999",
            "公司",
            "CNY",
            "20261101",
            "09:01:02",
            "20261101",
            "转入",
            "",
            "10.03",
            "110.03",
            "测试",
            "c1",
        ]
        + [""] * 7
        + ["甲", "00123"]
        + [""] * 8
        + [""]
    )
    result = parse_statement(
        workbook(CMB, [row], header_row=13, metadata={"A11": "记录条数", "B11": 321}),
        account_number="000999",
    )
    assert result.warnings


def test_icbc_metadata_matches_selected_account_without_manual_confirmation():
    source = workbook(
        ICBC,
        [["凭证", "00123", "2026-11-01 09:00:00", "10", "", "110", "客户", "", "收入", ""]],
        header_row=3,
        metadata={"A1": "本方账号", "B1": "000999"},
    )
    result = parse_statement(source, account_number="000999")
    assert result.rows[0].valid


def test_icbc_metadata_mismatch_is_rejected_without_manual_confirmation():
    source = workbook(
        ICBC,
        [["凭证", "00123", "2026-11-01 09:00:00", "10", "", "110", "客户", "", "收入", ""]],
        header_row=3,
        metadata={"A1": "本方账号：000888"},
    )
    with pytest.raises(StatementError, match="不一致"):
        parse_statement(source, account_number="000999")


@pytest.mark.parametrize(
    "currency,amount",
    [("USD", "10.00"), ("CNY", "1,2,3.45"), ("CNY", "1，23"), ("CNY", "1,23,000.00")],
)
def test_icbc_invalid_currency_or_malformed_amount_is_never_postable(currency, amount):
    content = workbook(
        [*ICBC, "币种"],
        [["证", "00123", "2026-11-01 09:00:00", amount, "", "110", "甲", "", "测试", "", currency]],
    )
    row = parse_statement(content, account_number="000999").rows[0]
    assert not row.valid
    assert ("币种" if currency == "USD" else "金额") in row.error


@pytest.mark.parametrize(
    "first,second_header",
    [("", "交易币种"), ("CNY", "交易币种"), ("人民币", "交易货币"), ("CNY", "币种")],
)
def test_all_currency_columns_are_checked(first, second_header):
    content = workbook(
        [*ICBC, "币种", second_header],
        [
            ["证", "00123", "2026-11-01", "10", "", "110", "甲", "", "摘要", "", first, "USD"],
        ],
    )
    row = parse_statement(content, account_number="000999").rows[0]
    assert not row.valid and "币种" in row.error


@pytest.mark.parametrize(
    "own, amount, valid",
    [("000999", "10.00", True), ("001111", "10.00", False), ("000999", "1000", False)],
)
def test_own_account_and_money_aliases_must_agree(own, amount, valid):
    raw = workbook(
        ICBC + ["本方账户", "本方账号", "转入金额"],
        [
            [
                "a",
                "00123",
                "2026-11-01 09:00:00",
                "10",
                "",
                "110",
                "甲",
                "",
                "测试",
                "",
                own,
                "000999",
                amount,
            ]
        ],
    )
    row = parse_statement(raw, account_number="000999").rows[0]
    assert row.valid is valid
    if not valid:
        assert "列内容冲突" in row.error
