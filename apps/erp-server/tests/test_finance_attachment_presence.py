import json

import pytest

from modules.integration.dto.finance_approval_source import (
    FinanceApprovalSource,
    FinanceApprovalSourceError,
)
from modules.integration.use_cases.finance_approval_source import normalize_finance_approval_source


def normalize(choice="无发票付款", extra=(), rules=True):
    rows = [
        {"id": "money", "type": "amount", "value": "12.30"},
        {"id": "choice", "type": "radioV2", "value": choice},
        *extra,
    ]
    source = FinanceApprovalSource(
        "app", "CORPORATE_PAYMENT", "definition", "instance", "PENDING", False, json.dumps(rows)
    )
    mapping = {
        "approval_code": "definition",
        "amount_widget_id": "money",
        "constant_currency": "CNY",
        "attachment_widget_ids": ["optional", "invoice"],
    }
    if rules:
        mapping["attachment_presence_rules"] = {
            "optional": {"required": False},
            "invoice": {
                "selector_widget_id": "choice",
                "required_values": ["已有发票付款"],
                "allowed_values": ["已有发票付款", "无发票付款", "验证费/退费（无需发票）"],
            },
        }
    return normalize_finance_approval_source(source, mapping)


def test_explicit_optional_and_hidden_invoice_can_be_omitted():
    result = normalize()
    assert result["attachments"] == []
    assert result["conclusion"] == "PENDING"
    assert result["approved_amount"] is None
    assert result["application"]["requested_amount"] == "12.30"


@pytest.mark.parametrize("choice", ["已有发票付款", "unknown", None])
def test_missing_required_invoice_or_unknown_condition_is_rejected(choice):
    with pytest.raises(FinanceApprovalSourceError):
        normalize(choice)


def test_old_mapping_stays_strict():
    with pytest.raises(FinanceApprovalSourceError):
        normalize(rules=False)


@pytest.mark.parametrize(
    "control",
    [
        {"id": "optional", "type": "textarea", "value": "unsafe"},
        {"id": "optional", "type": "attachmentV2", "value": "not-list"},
        {"id": "optional", "type": "attachmentV2", "value": ["http://127.0.0.1/private"]},
    ],
)
def test_optional_present_attachment_still_validated(control):
    with pytest.raises(FinanceApprovalSourceError):
        normalize(extra=[control])


def test_visible_required_invoice_cannot_be_empty():
    with pytest.raises(FinanceApprovalSourceError):
        normalize("已有发票付款", [{"id": "invoice", "type": "attachmentV2", "value": []}])


def test_visible_required_invoice_retains_controlled_reference():
    result = normalize(
        "已有发票付款", [{"id": "invoice", "type": "attachmentV2", "value": ["FILE_01"]}]
    )
    assert result["attachments"][0]["source_reference"] == "FILE_01"
    assert result["attachments"][0]["source_field_id"] == "invoice"


@pytest.mark.parametrize(
    "rules",
    [
        None,
        [],
        {"other": {"required": False}},
        {"optional": {"required": 0}},
        {
            "invoice": {
                "selector_widget_id": "choice",
                "required_values": ["yes"],
                "allowed_values": ["no"],
            }
        },
    ],
)
def test_configuration_rejects_unreviewed_or_invalid_presence_policy(rules):
    from modules.integration.use_cases.finance_approval_configuration import _fields_valid

    mapping = {
        "approval_code": "definition",
        "amount_widget_id": "money",
        "attachment_widget_ids": ["optional", "invoice"],
        "attachment_presence_rules": rules,
    }
    assert not _fields_valid("CORPORATE_PAYMENT", "definition", mapping)
