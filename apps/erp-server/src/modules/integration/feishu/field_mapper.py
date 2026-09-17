from datetime import date

from modules.approval.types import NormalizedApproval


def normalize_approval(payload: dict) -> NormalizedApproval:
    """将飞书审批详情转换为稳定的 ERP 内部对象。"""
    instance_code = str(payload.get("instance_code", payload.get("approval_code", ""))).strip()
    employee_no = str(payload.get("employee_no", "")).strip()
    if not instance_code or not employee_no:
        raise ValueError("instance_code and employee_no are required")
    effective = payload.get("effective_date")
    effective_date = (
        date.fromisoformat(effective) if isinstance(effective, str) and effective else None
    )
    return NormalizedApproval(
        instance_code=instance_code,
        approval_type=str(payload.get("approval_type", "")).strip(),
        status=str(payload.get("status", "PENDING")).strip().upper(),
        employee_no=employee_no,
        tenant_key=str(payload.get("tenant_key", "")),
        definition_code=str(payload.get("definition_code", "")),
        effective_date=effective_date,
        organization_code=payload.get("organization_code"),
        position_code=payload.get("position_code"),
        payload=payload,
    )
