"""Explicit reviewed mappings normalize facts; they never imply cash or approval authority."""

import json
from decimal import Decimal
from unittest.mock import patch

import pytest

from modules.integration.dto.finance_approval_source import (
    FinanceApprovalSource,
    FinanceApprovalSourceError,
)
from modules.integration.use_cases.finance_approval_source import (
    normalize_finance_approval_source,
    read_finance_approval_snapshot,
)


def mapping():
    return {
        "approval_code": "definition-finance",
        "amount_widget_id": "money",
        "constant_currency": "CNY",
        "reason_widget_id": "reason",
        "attachment_widget_ids": ["files"],
    }


def source(*, amount="12.30", status="APPROVED", reverted=False, currency="CNY", controls=None):
    rows = (
        controls
        if controls is not None
        else [
            {"id": "money", "type": "amount", "value": amount, "currency": currency},
            {"id": "reason", "type": "textarea", "value": "项目编号 P-100 的费用"},
            {"id": "files", "type": "attachmentV2", "value": ["FILE_01"]},
        ]
    )
    return FinanceApprovalSource(
        app_id="cli_finance",
        approval_type="EXPENSE_CLAIM",
        approval_code="definition-finance",
        instance_code="instance-finance",
        status=status,
        reverted=reverted,
        form_json=json.dumps(rows),
        serial_number="202610280001",
    )


def test_confirmed_mapping_preserves_real_amount_and_traceable_references():
    result = normalize_finance_approval_source(source(), mapping())
    assert result["approved_amount"] == Decimal("12.30")
    assert result["conclusion"] == "APPROVED" and result["currency"] == "CNY"
    assert result["project_code"] == "" and result["project_name"] == ""
    assert result["application"]["reason"] == "项目编号 P-100 的费用"
    assert result["attachments"][0]["source_reference"] == "FILE_01"
    assert result["attachments"][0]["status"] == "UNAVAILABLE"
    assert result["attachments"][0]["reason"]
    assert "paid_amount" not in result and "invoice_confirmed" not in result


@pytest.mark.parametrize(
    "value", [None, "", True, "-1", "NaN", "Infinity", "1.001", "10000000000000000"]
)
def test_missing_or_invalid_source_amount_never_becomes_zero(value):
    with pytest.raises(FinanceApprovalSourceError):
        normalize_finance_approval_source(source(amount=value), mapping())


def test_actual_zero_and_exact_trailing_zeros_are_valid():
    assert normalize_finance_approval_source(source(amount="0.0000"), mapping())[
        "approved_amount"
    ] == Decimal("0.00")


@pytest.mark.parametrize("status", ["PENDING", "REJECTED", "CANCELED", "DELETED"])
def test_nonapproved_source_preserves_requested_amount_without_claiming_approved_amount(status):
    result = normalize_finance_approval_source(source(status=status), mapping())
    assert result["approved_amount"] is None
    assert result["application"]["requested_amount"] == "12.30"
    assert result["conclusion"] == status


def test_reverted_approval_does_not_remain_effectively_approved():
    result = normalize_finance_approval_source(source(reverted=True), mapping())
    assert result["conclusion"] == "REVERTED" and result["approved_amount"] is None
    assert result["application"]["source_status"] == "APPROVED"


def test_foreign_currency_is_not_relabelled_as_cny():
    with pytest.raises(FinanceApprovalSourceError, match="finance_approval_currency_unconfirmed"):
        normalize_finance_approval_source(source(currency="USD"), mapping())


def test_mapping_for_another_template_is_rejected():
    with pytest.raises(FinanceApprovalSourceError):
        normalize_finance_approval_source(
            source(), {**mapping(), "approval_code": "another-definition"}
        )


def test_signed_attachment_url_is_not_exposed_to_the_ui():
    rows = [
        {"id": "money", "type": "amount", "value": "12.30", "currency": "CNY"},
        {"id": "reason", "type": "textarea", "value": "事由"},
        {
            "id": "files",
            "type": "attachmentV2",
            "value": ["https://example.com/file?access_token=secret"],
        },
    ]
    with pytest.raises(FinanceApprovalSourceError) as error:
        normalize_finance_approval_source(source(controls=rows), mapping())
    assert "access_token" not in str(error.value)


