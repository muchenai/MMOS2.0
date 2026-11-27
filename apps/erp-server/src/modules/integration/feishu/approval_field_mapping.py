from dataclasses import dataclass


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


MAPPINGS = {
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
            "application_type": "widget17890161568090001",
            "department": "widget17890217505770001",
            "position": "widget17890217505770002",
            "effective_date": "widget17891113699580001",
            # 同一张表单的地点分支有自己的目标控件和生效日期。
            "work_location": "widget17917966018810001",
            "work_location_effective_date": "widget17929861552220001",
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
READ_ONLY_MAPPINGS = {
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
            "probation_result": "widget17870303331010001",
            "conversion_type": "widget17887470103640001",
            "probation_base": "widget17889317952140001",
            "probation_capability": "widget17889318113230001",
            "probation_management": "widget17889318208160001",
        },
        identity_source="form.employee contact -> scoped FeishuPersonMapping -> employee_no",
        notes="只读查询映射。薪资金额和附件不进入人员状态或薪资生效写入链路，人员控件多选时保留未关联状态。",
        subject_policy="FORM_CONTACT",
        subject_widget_id="widget17900748195310001",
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
            "只读查询映射。2026-11-27 只读核实定义 ACTIVE，15 个控件已登记。"
            "表单无「被变更人员」控件，只能本人申请；变更类型多选决定哪些字段有意义，"
            "未选中的分组控件保留空值，不据此清空人员主数据。"
        ),
        subject_policy="SELF_APPLICANT",
    ),
}


DISPLAY_MAPPINGS = {**MAPPINGS, **READ_ONLY_MAPPINGS}


def get_approval_mapping(approval_type: str) -> ApprovalFieldMapping:
    try:
        return MAPPINGS[approval_type]
    except KeyError as exc:
        raise ValueError(f"unsupported approval mapping: {approval_type}") from exc
