from django.db import transaction

from modules.approval.models import ApprovalInstance
from modules.approval.types import NormalizedApproval

from .dispatcher import process_approval

__all__ = ["record_approval_instance", "process_approval"]


@transaction.atomic
def record_approval_instance(approval: NormalizedApproval) -> ApprovalInstance:
    instance, _ = ApprovalInstance.objects.update_or_create(
        details__instance_code=approval.instance_code,
        defaults={
            "status": approval.status,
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
