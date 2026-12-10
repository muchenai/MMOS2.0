from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class ApprovalFieldMapping:
    approval_type: str
    approval_code: str
    fields: dict[str, str]
    identity_source: str
    notes: str = ""
    subject_policy: str = "UNCONFIGURED"
    subject_widget_id: str = ""
    container_widget_ids: tuple[str, ...] = ()
    # 人员控件位于组控件内部（而非顶层）时才做一层组内查找。
    subject_nested: bool = False
    # 人员控件允许为空（如「加班人」非必填）时，回退到审批发起人。
    subject_fallback: str = ""


_DEFAULT_MAPPINGS: dict[str, ApprovalFieldMapping] = {
    "PERSONAL_INFO_CHANGE": ApprovalFieldMapping(
        approval_type="PERSONAL_INFO_CHANGE",
        approval_code="8E839A6D-2FCF-4DA5-9AB3-642E595C590D",
        fields={
            "change_types": "widget17935993993750001",
            # 毕业院校
            "school": "widget17935995526650001",
            "graduation_month": "widget17935995198510001",
            "major": "widget17935995718470001",
            "education": "widget17935996119060001",
            "enrollment_proof": "widget17936081995690001",
            # 联系方式
            "phone": "widget17935998199080001",
            "address": "widget17935998296850001",
            # 紧急联系人
            "emergency_contact": "widget17935998424730001",
            "emergency_relation": "widget17935998573230001",
            "emergency_phone": "widget17935998754480001",
            # 银行卡
            "bank_name": "widget17936001036650001",
            "bank_branch": "widget17935998908990001",
            "bank_account": "widget17935999117200001",
            "bank_card_pdf": "widget17936082691010001",
        },
        identity_source="instance.open_id -> scoped FeishuPersonMapping -> employee_no",
        notes=(
            "须明确启用自动入账策略。2026-11-27 只读核实定义 ACTIVE，15 个控件已登记。"
            "表单无「被变更人员」控件，只能本人申请；变更类型多选决定哪些字段有意义，"
            "未选中的分组控件保留空值，不据此清空人员主数据。"
        ),
        subject_policy="SELF_APPLICANT",
    ),
    "PROBATION_CONVERSION": ApprovalFieldMapping(
        approval_type="PROBATION_CONVERSION",
        approval_code="0A06E29E-2F0D-4BB0-9C5C-95308D9AAF32",
        fields={
            "applicant": "widget17885105883830001",
            "organization": "widget17885105883840001",
            "position": "widget17885105883870001",
            "hire_date": "widget17885105883910001",
            "expected_conversion_date": "widget17885105883960001",
            "conversion_date": "widget15995581416830001",
            "summary": "widget15995581782610001",
            "values_statement": "widget17889192610250001",
            "career_plan": "widget17889195746900001",
            "total_score": "widget17870301491330001",
            "probation_result": "widget17870303331010001",
            "conversion_type": "widget17887470103640001",
        },
        identity_source="form.applicant -> Feishu user -> employee_no",
        notes="部门、职位和入职时间来自多维表格引用控件，不直接当作员工主数据。",
        subject_policy="FORM_CONTACT",
        subject_widget_id="widget17885105883830001",
        container_widget_ids=("widget17885105649660001",),
    ),
    "POSITION_TRANSFER": ApprovalFieldMapping(
        approval_type="POSITION_TRANSFER",
        approval_code="BAAD6E8C-6B51-4F1A-A32D-A91499D2AC4F",
        fields={
            "applicant": "widget17890243254280001",
            "current_department": "widget17890243254270001",
            "current_position": "widget17890243254310001",
            "current_work_location": "widget17891401240660001",
            "application_type": "widget17890161568090001",
            "location_change_mode": "widget17890163421450001",
            "department": "widget17890217505770001",
            "position": "widget17890217505770002",
            "effective_date": "widget17891113699580001",
            # 同一张表单的地点分支有自己的目标控件和生效日期。
            "work_location": "widget17917966018810001",
            "work_location_effective_date": "widget17929861552220001",
            "reason": "widget17890241150610001",
            "grade_suggestion": "widget17890332190610001",
            "hr_grade_suggestion": "widget17890333898540001",
            "job_level": "widget17916017630480001",
            "management_level": "widget17916018312970001",
            "capability_level": "widget17916030629550001",
            "salary_effective_date": "widget17893123532520001",
            "hr_salary_note": "widget17890167905940001",
        },
        identity_source="form.work_account contact -> scoped FeishuPersonMapping -> employee_no",
        notes=(
            "2026-10-13 按用户提供的 202609140113 核实岗位变动申请。"
            "部门/职位为文本选项，必须显式映射 ERP ID；只接调岗，不推断晋升、留任或地点变更。"
        ),
        subject_policy="FORM_CONTACT",
        subject_widget_id="widget17890243254280001",
        container_widget_ids=("widget17890191910310001", "widget17890217505760001"),
    ),
    "RESIGNATION": ApprovalFieldMapping(
        approval_type="RESIGNATION",
        approval_code="852C591F-D3AB-44A3-B5ED-411136B5E9C7",
        fields={
            "reason": "widget16510500485890001",
            "last_workday": "widget16510500562920001",
            "handover_person": "widget17889510181050001",
        },
        identity_source="instance.open_id -> scoped FeishuPersonMapping -> employee_no",
        notes="2026-10-13 用户确认申请人就是离职人员；交接人不是变更对象。最后工作日次日零点生效。",
        subject_policy="SELF_APPLICANT",
    ),
}


