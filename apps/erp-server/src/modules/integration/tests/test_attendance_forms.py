"""请假/加班组控件明细的解析边界。"""

import json

import pytest

from modules.integration.feishu.attendance_forms import (
    LEAVE_CODE,
    OVERTIME_CODE,
    read_form_detail,
    read_leave_form,
    read_overtime_form,
)

LEAVE_COMPACT = [
    {
        "id": "widgetLeaveGroupV2",
        "type": "leaveGroupV2",
        "value": {
            "name": "事假",
            "start": "2026-11-20T10:00:00+08:00",
            "end": "2026-11-20T19:00:00+08:00",
            "interval": "8",
            "unit": "HOUR",
            "reason": "家中有事",
            "timezoneOffset": -480,
        },
    }
]

LEAVE_WIDGETS = [
    {
        "id": "widgetLeaveGroupV2",
        "type": "leaveGroupV2",
        "value": [
            {"id": "widgetLeaveGroupType", "type": "radioV2", "value": "年假"},
            {
                "id": "widgetLeaveGroupStartTime",
                "type": "date",
                "value": "2026-11-23T09:00:00+08:00",
            },
            {"id": "widgetLeaveGroupEndTime", "type": "date", "value": "2026-11-24T18:00:00+08:00"},
            {"id": "widgetLeaveGroupInterval", "type": "radioV2", "value": "2"},
            {"id": "widgetLeaveGroupUnit", "type": "radioV2", "value": "DAY"},
            {"id": "widgetLeaveGroupReason", "type": "textarea", "value": " 休假 "},
            # 法定情形分支只留在飞书侧。
            {"id": "widgetLeavePregnancyAge", "type": "radioV2", "value": "9"},
            {"id": "widgetLeaveInfantNum", "type": "radioV2", "value": "2"},
            {"id": "widgetLeaveCertification", "type": "image", "value": ["file-1", "file-2"]},
        ],
    }
]

OVERTIME_WIDGETS = [
    {
        "id": "widgetWorkGroup",
        "type": "workGroup",
        "value": [
            {"id": "widgetWorkGroupType", "type": "radioV2", "value": "工作日加班"},
            {
                "id": "widgetWorkGroupStartTime",
                "type": "date",
                "value": "2026-11-20T19:00:00+08:00",
            },
            {"id": "widgetWorkGroupEndTime", "type": "date", "value": "2026-11-20T21:00:00+08:00"},
            {"id": "widgetWorkGroupInterval", "type": "number", "value": 2},
            {"id": "widgetWorkGroupUnit", "type": "radioV2", "value": "HOUR"},
            {"id": "widgetWorkGroupReason", "type": "textarea", "value": "版本上线"},
            {
                "id": "widgetWorkGroupDetail",
                "type": "fieldList",
                "value": [{"widgetWorkGroupDetailType": "工作日加班"}, {"x": 1}],
            },
            {
                "id": "widgetWorkGroupOvertimeWorkers",
                "type": "contact",
                "value": ["张三"],
                "open_ids": ["ou_worker"],
            },
            {"id": "widgetWorkGroupRule", "type": "input", "value": "工作日加班规则"},
        ],
    }
]


def test_leave_compact_object_is_normalised_to_beijing_time():
    assert read_leave_form(LEAVE_COMPACT) == {
        "leave_type": "事假",
        "start_at": "2026-11-20T10:00:00+08:00",
        "end_at": "2026-11-20T19:00:00+08:00",
        "duration": "8",
        "duration_unit": "HOUR",
        "reason": "家中有事",
    }


def test_leave_widget_list_counts_attachments_and_drops_legal_branches():
    detail = read_leave_form(LEAVE_WIDGETS)
    assert detail == {
        "leave_type": "年假",
        "start_at": "2026-11-23T09:00:00+08:00",
        "end_at": "2026-11-24T18:00:00+08:00",
        "duration": "2",
        "duration_unit": "DAY",
        "reason": "休假",
        "attachment_count": "2",
    }
    assert "pregnancy" not in json.dumps(detail) and "infant" not in json.dumps(detail)


def test_overtime_keeps_duration_counts_and_never_the_rule_widget():
    assert read_overtime_form(OVERTIME_WIDGETS) == {
        "overtime_type": "工作日加班",
        "start_at": "2026-11-20T19:00:00+08:00",
        "end_at": "2026-11-20T21:00:00+08:00",
        "duration": "2",
        "duration_unit": "HOUR",
        "reason": "版本上线",
        "detail_count": "2",
        "worker_count": "1",
    }


def test_overtime_compact_object_still_yields_a_usable_timespan():
    controls = [
        {
            "id": "widgetWorkGroup",
            "type": "workGroup",
            "value": {
                "name": "休息日加班",
                "start": "2026-11-22T09:00:00+08:00",
                "end": "2026-11-22T12:30:00+08:00",
                "interval": 3.5,
                "unit": "HOUR",
            },
        }
    ]
    assert read_overtime_form(controls) == {
        "overtime_type": "休息日加班",
        "start_at": "2026-11-22T09:00:00+08:00",
        "end_at": "2026-11-22T12:30:00+08:00",
        "duration": "3.5",
        "duration_unit": "HOUR",
    }


@pytest.mark.parametrize(
    "controls",
    [
        [],
        None,
        "not-a-form",
        [{"id": "widgetLeaveGroupV2", "type": "workGroup", "value": {"name": "事假"}}],
        [{"id": "widgetLeaveGroupV2", "type": "leaveGroupV2", "value": {}}],
        [{"id": "widgetLeaveGroupV2", "type": "leaveGroupV2", "value": []}],
        # 只有一个类型、没有时段也没有时长，不足以展示。
        [{"id": "widgetLeaveGroupV2", "type": "leaveGroupV2", "value": {"name": "事假"}}],
        # 时段没有时区，无法确认是哪一天的班。
        [
            {
                "id": "widgetLeaveGroupV2",
                "type": "leaveGroupV2",
                "value": {
                    "name": "事假",
                    "start": "2026-11-20T10:00:00",
                    "end": "2026-11-20T19:00:00",
                },
            }
        ],
    ],
)
def test_unexpected_leave_shapes_degrade_to_no_detail(controls):
    assert read_leave_form(controls) is None


def test_unknown_definition_has_no_reader():
    assert read_form_detail("00000000-0000-0000-0000-000000000000", LEAVE_COMPACT) is None
    assert read_form_detail(LEAVE_CODE, LEAVE_COMPACT)["leave_type"] == "事假"
    assert read_form_detail(OVERTIME_CODE, OVERTIME_WIDGETS)["overtime_type"] == "工作日加班"
