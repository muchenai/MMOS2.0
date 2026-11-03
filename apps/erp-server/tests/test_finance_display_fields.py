from decimal import Decimal

from modules.integration.models import FinanceApprovalRecord
from modules.integration.use_cases.finance_approval_records import finance_record_out


def test_list_projects_confirmed_snapshot_fields_without_exposing_raw_form():
    record = FinanceApprovalRecord(
        approval_type="CORPORATE_PAYMENT",
        application={
            "serial_number": "202611030104",
            "reason": "公司采购",
            "requested_amount": "150.00",
            "fields": [{"value": "private-account"}],
        },
    )
    result = finance_record_out(record, paid=Decimal("0"))
    assert result["serial_number"] == "202611030104"
    assert result["reason"] == "公司采购"
    assert result["requested_amount"] == "150.00"
    assert "application" not in result


def test_missing_snapshot_fields_remain_unknown():
    result = finance_record_out(
        FinanceApprovalRecord(approval_type="LOAN_REQUEST", application={}), paid=Decimal("0")
    )
    assert result["serial_number"] is None
    assert result["requested_amount"] is None
    assert result["reason"] is None