# These definitions are verified for read-only approval display. They are kept
# outside MAPPINGS so observation and execution cannot treat them as lifecycle
# approval evidence or create an ERP write job.
_DEFAULT_READ_ONLY_MAPPINGS: dict[str, ApprovalFieldMapping] = {
    "BUSINESS_TRIP": ApprovalFieldMapping(
        approval_type="BUSINESS_TRIP",
        approval_code="983AE0B1-8BD9-47D8-85CA-C9CE7C8CA119",
        fields={
            "reason": "widget17927620321",
            "date_interval": "widget17927620323",
            "booking_line": "widget17927620324",
            "departure_country": "widget17927620325",
            "departure_province": "widget17927620326",
            "departure_city": "widget17927620327",
            "destination_country": "widget17927620328",
            "destination_province": "widget17927620329",
            "destination_city": "widget179276203210",
            "trip_type": "widget179276203211",
        },
        identity_source="instance.open_id -> scoped FeishuPersonMapping -> employee_no",
        notes="只读查询映射。出差行程为 fieldList，地区选项只保留飞书返回值，不执行出差事实写入。",
        subject_policy="SELF_APPLICANT",
    ),
    "SALARY_ADJUSTMENT": ApprovalFieldMapping(
        approval_type="SALARY_ADJUSTMENT",
        approval_code="0E7CBCF2-DDE3-4E99-BF95-0349160D0920",
        fields={
            "employee": "widget17900748195310001",
            "position": "widget17900748195320001",
            "work_location": "widget17900748195320002",
            "change_kind": "widget17900750428980001",
            "reason": "widget17901284618470001",
            "evidence": "widget17930113460110001",
            "before_base": "widget17901284891220001",
            "before_management": "widget17901284902180001",
            "before_capability": "widget17901284918020001",
            "after_base": "widget17901287302480001",
            "after_management": "widget17901287309010001",
            "after_capability": "widget17901287315170001",
            "effective_date": "widget17901289707270001",
            "hr_note": "widget17901289312300001",
        },
        identity_source="form.employee contact -> scoped FeishuPersonMapping -> employee_no",
        notes="只读查询映射。薪资金额和附件不进入人员状态或薪资生效写入链路，人员控件多选时保留未关联状态。",
        subject_policy="FORM_CONTACT",
        subject_widget_id="widget17900748195310001",
        container_widget_ids=("widget17900746848750001",),
    ),
    "REMOTE_WORK": ApprovalFieldMapping(
        approval_type="REMOTE_WORK",
        approval_code="DB1DF768-960A-4931-8AD7-9B33C330B5CC",
        fields={
            "notice": "widget17936726692320001",
            "outing_type": "widgetOutGroupType",
            "unit": "widgetOutGroupUnit",
            "start_at": "widgetOutGroupStartTime",
            "end_at": "widgetOutGroupEndTime",
            "duration": "widgetOutGroupInterval",
            "reason": "widgetOutGroupReason",
            "image": "widgetOutGroupImage",
        },
        identity_source="instance.open_id -> scoped FeishuPersonMapping -> employee_no",
        notes="只读查询映射。表单历史名称包含出差/居家办公，批准结果不改永久工作地点或出勤事实。",
        subject_policy="SELF_APPLICANT",
    ),
    "LEAVE": ApprovalFieldMapping(
        approval_type="LEAVE",
        approval_code="D1DC343F-8F74-4BFD-B16E-3B44AA429BF0",
        fields={
            # 组控件 widgetLeaveGroupV2（leaveGroupV2）；组内子控件按 id 取值，
            # 由 feishu/attendance_forms.py 统一读取，不进入原始控件投影。
            "leave_type": "widgetLeaveGroupType",
            "start_at": "widgetLeaveGroupStartTime",
            "end_at": "widgetLeaveGroupEndTime",
            "duration": "widgetLeaveGroupInterval",
            "duration_unit": "widgetLeaveGroupUnit",
            "reason": "widgetLeaveGroupReason",
            # 迟到/早走的抵扣参数，仅随申请记录展示。
            "feeding_arriving_late": "widgetLeaveGroupFeedingArrivingLate",
            "feeding_off_early": "widgetLeaveGroupFeedingOffLeaveEarly",
            "feeding_rest_daily": "widgetLeaveGroupFeedingRestDaily",
            # 假期类型带出的法定情形分支，未选类型时为空。
            "pregnancy_checkup": "widgetLeavePregnancyCheckUp",
            "infant_num": "widgetLeaveInfantNum",
            "difficult_labour": "widgetLeaveDifficultLabour",
            "premarital_checkup": "widgetLeavePremaritalCheckUp",
            "pregnancy_age": "widgetLeavePregnancyAge",
            "family_relation_type": "widgetLeaveFamilyRelationType",
            "time_zone": "widgetLeaveTimeZoneType",
            # 附件类控件按类型条件显示。
            "certification": "widgetLeaveCertification",
            "paid_leave_order_screenshot": "widget17896966887790001",
            "death_certificate": "widget17935865974560001",
            "relationship_proof": "widget17935866106350001",
            "supporting_document": "widget17889504692810001",
        },
        identity_source="instance.open_id -> scoped FeishuPersonMapping -> employee_no",
        notes=(
            "只读查询映射。2026-12-09 只读核实定义 ACTIVE（请假，全员实际使用模板；"
            "控件结构与原「请假-橙晨科技」一致）。"
            "表单无「请假人」控件，只能本人发起；leaveGroupV2 组内字段由飞书考勤配置决定选项，"
            "假期类型不在此断言枚举值，也不写入出勤事实。"
        ),
        subject_policy="SELF_APPLICANT",
    ),
    "OVERTIME": ApprovalFieldMapping(
        approval_type="OVERTIME",
        approval_code="914A14B2-F973-4794-AA66-4C7A1D173AA9",
        fields={
            # workGroup 控件组；组内子控件直接按 id 取值。
            "overtime_type": "widgetWorkGroupType",
            "start_at": "widgetWorkGroupStartTime",
            "end_at": "widgetWorkGroupEndTime",
            "duration": "widgetWorkGroupInterval",
            "duration_unit": "widgetWorkGroupUnit",
            "reason": "widgetWorkGroupReason",
            "rule": "widgetWorkGroupRule",
            "detail": "widgetWorkGroupDetail",
            "overtime_workers": "widgetWorkGroupOvertimeWorkers",
        },
        identity_source="form.overtime_workers contact -> scoped mapping -> employee_no",
        notes=(
            "只读查询映射。2026-12-09 只读核实定义 ACTIVE（加班，全员实际使用模板；"
            "控件结构与原「加班-橙晨科技」一致）。"
            "「加班人」为多选联系人控件且非必填，允许代他人提交，因此人员归属以该控件为准、"
            "为空时回退到发起人，多选时不绑定单个人员；该控件的 value 是显示名，"
            "归属按 open_id 校验。只做记录展示，不写入出勤事实或加班补偿。"
        ),
        subject_policy="FORM_CONTACT",
        subject_widget_id="widgetWorkGroupOvertimeWorkers",
        container_widget_ids=("widgetWorkGroup",),
        subject_nested=True,
        subject_fallback="INITIATOR",
    ),
}


