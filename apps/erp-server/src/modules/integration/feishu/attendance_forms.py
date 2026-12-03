"""只读解析请假与加班审批的表单明细。

请假（``leaveGroupV2``）与加班（``workGroup``）和外出单一样，在实例表单里是
一个「控件组」：组内字段不单独出现在顶层控件列表，实例接口返回的是紧凑对象
（也可能是控件列表，取决于返回形态），所以必须按组读取。

这里只保留 HR 复核真正会看的字段，输出键名固定如下（前端按同一套键渲染）：

- 请假：``leave_type`` ``start_at`` ``end_at`` ``duration`` ``duration_unit``
  ``reason`` ``attachment_count``
- 加班：``overtime_type`` ``start_at`` ``end_at`` ``duration`` ``duration_unit``
  ``reason`` ``detail_count`` ``worker_count``

请假单里的法定情形分支（孕前检查、胎儿数量、难产、怀孕月数、亲属类型）属于
敏感信息，只留在飞书侧，不进入 ERP 的只读投影。

解析失败一律返回 ``None``：记录退化为「谁、何时、什么状态」，不因为展示字段
解析不出来而让整条审批记录变成读取失败。
"""

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from .approval_field_mapping import DISPLAY_MAPPINGS

BEIJING = ZoneInfo("Asia/Shanghai")

LEAVE_CODE = "59E7C88A-6870-46BF-8878-2E69FAFFA051"
OVERTIME_CODE = "214C10E9-AB5F-468B-A051-380822E7B99D"

MAX_TEXT = 4000
MAX_WIDGETS = 64
MAX_NODES = 200


@dataclass(frozen=True)
class FormSpec:
    """一个考勤类审批的组控件与组内字段说明。"""

    approval_code: str
    group_id: str
    group_type: str
    prefix: str
    kind_key: str
    # 组内子控件后缀 -> (输出字段, 允许的控件类型)
    widgets: dict
    # 实例接口紧凑对象的键 -> 输出字段
    compact: dict
    # 需要统计附件数量（请假证明等）的控件 ID
    attachments: tuple = ()


LEAVE = FormSpec(
    approval_code=LEAVE_CODE,
    group_id="widgetLeaveGroupV2",
    group_type="leaveGroupV2",
    prefix="widgetLeaveGroup",
    kind_key="leave_type",
    widgets={
        "Type": ("leave_type", ("radioV2",)),
        "StartTime": ("start_at", ("date",)),
        "EndTime": ("end_at", ("date",)),
        "Interval": ("duration", ("radioV2", "number", "input")),
        "Unit": ("duration_unit", ("radioV2",)),
        "Reason": ("reason", ("textarea", "input")),
    },
    compact={
        "name": "leave_type",
        "start": "start_at",
        "end": "end_at",
        "interval": "duration",
        "unit": "duration_unit",
        "reason": "reason",
    },
    attachments=(
        "widgetLeaveCertification",
        "widget17896966887790001",
        "widget17935865974560001",
        "widget17935866106350001",
        "widget17889504692810001",
    ),
)

OVERTIME = FormSpec(
    approval_code=OVERTIME_CODE,
    group_id="widgetWorkGroup",
    group_type="workGroup",
    prefix="widgetWorkGroup",
    kind_key="overtime_type",
    widgets={
        "Type": ("overtime_type", ("radioV2",)),
        "StartTime": ("start_at", ("date",)),
        "EndTime": ("end_at", ("date",)),
        "Interval": ("duration", ("number", "radioV2", "input")),
        "Unit": ("duration_unit", ("radioV2",)),
        "Reason": ("reason", ("textarea", "input")),
        "Detail": ("detail", ("fieldList",)),
    },
    compact={
        "name": "overtime_type",
        "start": "start_at",
        "end": "end_at",
        "interval": "duration",
        "unit": "duration_unit",
        "reason": "reason",
        "detail": "detail",
    },
)

SPECS = {spec.approval_code: spec for spec in (LEAVE, OVERTIME)}

_LEAVE_ATTACHMENT_KEYS = (
    "certification",
    "paid_leave_order_screenshot",
    "death_certificate",
    "relationship_proof",
    "supporting_document",
)


def leave_code() -> str:
    return DISPLAY_MAPPINGS["LEAVE"].approval_code


def overtime_code() -> str:
    return DISPLAY_MAPPINGS["OVERTIME"].approval_code


def attendance_codes() -> tuple[str, str]:
    return (leave_code(), overtime_code())


