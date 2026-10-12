import json

from modules.integration.feishu.approval_field_mapping import MAPPINGS


def parse_approval_instance(instance: dict) -> dict:
    """历史纯字段探索，不是可信证据；employee_identity 为发起人，不保证是变更对象。

    禁止将此结果用于自动 HR 生效；需在新链路核实明确员工控件及复合字段真实形状。
    """
    form = instance.get("form", "[]")
    controls = json.loads(form) if isinstance(form, str) else form
    values = {item.get("id"): item.get("value") for item in controls if isinstance(item, dict)}
    approval_code = instance.get("approval_code", "")
    mapping = next(
        (item for item in MAPPINGS.values() if item.approval_code == approval_code), None
    )
    if mapping is None:
        raise ValueError(f"unsupported approval code: {approval_code}")
    result = {
        "instance_code": instance.get("instance_code", ""),
        "approval_type": mapping.approval_type,
        "status": str(instance.get("status", "PENDING")).upper(),
        "employee_identity": instance.get("user_id") or instance.get("open_id", ""),
    }
    if mapping.approval_type == "RESIGNATION":
        result["effective_date"] = values.get(mapping.fields["last_workday"])
        result["resignation_reason"] = values.get(mapping.fields["reason"], "")
        result["handover_person"] = values.get(mapping.fields["handover_person"])
    elif mapping.approval_type == "POSITION_TRANSFER":
        transfer = values.get(mapping.fields["job_adjust_group"]) or {}
        result["organization_id"] = transfer.get("new_department_id")
        result["position_id"] = transfer.get("new_position_id")
        result["effective_date"] = transfer.get("effective_date")
    elif mapping.approval_type == "PROBATION_CONVERSION":
        result["effective_date"] = values.get(mapping.fields["conversion_date"])
    return result
