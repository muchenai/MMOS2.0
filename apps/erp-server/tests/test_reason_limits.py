"""Reason input contracts accept the boundary and reject longer submissions."""

import pytest
from pydantic import ValidationError

from modules.annotation.acceptance_schemas import (
    AcceptanceEventOut,
    AcceptanceReview,
    AcceptanceTaxCorrection,
    AcceptanceZeroComplete,
)
from modules.annotation.delivery_schemas import DeliveryAction
from modules.annotation.quotation_amendment_schemas import (
    QuotationAdjustmentResolve,
    QuotationAmendmentPreviewInput,
    QuotationAmendmentReview,
    QuotationAmendmentWithdraw,
)
from modules.annotation.quotation_schemas import QuotationReview
from modules.annotation.schemas import (
    ApplicationReview,
    ApplicationWithdraw,
    TrialResultInput,
    TrialRetrospectiveComplete,
)
from modules.annotation.settlement_schemas import SettlementReverse


@pytest.mark.parametrize("length", [1000, 1001])
@pytest.mark.parametrize(
    "schema, payload, field",
    [
        (ApplicationWithdraw, {"version": 1}, "reason"),
        (ApplicationReview, {"version": 1, "decision": "RETURN"}, "reason"),
        (QuotationReview, {"version": 1, "decision": "RETURN"}, "reason"),
        (AcceptanceReview, {"version": 1, "approve": False}, "reason"),
        (
            AcceptanceTaxCorrection,
            {"version": 1, "tax_basis": "EXCLUSIVE", "idempotency_key": "tax-reason"},
            "reason",
        ),
        (AcceptanceZeroComplete, {}, "reason"),
        (DeliveryAction, {"version": 1, "action": "PAUSE"}, "reason"),
        (
            QuotationAmendmentPreviewInput,
            {"version": 1, "pricing_method": "计件", "unit_price": "1"},
            "reason",
        ),
        (QuotationAmendmentReview, {"version": 1, "decision": "RETURN"}, "reason"),
        (QuotationAmendmentWithdraw, {"version": 1}, "reason"),
        (
            QuotationAdjustmentResolve,
            {
                "version": 1,
                "method": "REFUND",
                "amount": "1",
                "evidence_url": "https://example.com/proof",
                "reference": "REF-1",
                "idempotency_key": "reason-boundary",
            },
            "reason",
        ),
        (SettlementReverse, {"version": 1, "evidence_url": "https://example.com/proof"}, "reason"),
        (
            TrialResultInput,
            {"version": 1, "result": "FAILURE", "retrospective_content": "复盘"},
            "failure_reason",
        ),
        (
            TrialRetrospectiveComplete,
            {"version": 1, "retrospective_content": "复盘"},
            "failure_reason",
        ),
    ],
)
def test_reason_boundary(schema, payload, field, length):
    data = {**payload, field: "因" * length}
    if length == 1001:
        with pytest.raises(ValidationError) as error:
            schema.model_validate(data)
        assert any(
            item["loc"] == (field,) and item["type"] == "string_too_long"
            for item in error.value.errors()
        )
    else:
        assert getattr(schema.model_validate(data), field) == data[field]


def test_long_historical_reason_remains_readable():
    row = AcceptanceEventOut(
        id=1,
        action="RETURN",
        reason="旧" * 2000,
        before={},
        after={},
        recorded_by_id=1,
        recorded_at="2026-10-20T10:00:00+08:00",
    )
    assert len(row.reason) == 2000
