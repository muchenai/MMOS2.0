import pytest

from modules.integration.feishu.approval_detail_parser import parse_approval_instance


def test_parse_resignation_form():
    result = parse_approval_instance(
        {
            "instance_code": "i-1",
            "approval_code": "852C591F-D3AB-44A3-B5ED-411136B5E9C7",
            "user_id": "ou-user",
            "form": '[{"id":"widget16510500562920001","value":"2026-09-30"}]',
            "status": "APPROVED",
        }
    )
    assert result["employee_identity"] == "ou-user"
    assert result["effective_date"] == "2026-09-30"


def test_parse_transfer_compound_control():
    with pytest.raises(ValueError, match="unsupported approval code"):
        parse_approval_instance(
            {
                "instance_code": "i-2",
                "approval_code": "2CBDD706-C468-40E2-AC88-EB96C08F7DAF",
                "user_id": "ou-user",
                "form": (
                    '[{"id":"widget17157433620","value":{"new_department_id":"d-2",'
                    '"new_position_id":"p-2","effective_date":"2026-10-01"}}]'
                ),
                "status": "APPROVED",
            }
        )
