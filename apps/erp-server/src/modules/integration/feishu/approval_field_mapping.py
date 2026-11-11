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


def get_approval_mapping(approval_type: str) -> ApprovalFieldMapping:
    try:
        return MAPPINGS[approval_type]
    except KeyError as exc:
        raise ValueError(f"unsupported approval mapping: {approval_type}") from exc