def test_unknown_mapping_fails_before_network_read(settings):
    settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS = {}
    with (
        patch(
            "modules.integration.use_cases.finance_approval_source.read_finance_approval_source"
        ) as client,
        pytest.raises(FinanceApprovalSourceError, match="finance_approval_fields_unconfirmed"),
    ):
        read_finance_approval_snapshot(
            approval_type="PROJECT_PAYMENT", instance_code="instance-new"
        )
    client.assert_not_called()


def test_read_uses_explicit_mapping_and_template_whitelist(settings):
    settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS = {"EXPENSE_CLAIM": "definition-finance"}
    settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS = {"EXPENSE_CLAIM": mapping()}
    with patch(
        "modules.integration.use_cases.finance_approval_source.read_finance_approval_source",
        return_value=source(),
    ) as client:
        result = read_finance_approval_snapshot(
            approval_type="EXPENSE_CLAIM", instance_code="instance-finance"
        )
    assert result["approved_amount"] == Decimal("12.30")
    assert client.call_args.kwargs["definitions"] == settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS


def test_nested_attachment_url_cannot_hide_inside_detail_rows():
    rows = [
        {"id": "money", "type": "amount", "value": "12.30", "currency": "CNY"},
        {"id": "reason", "type": "textarea", "value": "事由"},
        {
            "id": "details",
            "type": "fieldList",
            "value": [
                [
                    {
                        "id": "nested",
                        "type": "attachmentV2",
                        "value": ["https://example.com/file?access_token=secret"],
                    }
                ]
            ],
        },
    ]
    with pytest.raises(FinanceApprovalSourceError, match="finance_approval_attachment_unconfirmed"):
        normalize_finance_approval_source(
            source(controls=rows), {**mapping(), "attachment_widget_ids": []}
        )


def test_unmapped_actual_attachment_field_keeps_its_reference():
    rows = [
        {"id": "money", "type": "amount", "value": "12.30", "currency": "CNY"},
        {"id": "reason", "type": "textarea", "value": "事由"},
        {"id": "extra-files", "type": "attachmentV2", "value": ["FILE_EXTRA"]},
    ]
    result = normalize_finance_approval_source(
        source(controls=rows), {**mapping(), "attachment_widget_ids": []}
    )
    assert result["attachments"][0]["source_reference"] == "FILE_EXTRA"


def test_missing_required_attachment_field_fails_instead_of_clearing_previous_files():
    rows = [
        {"id": "money", "type": "amount", "value": "12.30", "currency": "CNY"},
        {"id": "reason", "type": "textarea", "value": "事由"},
    ]
    with pytest.raises(FinanceApprovalSourceError):
        normalize_finance_approval_source(source(controls=rows), mapping())


def test_explicitly_empty_attachment_field_is_distinct_from_a_missing_field():
    rows = [
        {"id": "money", "type": "amount", "value": "12.30", "currency": "CNY"},
        {"id": "reason", "type": "textarea", "value": "事由"},
        {"id": "files", "type": "attachmentV2", "value": []},
    ]
    assert normalize_finance_approval_source(source(controls=rows), mapping())["attachments"] == []


def test_source_label_object_cannot_reach_a_react_text_label():
    original = source()
    rows = json.loads(original.form_json)
    rows[0]["name"] = {"zh-CN": "金额"}
    with pytest.raises(FinanceApprovalSourceError):
        normalize_finance_approval_source(source(controls=rows), mapping())


def test_nested_attachment_requires_a_real_source_field_id():
    rows = json.loads(source().form_json)
    rows.append(
        {
            "id": "details",
            "type": "fieldList",
            "value": [[{"id": None, "type": "attachmentV2", "value": ["FILE_NESTED"]}]],
        }
    )
    with pytest.raises(FinanceApprovalSourceError):
        normalize_finance_approval_source(source(controls=rows), mapping())