def form_spec_for(approval_code: str) -> FormSpec | None:
    if approval_code == leave_code():
        leave_fields = DISPLAY_MAPPINGS["LEAVE"].fields
        attachments = tuple(
            leave_fields[key] for key in _LEAVE_ATTACHMENT_KEYS if leave_fields.get(key)
        )
        return replace(
            LEAVE,
            approval_code=approval_code,
            attachments=attachments or LEAVE.attachments,
        )
    if approval_code == overtime_code():
        return replace(OVERTIME, approval_code=approval_code)
    return SPECS.get(approval_code)


def _text(value, limit=MAX_TEXT):
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[:limit] if value else None


def _timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() is None:
            return None
        return parsed.astimezone(BEIJING).isoformat()
    except (ValueError, OverflowError):
        return None


def _duration(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite() or number < 0 or number > 100000:
        return None
    return format(number.normalize(), "f")


def _group(spec, controls):
    """返回组控件的原始 value；组缺失或类型不符时返回 None。"""
    if not isinstance(controls, (list, tuple)):
        return None
    groups = [c for c in controls if isinstance(c, dict) and c.get("id") == spec.group_id]
    if len(groups) != 1 or groups[0].get("type") != spec.group_type:
        return None
    value = groups[0].get("value")
    if isinstance(value, dict):
        return value or None
    if not isinstance(value, list) or not value or len(value) > MAX_WIDGETS:
        return None
    return value


def _values(spec, group):
    """把紧凑对象或控件列表归一成 {输出字段: 原始值}。"""
    if isinstance(group, dict):
        return {spec.compact[key]: group[key] for key in spec.compact if key in group}
    values = {}
    for widget in group:
        if not isinstance(widget, dict):
            continue
        widget_id = widget.get("id")
        if not isinstance(widget_id, str) or not widget_id.startswith(spec.prefix):
            continue
        field = spec.widgets.get(widget_id[len(spec.prefix) :])
        if field is None:
            continue
        name, types = field
        if name in values or widget.get("type") not in types:
            continue
        values[name] = widget.get("value")
    return values


def _common(spec, values):
    detail = {}
    kind = _text(values.get(spec.kind_key), 64)
    if kind:
        detail[spec.kind_key] = kind
    start, end = _timestamp(values.get("start_at")), _timestamp(values.get("end_at"))
    if start and end:
        detail["start_at"], detail["end_at"] = start, end
    duration = _duration(values.get("duration"))
    if duration:
        detail["duration"] = duration
    unit = _text(values.get("duration_unit"), 32)
    if unit:
        detail["duration_unit"] = unit
    reason = _text(values.get("reason"))
    if reason:
        detail["reason"] = reason
    return detail


def _attachments(spec, controls):
    """统计组内与顶层附件控件的文件数量，越界即停止。"""
    wanted, total, visited, stack = set(spec.attachments), 0, 0, [controls]
    while stack and visited < MAX_NODES:
        node = stack.pop()
        if isinstance(node, list):
            visited += 1
            stack.extend(node)
        elif isinstance(node, dict):
            visited += 1
            if node.get("id") in wanted and isinstance(node.get("value"), list):
                total += len(node["value"])
            stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
    return total


def read_leave_form(controls, spec=LEAVE):
    group = _group(spec, controls)
    if group is None:
        return None
    detail = _common(spec, _values(spec, group))
    count = _attachments(spec, controls)
    if count:
        detail["attachment_count"] = str(min(count, 99))
    return _usable(detail)


def read_overtime_form(controls, spec=OVERTIME):
    group = _group(spec, controls)
    if group is None:
        return None
    values = _values(spec, group)
    detail = _common(spec, values)
    rows = values.get("detail")
    if isinstance(rows, list) and rows:
        detail["detail_count"] = str(min(len(rows), 99))
    if isinstance(group, list):
        workers = next(
            (
                w
                for w in group
                if isinstance(w, dict) and w.get("id") == "widgetWorkGroupOvertimeWorkers"
            ),
            None,
        )
        if workers and isinstance(workers.get("open_ids"), list) and workers["open_ids"]:
            detail["worker_count"] = str(min(len(workers["open_ids"]), 99))
    return _usable(detail)


def _usable(detail):
    """至少要有一个类型或时长，且有时段或时长，才值得展示。"""
    if not detail or not ("start_at" in detail or "duration" in detail):
        return None
    return detail


def read_form_detail(approval_code, controls):
    """按审批定义读取表单明细；没有对应读取器时返回 None。"""
    spec = form_spec_for(approval_code)
    if spec is None:
        return None
    return (
        read_leave_form(controls, spec=spec)
        if spec.group_type == LEAVE.group_type
        else read_overtime_form(controls, spec=spec)
    )
