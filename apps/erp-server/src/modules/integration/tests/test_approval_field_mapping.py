from types import SimpleNamespace

import pytest

from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS, get_approval_mapping
from modules.integration.feishu.approval_subject import ApprovalSubjectError
from modules.integration.use_cases.approval_evidence import effective_time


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


@pytest.mark.parametrize(
    ("approval_type", "fields"),
    [
        ("BUSINESS_TRIP", ("reason", "date_interval", "destination_city")),
        ("SALARY_ADJUSTMENT", ("employee", "after_base", "effective_date")),
        ("REMOTE_WORK", ("outing_type", "start_at", "end_at", "reason")),
    ],
)
def test_read_only_display_mapping_contains_verified_fields(approval_type, fields):
    mapping = DISPLAY_MAPPINGS[approval_type]
    assert mapping.approval_code
    assert all(mapping.fields[field] for field in fields)


@pytest.mark.parametrize(
    "kind, target, date_field",
    [
        ("实习生工作地点变更", "线上", "effective_date"),
        ("更换职场地点", "渝-渝中挑花厂", "work_location_effective_date"),
        ("更换职场地点", "", "work_location_effective_date"),
    ],
)
def test_location_variant_uses_its_own_controls_without_applying_a_transfer(
    kind, target, date_field
):
    mapping = get_approval_mapping("POSITION_TRANSFER")
    detail = SimpleNamespace(
        approval_code=mapping.approval_code,
        controls=[
            {"id": mapping.fields["application_type"], "type": "radioV2", "value": kind},
            {"id": mapping.fields["work_location"], "type": "radioV2", "value": target},
            {
                "id": mapping.fields[date_field],
                "type": "date",
                "value": "2026-11-20T00:00:00+08:00",
            },
        ],
    )
    if not target:
        with pytest.raises(ApprovalSubjectError, match="approval_work_location_target_invalid"):
            effective_time(detail)
        return
    change_type, effective_at = effective_time(detail)
    assert change_type == "WORK_LOCATION_CHANGE"
    assert effective_at.isoformat() == "2026-11-20T00:00:00+08:00"