_DEFAULT_DISPLAY_MAPPINGS: dict[str, ApprovalFieldMapping] = {
    **_DEFAULT_MAPPINGS,
    **_DEFAULT_READ_ONLY_MAPPINGS,
}


def _configured_overrides() -> dict:
    from django.conf import settings

    raw = getattr(settings, "FEISHU_HR_APPROVAL_OVERRIDES", None)
    return raw if isinstance(raw, dict) and raw else {}


def _merge_override(base: ApprovalFieldMapping, override: object) -> ApprovalFieldMapping:
    if isinstance(override, str):
        code = override.strip()
        return replace(base, approval_code=code) if code else base
    if not isinstance(override, dict):
        return base
    code = override.get("approval_code")
    next_code = code.strip() if isinstance(code, str) and code.strip() else base.approval_code
    next_fields = dict(base.fields)
    raw_fields = override.get("fields")
    if isinstance(raw_fields, dict):
        for key, value in raw_fields.items():
            if isinstance(key, str) and isinstance(value, str) and value.strip():
                next_fields[key] = value.strip()
    next_subject = base.subject_widget_id
    raw_subject = override.get("subject_widget_id")
    if isinstance(raw_subject, str) and raw_subject.strip():
        next_subject = raw_subject.strip()
    elif base.subject_widget_id:
        for logical_key, original_widget in base.fields.items():
            if original_widget == base.subject_widget_id and logical_key in next_fields:
                next_subject = next_fields[logical_key]
                break
    next_containers = base.container_widget_ids
    raw_containers = override.get("container_widget_ids")
    if isinstance(raw_containers, (list, tuple)):
        cleaned = tuple(
            item.strip() for item in raw_containers if isinstance(item, str) and item.strip()
        )
        if cleaned:
            next_containers = cleaned
    return replace(
        base,
        approval_code=next_code,
        fields=next_fields,
        subject_widget_id=next_subject,
        container_widget_ids=next_containers,
    )