def project_payment_source(rows=None):
    detail_rows = (
        rows
        if rows is not None
        else [
            [
                {"id": "project-name", "type": "input", "value": "甲项目"},
                {"id": "project-code", "type": "input", "value": "P-A"},
                {"id": "payment-reason", "type": "input", "value": "一期费用"},
                {"id": "line-amount", "type": "amount", "value": "80.10", "currency": "CNY"},
            ],
            [
                {"id": "project-name", "type": "input", "value": "乙项目"},
                {"id": "project-code", "type": "input", "value": "P-B"},
                {"id": "payment-reason", "type": "input", "value": "二期费用"},
                {"id": "line-amount", "type": "amount", "value": "20.20", "currency": "CNY"},
            ],
        ]
    )
    return FinanceApprovalSource(
        app_id="cli_finance",
        approval_type="PROJECT_PAYMENT",
        approval_code="definition-project-payment",
        instance_code="instance-project-payment",
        status="APPROVED",
        reverted=False,
        form_json=json.dumps(
            [
                {"id": "payment-date", "type": "date", "value": "2026-10-30"},
                {"id": "payment-details", "type": "fieldList", "value": detail_rows},
                {
                    "id": "files",
                    "type": "attachmentV2",
                    "value": ["SETTLEMENT_FILE", "ACCEPTANCE_FILE"],
                },
            ]
        ),
    )


def project_mapping():
    return {
        "approval_code": "definition-project-payment",
        "payment_date_widget_id": "payment-date",
        "payment_details_widget_id": "payment-details",
        "detail_fields": {
            "project_name": "project-name",
            "project_code": "project-code",
            "reason": "payment-reason",
            "amount": "line-amount",
        },
        "constant_currency": "CNY",
        "attachment_widget_ids": ["files"],
    }


def test_project_payment_keeps_each_project_and_sums_only_its_actual_lines():
    result = normalize_finance_approval_source(project_payment_source(), project_mapping())
    assert result["approved_amount"] == Decimal("100.30")
    assert result["application"]["payment_date"] == "2026-10-30"
    assert [row["amount"] for row in result["application"]["payment_details"]] == ["80.10", "20.20"]
    assert [row["project_code"] for row in result["application"]["payment_details"]] == [
        "P-A",
        "P-B",
    ]
    assert result["project_code"] == "" and result["project_name"] == ""
    assert len(result["attachments"]) == 2
    assert "paid_amount" not in result and "payment_status" not in result


@pytest.mark.parametrize("value", ["-1", "1.001"])
def test_project_payment_invalid_detail_fails_as_a_whole(value):
    rows = [
        [
            {"id": "project-name", "type": "input", "value": "甲"},
            {"id": "project-code", "type": "input", "value": "P-A"},
            {"id": "payment-reason", "type": "input", "value": "费用"},
            {"id": "line-amount", "type": "amount", "value": value, "currency": "CNY"},
        ]
    ]
    with pytest.raises(FinanceApprovalSourceError):
        normalize_finance_approval_source(project_payment_source(rows), project_mapping())


def test_project_payment_empty_details_are_not_a_zero_amount_approval():
    with pytest.raises(FinanceApprovalSourceError):
        normalize_finance_approval_source(project_payment_source([]), project_mapping())


@pytest.mark.parametrize("key", ["payment_date_widget_id", "payment_details_widget_id"])
def test_project_payment_non_scalar_widget_config_is_a_controlled_failure(key):
    with pytest.raises(FinanceApprovalSourceError, match="finance_approval_fields_unconfirmed"):
        normalize_finance_approval_source(
            project_payment_source(), {**project_mapping(), key: {"invalid": "widget"}}
        )


