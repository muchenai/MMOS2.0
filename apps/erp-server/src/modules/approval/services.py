from django.db import transaction

from modules.approval.models import ApprovalAction, ApprovalInstance
from modules.approval.types import NormalizedApproval

from .dispatcher import process_approval

__all__ = ["record_approval_instance", "record_project_review", "process_approval"]


@transaction.atomic
def record_approval_instance(approval: NormalizedApproval) -> ApprovalInstance:
    instance, _ = ApprovalInstance.objects.update_or_create(
        details__instance_code=approval.instance_code,
        defaults={
            "status": approval.status,
            "approval_type": approval.approval_type,
            "details": {
                **approval.payload,
                "instance_code": approval.instance_code,
                "approval_type": approval.approval_type,
                "employee_no": approval.employee_no,
                "tenant_key": approval.tenant_key,
            },
        },
    )
    return instance


@transaction.atomic
def record_project_review(
    *,
    application_id: int,
    actor_id: int,
    decision: str,
    reason: str,
    version: int,
    round: int,
    decided_at,
) -> ApprovalInstance:
    """Record one fixed single-node project review and its immutable action."""
    instance = (
        ApprovalInstance.objects.select_for_update()
        .filter(
            approval_type="PROJECT_INITIATION",
            object_type="project_initiation_request",
            object_id=application_id,
        )
        .first()
    )
    details = {
        "approval_type": "PROJECT_INITIATION",
        "application_id": application_id,
        "decision": decision,
        "reviewer_id": actor_id,
        "reason": reason,
        "version": version,
        "round": round,
    }
    if instance is None:
        instance = ApprovalInstance.objects.create(
            status=decision,
            details=details,
            approval_type="PROJECT_INITIATION",
            object_type="project_initiation_request",
            object_id=application_id,
            current_round=round,
            decided_at=decided_at,
        )
    else:
        instance.status = decision
        instance.details = details
        instance.current_round = round
        instance.decided_at = decided_at
        instance.save(
            update_fields=["status", "details", "current_round", "decided_at", "updated_at"]
        )
    ApprovalAction.objects.create(
        status=decision,
        details=details,
        instance=instance,
        actor_id=actor_id,
        decision=decision,
        reason=reason,
        round=round,
        application_version=version,
        decided_at=decided_at,
    )
    return instance