def _resolved_map(
    base_map: dict[str, ApprovalFieldMapping],
) -> dict[str, ApprovalFieldMapping]:
    overrides = _configured_overrides()
    if not overrides:
        return base_map
    resolved = {
        key: _merge_override(mapping, overrides.get(key)) for key, mapping in base_map.items()
    }
    seen_codes: set[str] = set()
    for mapping in resolved.values():
        if mapping.approval_code in seen_codes:
            raise ValueError(f"duplicate approval_code override: {mapping.approval_code}")
        seen_codes.add(mapping.approval_code)
    return resolved


class _OverridableMappings(Mapping[str, ApprovalFieldMapping]):
    """Read-only mapping view that transparently applies FEISHU_HR_APPROVAL_OVERRIDES."""

    def __init__(self, base: dict[str, ApprovalFieldMapping]):
        self._base = base

    def _current(self) -> dict[str, ApprovalFieldMapping]:
        return _resolved_map(self._base)

    def __getitem__(self, key: str) -> ApprovalFieldMapping:
        return self._current()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._base)

    def __len__(self) -> int:
        return len(self._base)


MAPPINGS: Mapping[str, ApprovalFieldMapping] = _OverridableMappings(_DEFAULT_MAPPINGS)
READ_ONLY_MAPPINGS: Mapping[str, ApprovalFieldMapping] = _OverridableMappings(
    _DEFAULT_READ_ONLY_MAPPINGS
)
DISPLAY_MAPPINGS: Mapping[str, ApprovalFieldMapping] = _OverridableMappings(
    _DEFAULT_DISPLAY_MAPPINGS
)


def default_display_mappings() -> dict[str, ApprovalFieldMapping]:
    """Return immutable baseline production mappings (ignoring runtime overrides)."""
    return _DEFAULT_DISPLAY_MAPPINGS


def get_approval_mapping(approval_type: str) -> ApprovalFieldMapping:
    try:
        return MAPPINGS[approval_type]
    except KeyError as exc:
        raise ValueError(f"unsupported approval mapping: {approval_type}") from exc
