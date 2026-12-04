import pytest

from modules.integration.feishu.approval_field_mapping import (
    DISPLAY_MAPPINGS,
    MAPPINGS,
    default_display_mappings,
)
from modules.integration.feishu.attendance_forms import (
    LEAVE_CODE,
    OVERTIME_CODE,
    attendance_codes,
    form_spec_for,
    read_form_detail,
)
from modules.integration.feishu.event_verifier import approval_observation_codes
from modules.integration.management.commands.configure_hr_test_approvals import (
    _build_override_entry,
)
from modules.integration.use_cases.personal_information import current_mapping


def test_empty_overrides_preserve_production_mappings(settings):
    settings.FEISHU_HR_APPROVAL_OVERRIDES = {}
    expected = default_display_mappings()["RESIGNATION"].approval_code
    assert MAPPINGS["RESIGNATION"].approval_code == expected
    assert attendance_codes() == (LEAVE_CODE, OVERTIME_CODE)
    assert form_spec_for(LEAVE_CODE) is not None
    assert form_spec_for(OVERTIME_CODE) is not None


def test_overrides_propagate_across_mappings_attendance_and_observation(settings):
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "cli_hr_test"
    settings.FEISHU_HR_APP_SECRET = "secret_hr_test"
    settings.FEISHU_HR_APPROVAL_OVERRIDES = {
        "PROBATION_CONVERSION": {
            "approval_code": "61DD67FE-08BC-4463-9DEC-ED31DE31E94B",
            "fields": {"applicant": "widget_test_applicant"},
        },
        "PERSONAL_INFO_CHANGE": {
            "approval_code": "EE0DE87F-3617-4961-8776-19F35299C55A",
        },
        "LEAVE": {
            "approval_code": "690C9E2E-FE66-4A43-B555-6DE2A8033BEA",
        },
        "OVERTIME": {
            "approval_code": "C8D2D492-38B6-4A35-BE68-AAF92D64057B",
        },
    }

    probation = MAPPINGS["PROBATION_CONVERSION"]
    assert probation.approval_code == "61DD67FE-08BC-4463-9DEC-ED31DE31E94B"
    assert probation.fields["applicant"] == "widget_test_applicant"
    assert probation.subject_widget_id == "widget_test_applicant"

    assert current_mapping().approval_code == "EE0DE87F-3617-4961-8776-19F35299C55A"
    assert attendance_codes() == (
        "690C9E2E-FE66-4A43-B555-6DE2A8033BEA",
        "C8D2D492-38B6-4A35-BE68-AAF92D64057B",
    )
    assert form_spec_for("690C9E2E-FE66-4A43-B555-6DE2A8033BEA") is not None
    assert form_spec_for("C8D2D492-38B6-4A35-BE68-AAF92D64057B") is not None

    detail = read_form_detail(
        "690C9E2E-FE66-4A43-B555-6DE2A8033BEA",
        [
            {
                "id": "widgetLeaveGroupV2",
                "type": "leaveGroupV2",
                "value": {
                    "name": "年假",
                    "start": "2026-12-03T09:00:00+08:00",
                    "end": "2026-12-03T18:00:00+08:00",
                    "interval": 1,
                    "unit": "DAY",
                    "reason": "测试请假",
                },
            }
        ],
    )
    assert detail is not None
    assert detail["leave_type"] == "年假"
    assert detail["duration"] == "1"

    observed = approval_observation_codes()
    assert "61DD67FE-08BC-4463-9DEC-ED31DE31E94B" in observed
    assert "690C9E2E-FE66-4A43-B555-6DE2A8033BEA" in observed
    assert "C8D2D492-38B6-4A35-BE68-AAF92D64057B" in observed


def test_duplicate_override_codes_raise_value_error(settings):
    settings.FEISHU_HR_APPROVAL_OVERRIDES = {
        "RESIGNATION": "DUPLICATE-TEST-CODE",
        "PROBATION_CONVERSION": "DUPLICATE-TEST-CODE",
    }
    with pytest.raises(ValueError, match="duplicate approval_code override"):
        _ = DISPLAY_MAPPINGS["RESIGNATION"]


def test_build_override_entry_remaps_regenerated_widget_ids():
    baseline = default_display_mappings()["RESIGNATION"]
    reason_id = baseline.fields["reason"]
    last_day_id = baseline.fields["last_workday"]
    handover_id = baseline.fields["handover_person"]
    prod_widgets = {
        reason_id: {"id": reason_id, "name": "离职原因", "type": "textarea"},
        last_day_id: {"id": last_day_id, "name": "最后工作日", "type": "date"},
        handover_id: {"id": handover_id, "name": "交接人", "type": "contact"},
    }
    test_widgets = {
        reason_id: {"id": reason_id, "name": "离职原因", "type": "textarea"},
        "widget_new_last_day": {"id": "widget_new_last_day", "name": "最后工作日", "type": "date"},
        handover_id: {"id": handover_id, "name": "交接人", "type": "contact"},
    }
    entry, remapped, missing = _build_override_entry(
        baseline, "D52537EA-AB2D-42DB-98FD-870459C43B2C", test_widgets, prod_widgets
    )
    assert entry == {
        "approval_code": "D52537EA-AB2D-42DB-98FD-870459C43B2C",
        "fields": {"last_workday": "widget_new_last_day"},
    }
    assert len(remapped) == 1
    assert missing == []


def test_build_override_entry_treats_attendance_group_widgets_as_present():
    overtime = default_display_mappings()["OVERTIME"]
    test_widgets = {
        "widgetWorkGroup": {"id": "widgetWorkGroup", "name": "加班", "type": "workGroup"}
    }
    entry, remapped, missing = _build_override_entry(
        overtime, "C8D2D492-38B6-4A35-BE68-AAF92D64057B", test_widgets
    )
    assert entry == {"approval_code": "C8D2D492-38B6-4A35-BE68-AAF92D64057B"}
    assert remapped == []
    assert missing == []


def test_business_trip_group_extraction_supports_test_template():
    from modules.integration.feishu.hr_approval_forms import extract_hr_display_form

    mapping = default_display_mappings()["BUSINESS_TRIP"]
    extracted = extract_hr_display_form(
        mapping,
        [
            {
                "id": "widgetTripGroup",
                "type": "tripGroup",
                "value": {
                    "reason": "客户现场拜访",
                    "schedule": [
                        {
                            "trip_start_time": "2026-12-04 09:00:00",
                            "trip_end_time": "2026-12-05 18:00:00",
                            "departure": "重庆",
                            "destination": "成都",
                        }
                    ],
                    "interval": 2,
                },
            }
        ],
    )
    assert extracted == {
        "reason": "客户现场拜访",
        "start_at": "2026-12-04T09:00:00",
        "end_at": "2026-12-05T18:00:00",
        "duration": "2",
        "duration_unit": "DAY",
        "departure": "重庆",
        "destination": "成都",
    }


def test_resignation_display_form_extracts_reason():
    from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS
    from modules.integration.feishu.hr_approval_forms import extract_hr_display_form

    mapping = DISPLAY_MAPPINGS["RESIGNATION"]
    extracted = extract_hr_display_form(
        mapping,
        [
            {
                "id": mapping.fields["last_workday"],
                "type": "date",
                "value": "2026-12-10T00:00:00+08:00",
            },
            {"id": mapping.fields["reason"], "type": "textarea", "value": "个人职业发展"},
        ],
    )
    assert extracted == {"last_workday": "2026-12-10T00:00:00+08:00", "reason": "个人职业发展"}