def test_multi_project_payment_stays_unmatched_without_discarding_its_lines():
    from types import SimpleNamespace

    from modules.integration.use_cases.finance_approval_reads import _match_project

    values = normalize_finance_approval_source(project_payment_source(), project_mapping())
    project, status, reason = _match_project(
        SimpleNamespace(approval_type="PROJECT_PAYMENT"), values
    )
    assert project is None and status == "UNMATCHED"
    # Shown to finance as 匹配说明: it names the Feishu form rather than an internal 来源.
    assert reason == "飞书审批单包含多个项目的付款明细，各行保留待核对，不自动归集成本"
    assert len(values["application"]["payment_details"]) == 2


def test_unmatched_project_code_explains_the_kept_feishu_form():
    from types import SimpleNamespace

    from modules.integration.use_cases.finance_approval_reads import _match_project

    values = {"project_code": "", "project_name": "未知项目", "application": {}}
    project, status, reason = _match_project(
        SimpleNamespace(approval_type="PROJECT_PAYMENT"), values
    )
    assert project is None and status == "UNMATCHED"
    assert reason == "项目编号缺失或与项目名称不对应，保留飞书审批单内容等待核对"


def test_stored_read_failure_reasons_name_the_feishu_approval():
    from modules.integration.use_cases.finance_approval_reads import _reason

    codes = [
        "part_time_source_discrepancy",
        "finance_approval_amount_missing",
        "finance_approval_fields_unconfirmed",
        "finance_approval_source_changed",
        "unknown_code",
    ]
    for code in codes:
        assert "来源" not in _reason(code), code
    assert _reason("unknown_code") == "飞书审批读取未完成，保留此前成功读取的内容及失败原因"


def test_actual_feishu_ext_foreign_currency_cannot_fall_back_to_cny():
    rows = [
        {"id": "money", "type": "amount", "value": "12.30", "ext": {"currency": "USD"}},
        {"id": "reason", "type": "textarea", "value": "演示"},
        {"id": "files", "type": "attachmentV2", "value": []},
    ]
    with pytest.raises(FinanceApprovalSourceError, match="finance_approval_currency_unconfirmed"):
        normalize_finance_approval_source(source(controls=rows), mapping())


def test_conflicting_top_level_and_ext_currency_is_rejected():
    rows = [
        {
            "id": "money",
            "type": "amount",
            "value": "12.30",
            "currency": "CNY",
            "ext": {"currency": "USD"},
        },
        {"id": "reason", "type": "textarea", "value": "演示"},
        {"id": "files", "type": "attachmentV2", "value": []},
    ]
    with pytest.raises(FinanceApprovalSourceError, match="finance_approval_currency_unconfirmed"):
        normalize_finance_approval_source(source(controls=rows), mapping())


@pytest.mark.parametrize("currency", ["CNY", "USD", "SGD", "HKD", "MYR"])
def test_corporate_payment_retains_source_currency_without_conversion(currency):
    original = source(currency=currency)
    from dataclasses import replace

    result = normalize_finance_approval_source(
        replace(original, approval_type="CORPORATE_PAYMENT"), mapping()
    )
    assert result["currency"] == currency
    assert result["approved_amount"] == Decimal("12.30")


def test_corporate_ext_currency_is_not_overridden_by_default():
    from dataclasses import replace

    rows = [
        {"id": "money", "type": "amount", "value": "12.30", "ext": {"currency": "USD"}},
        {"id": "reason", "type": "textarea", "value": "演示"},
        {"id": "files", "type": "attachmentV2", "value": []},
    ]
    result = normalize_finance_approval_source(
        replace(source(controls=rows), approval_type="CORPORATE_PAYMENT"), mapping()
    )
    assert result["currency"] == "USD" and result["approved_amount"] == Decimal("12.30")


def test_worker_preserves_foreign_currency_and_rejects_unknown_currency():
    from modules.integration.use_cases.finance_approval_reads import _validated_snapshot

    snapshot = {
        "conclusion": "APPROVED",
        "approved_amount": "12.30",
        "currency": "USD",
        "application": {},
        "attachments": [],
        "project_code": "",
        "project_name": "",
    }
    values, _ = _validated_snapshot(snapshot)
    assert values["currency"] == "USD" and values["approved_amount"] == Decimal("12.30")
    with pytest.raises(FinanceApprovalSourceError):
        _validated_snapshot({**snapshot, "currency": "BAD"})


