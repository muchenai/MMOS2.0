"""任职确认响应投影：事务内读取原始请求回执，不拿当前人员版本伪装重放结果。"""

from django.db import transaction
from ninja.errors import HttpError

from ..models import PersonnelChange
from ..types import AssignmentCommand
from .assignment import change_primary_assignment


@transaction.atomic
def submit_assignment(actor, person_id, command: AssignmentCommand, *, preview_token):
    assignment = change_primary_assignment(actor, person_id, command, preview_token=preview_token)
    receipt = PersonnelChange.objects.get(
        person_id=person_id, idempotency_key=command.idempotency_key
    )
    if receipt.assignment_id != assignment.pk or receipt.result_version is None:
        raise HttpError(409, "任职请求回执不完整，请先核实")
    return dict(
        assignment_id=assignment.pk,
        company_id=assignment.company_id,
        department_id=assignment.organization_id,
        position_id=assignment.position_id,
        manager_id=assignment.manager_id,
        effective_from=assignment.effective_from,
        effective_to=assignment.effective_to,
        status=assignment.status,
        changed_by_id=assignment.changed_by_id,
        change_reason=assignment.change_reason,
        result_version=receipt.result_version,
    )
