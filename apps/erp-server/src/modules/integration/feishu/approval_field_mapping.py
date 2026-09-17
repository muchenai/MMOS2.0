from dataclasses import dataclass


@dataclass(frozen=True)
class ApprovalFieldMapping:
    approval_type: str
    approval_code: str
    fields: dict[str, str]
    identity_source: str
    notes: str = ""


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
    ),
    "POSITION_TRANSFER": ApprovalFieldMapping(
        approval_type="POSITION_TRANSFER",
        approval_code="2CBDD706-C468-40E2-AC88-EB96C08F7DAF",
        fields={"job_adjust_group": "widget17157433620"},
        identity_source="approval initiator or detail applicant -> Feishu user -> employee_no",
        notes=(
            "apaascorehrJobAdjustGroup 是复合控件，必须从审批实例详情解析新部门、新岗位和生效日期。"
        ),
    ),
    "RESIGNATION": ApprovalFieldMapping(
        approval_type="RESIGNATION",
        approval_code="852C591F-D3AB-44A3-B5ED-411136B5E9C7",
        fields={
            "reason": "widget16510500485890001",
            "last_workday": "widget16510500562920001",
            "handover_person": "widget17889510181050001",
        },
        identity_source="approval initiator or detail applicant -> Feishu user -> employee_no",
        notes="离职生效日期使用预计最后工作日，不使用审批完成时间。",
    ),
}


def get_approval_mapping(approval_type: str) -> ApprovalFieldMapping:
    try:
        return MAPPINGS[approval_type]
    except KeyError as exc:
        raise ValueError(f"unsupported approval mapping: {approval_type}") from exc
