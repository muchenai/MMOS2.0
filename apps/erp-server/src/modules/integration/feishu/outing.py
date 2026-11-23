"""Read and draft the verified outing definition without enabling HR execution."""

import re
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

# The current company template is the tenant-scoped definition. Keep the
# previously configured definition readable so historical records remain
# visible after new submissions move to the company template.
OUTING_CODE = "621A5787-C678-4F7C-8F1E-419AC0CA2C26"
LEGACY_OUTING_CODES = ("F6171FB8-444A-48F9-9064-691D17B25975",)
OUTING_CODES = (OUTING_CODE, *LEGACY_OUTING_CODES)
OUTING_TYPE = "mj104t6k-bowbzbxfzrs-0"
BEIJING = ZoneInfo("Asia/Shanghai")
WIDGETS = {
    "outing_type": ("Type", "radioV2"),
    "unit": ("Unit", "radioV2"),
    "start_at": ("StartTime", "date"),
    "end_at": ("EndTime", "date"),
    "duration_hours": ("Interval", "radioV2"),
    "reason": ("Reason", "textarea"),
    "image": ("Image", "image"),
}


def _form_values(controls):
    group = [item for item in controls if item.get("id") == "widgetOutGroup"]
    if group:
        if group[0].get("type") != "outGroup":
            raise ValueError("approval_display_invalid")
        controls = group[0].get("value")
        if isinstance(controls, dict):
            # The official template returns a compact object from the API,
            # while local/test submissions use the widget list shape.
            controls = [
                {"id": "widgetOutGroupType", "type": "radioV2", "value": controls.get("name")},
                {"id": "widgetOutGroupUnit", "type": "radioV2", "value": controls.get("unit")},
                {"id": "widgetOutGroupStartTime", "type": "date", "value": controls.get("start")},
                {"id": "widgetOutGroupEndTime", "type": "date", "value": controls.get("end")},
                {
                    "id": "widgetOutGroupInterval",
                    "type": "radioV2",
                    "value": controls.get("interval"),
                },
                {"id": "widgetOutGroupReason", "type": "textarea", "value": controls.get("reason")},
                {"id": "widgetOutGroupImage", "type": "image", "value": controls.get("image")},
            ]
        elif not isinstance(controls, list) or len(controls) > 32:
            raise ValueError("approval_display_invalid")
    fields = {}
    for control in controls:
        if not isinstance(control, dict):
            raise ValueError("approval_display_invalid")
        for key, (suffix, widget_type) in WIDGETS.items():
            if control.get("id") == "widgetOutGroup" + suffix:
                if key in fields or control.get("type") != widget_type:
                    raise ValueError("approval_display_invalid")
                fields[key] = control.get("value")
                break
    return fields


def read_outing_form(controls):
    values = _form_values(controls)
    try:
        start = datetime.fromisoformat(values["start_at"])
        end = datetime.fromisoformat(values["end_at"])
        duration = str(values["duration_hours"])
        if not re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,9})?", duration):
            raise ValueError
        hours = Decimal(duration)
        reason = values["reason"]
        images = values.get("image") or []
        if start.utcoffset() is None or end.utcoffset() is None:
            raise ValueError
        if (
            not isinstance(values["outing_type"], str)
            or not values["outing_type"].strip()
            or values["unit"] != "HOUR"
            or end <= start
            or not hours.is_finite()
            or not 0 < hours <= 8760
            or not isinstance(reason, str)
            or not reason.strip()
            or len(reason) > 4000
            or not isinstance(images, list)
            or len(images) > 100
        ):
            raise ValueError
    except (KeyError, TypeError, ValueError, InvalidOperation, OverflowError):
        raise ValueError("approval_display_invalid") from None
    return {
        "start_at": start.astimezone(BEIJING).isoformat(),
        "end_at": end.astimezone(BEIJING).isoformat(),
        "duration_hours": format(hours.normalize(), "f"),
        "reason": reason,
        "image_count": len(images),
    }


def draft_outing_form(data):
    start, end = (data[key].astimezone(BEIJING) for key in ("start_at", "end_at"))
    if end <= start or any(value.second or value.microsecond for value in (start, end)):
        raise ValueError("请填写有效的开始与结束时间，精确到分钟。")
    start_floor = start - timedelta(minutes=start.minute % 30)
    end_remainder = end.minute % 30
    end_ceil = end + timedelta(minutes=30 - end_remainder) if end_remainder else end
    hours = Decimal((end_ceil - start_floor) // timedelta(minutes=30)) / 2
    if hours > 8760:
        raise ValueError("外出时长超过校验上限。")
    values = dict(
        outing_type=OUTING_TYPE,
        start_at=start.isoformat(),
        end_at=end.isoformat(),
        reason=data["reason"].strip(),
    )
    form = (
        {
            "id": "widgetOutGroup",
            "type": "outGroup",
            "value": [
                {"id": "widgetOutGroup" + suffix, "type": widget_type, "value": values[key]}
                for key, (suffix, widget_type) in WIDGETS.items()
                if key in values
            ],
        },
    )
    return form, {**values, "duration_hours": format(hours, "f"), "image_count": 0}
