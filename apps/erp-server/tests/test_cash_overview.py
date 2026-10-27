"""Cash totals use journal facts once, retaining malformed-source diagnostics."""

from decimal import Decimal

import pytest

from modules.annotation.use_cases.operations import cash_queries


def row(identity, **changes):
    return {
        "id": identity,
        "business_date": "2026-10-02",
        "payer": "甲",
        "income": "0.00",
        "expense": "0.00",
        "is_opening": False,
        "status": "ACTIVE",
        "allocations": [],
        **changes,
    }


def test_cash_totals_and_classification_reconcile_without_join_duplication():
    result = cash_queries.calculate_cash_overview(
        [
            row(1, income="1000.10"),
            row(
                2,
                expense="100.05",
                allocations=[
                    {"category": "工资", "amount": "60.02"},
                    {"category": "", "amount": "20.01"},
                ],
            ),
            row(3, expense="20.00", allocations=[{"category": "服务", "amount": "21.00"}]),
            row(4, expense="30.00", allocations=[{"category": "服务", "amount": "NaN"}]),
            row(5, income="2.00", payer=""),
            row(6, income="600.00", is_opening=True),
            row(7),
        ]
    )
    assert (result["income"], result["expense"], result["net"], result["count"]) == (
        "1002.10",
        "150.05",
        "852.05",
        5,
    )
    amounts = {item["category"]: item["amount"] for item in result["composition"]}
    assert amounts == {
        "工资": "60.02",
        "其他已关联": "20.01",
        "未关联支出": "20.02",
        "关联待核对": "50.00",
    }
    assert sum(Decimal(item) for item in amounts.values()) == Decimal(result["expense"])
    assert result["payers"] == [
        {"payer": "甲", "label": "甲", "amount": "1000.10"},
        {"payer": "", "label": "未填写付款人", "amount": "2.00"},
    ]
    assert result["trend"] == [
        {"period": "2026-10-02", "income": "1002.10", "expense": "150.05", "net": "852.05"}
    ]
    assert {item["reason"] for item in result["exclusions"]} == {"opening", "zero"}


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"business_date": "2026-02-30", "income": "3.00"}, "invalid_date"),
        ({"income": "NaN"}, "invalid_amount"),
        ({"income": "Infinity"}, "invalid_amount"),
        ({"income": "x"}, "invalid_amount"),
        ({"expense": "-1.00"}, "negative_amount"),
        ({"income": "1.00", "expense": "1.00"}, "both_directions"),
    ],
)
def test_bad_source_rows_do_not_erase_valid_cash(changes, reason):
    result = cash_queries.calculate_cash_overview([row(1, income="2.01"), row(2, **changes)])
    assert result["income"] == "2.01"
    assert result["exclusions"] == [{"id": 2, "reason": reason}]


def test_month_and_payer_filters_do_not_use_created_date():
    result = cash_queries.calculate_cash_overview(
        [
            row(1, income="1.00", business_date="2026-09-30"),
            row(2, income="2.00", business_date="2026-10-01"),
            row(3, expense="0.10", business_date="2026-10-31"),
            row(4, income="8.00", business_date="2026-10-03", payer="乙"),
        ],
        date_from="2026-10-01",
        date_to="2026-10-31",
        payer="甲",
        grain="month",
    )
    assert result["trend"] == [
        {"period": "2026-10", "income": "2.00", "expense": "0.10", "net": "1.90"}
    ]


def test_net_and_category_drilldowns_keep_original_records_and_selected_amount():
    facts = [
        row(1, income="100.00"),
        row(
            2,
            expense="80.00",
            allocations=[
                {"category": "工资", "amount": "30.00"},
                {"category": "服务", "amount": "20.00"},
            ],
        ),
    ]
    assert [item["id"] for item in cash_queries.cash_drilldown(facts, direction="net")] == [1, 2]
    assert [item["id"] for item in cash_queries.cash_drilldown(facts, direction="income")] == [1]
    detail = cash_queries.cash_drilldown(facts, category="工资")
    assert len(detail) == 1
    assert detail[0]["expense"] == "80.00"
    assert detail[0]["selected_category_amount"] == "30.00"


def test_empty_source_has_explicit_unverified_coverage():
    result = cash_queries.calculate_cash_overview([])
    assert result["count"] == 0
    assert result["coverage"] == "no_records"
    assert "不自动导入" in result["source_note"]
