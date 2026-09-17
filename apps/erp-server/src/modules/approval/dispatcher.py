from modules.approval.types import NormalizedApproval

HANDLERS = {
    "PROBATION_CONVERSION": "probation",
    "ONBOARDING": "onboarding",
    "POSITION_TRANSFER": "transfer",
    "DEPARTMENT_TRANSFER": "department_change",
    "RESIGNATION": "resignation",
}


def dispatch_approval(approval: NormalizedApproval) -> str:
    try:
        return HANDLERS[approval.approval_type]
    except KeyError as exc:
        raise ValueError(f"unsupported approval type: {approval.approval_type}") from exc


def process_approval(approval: NormalizedApproval):
    """分发已标准化审批；业务处理委托给所属模块服务。"""
    handler = dispatch_approval(approval)
    if handler == "probation":
        from modules.hr.services import apply_probation_approval

        return apply_probation_approval(approval.payload)
    from modules.hr.services import apply_assignment_approval, apply_lifecycle_approval

    if handler in {"transfer", "department_change"}:
        return apply_assignment_approval(approval.payload)
    return apply_lifecycle_approval(approval.payload)
