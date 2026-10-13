import pytest

from modules.integration.feishu.approval_field_mapping import get_approval_mapping


@pytest.mark.parametrize(
    ("approval_type", "field"),
    [
        ("PROBATION_CONVERSION", "conversion_date"),
        ("POSITION_TRANSFER", "applicant"),
        ("POSITION_TRANSFER", "department"),
        ("POSITION_TRANSFER", "position"),
        ("POSITION_TRANSFER", "effective_date"),
        ("RESIGNATION", "last_workday"),
    ],
)
def test_approval_mapping_contains_required_field(approval_type, field):
    mapping = get_approval_mapping(approval_type)
    assert mapping.fields[field]
    assert mapping.approval_code
