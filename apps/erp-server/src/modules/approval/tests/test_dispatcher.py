from modules.approval.dispatcher import dispatch_approval
from modules.approval.types import NormalizedApproval


def test_dispatcher_selects_probation_handler():
    approval = NormalizedApproval(
        instance_code="inst-1",
        approval_type="PROBATION_CONVERSION",
        status="APPROVED",
        employee_no="E-001",
    )
    assert dispatch_approval(approval) == "probation"