def test_signed_attachment_urls_never_enter_application_or_attachment_facts():
    rows = json.loads(source().form_json)
    rows[2]["value"] = ["https://files.feishu.cn/a.pdf?signature=private-secret"]
    rows.append(
        {
            "id": "details",
            "type": "fieldList",
            "value": [
                [
                    {
                        "id": "nested",
                        "type": "attachmentV2",
                        "value": ["https://files.feishu.cn/b.pdf?signature=private-secret"],
                    }
                ]
            ],
        }
    )
    facts = normalize_finance_approval_source(source(controls=rows), mapping())
    assert len(facts["attachments"]) == 2
    assert all(item["status"] == "CONTROLLED" for item in facts["attachments"])
    serialized = json.dumps(facts, default=str)
    assert "private-secret" not in serialized and "https://" not in serialized


def test_project_payment_unknown_status_is_explicitly_ineligible():
    from dataclasses import replace

    row = replace(source(status="NEW_STATE"), approval_type="PROJECT_PAYMENT")
    result = normalize_finance_approval_source(row, mapping())
    assert result["conclusion"] == "UNKNOWN"
    assert result["application"]["source_status"] == "NEW_STATE"
    assert result["approved_amount"] is None


def test_project_payment_attachment_error_keeps_amount():
    from dataclasses import replace

    row = replace(
        source(
            controls=[
                {"id": "money", "type": "amount", "value": "12.30", "currency": "CNY"},
                {"id": "reason", "type": "textarea", "value": "business"},
                {"id": "files", "type": "attachmentV2", "value": 123},
            ]
        ),
        approval_type="PROJECT_PAYMENT",
    )
    result = normalize_finance_approval_source(row, mapping())
    assert result["approved_amount"] == Decimal("12.30")
    assert result["source_completeness"]["attachments"] is False
    assert result["attachments"] == []


def test_configured_explicit_project_total_precedes_form_detail_sum():
    from dataclasses import replace

    original = project_payment_source()
    controls = json.loads(original.form_json)
    controls.append(
        {"id": "explicit-total", "type": "amount", "value": "999.00", "currency": "CNY"}
    )
    result = normalize_finance_approval_source(
        replace(original, form_json=json.dumps(controls)),
        {**project_mapping(), "amount_widget_id": "explicit-total"},
    )
    assert result["approved_amount"] == Decimal("999.00")


def test_unknown_project_status_does_not_require_approved_amount():
    from dataclasses import replace

    result = normalize_finance_approval_source(
        replace(source(status="NEW_STATE", amount=None), approval_type="PROJECT_PAYMENT"), mapping()
    )
    assert result["conclusion"] == "UNKNOWN" and result["approved_amount"] is None


def test_missing_project_approved_amount_preserves_source_status_and_metadata():
    from dataclasses import replace

    result = normalize_finance_approval_source(
        replace(source(amount=None), approval_type="PROJECT_PAYMENT"), mapping()
    )
    assert result["conclusion"] == "APPROVED" and result["approved_amount"] is None
    assert result["source_completeness"]["amount"] is False
    assert result["application"]["serial_number"] == "202610280001"


def test_missing_form_detail_amount_is_explicitly_incomplete():
    from dataclasses import replace

    src = project_payment_source()
    controls = json.loads(src.form_json)
    for row in controls:
        if row["type"] == "fieldList":
            row["value"][0][-1]["value"] = None
    result = normalize_finance_approval_source(
        replace(src, form_json=json.dumps(controls)), project_mapping()
    )
    assert result["conclusion"] == "APPROVED" and result["approved_amount"] is None
    assert result["application"]["payment_details"][0]["amount"] is None
    assert result["source_completeness"]["amount"] is False
