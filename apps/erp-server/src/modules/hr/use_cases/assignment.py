"""人员主任职的唯一事务写入口，强制公司命令及授权预览。"""

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit import services as audit
from modules.organization.services import lock_structure_mutation

from ..models import Person, PersonnelChange
from ..types import AssignmentCommand
from .assignment_preview import (
    command_data,
    command_digest,
    current_for_change,
    require_direct_manager_editable,
    validate_preview,
)
from .assignment_validation import assignment_ids, target_resources
from .assignment_write import replace_assignment


@transaction.atomic
def change_primary_assignment(actor, person_id, command: AssignmentCommand, *, preview_token=""):
    from modules.iam.services import advance_authorization_revision

    lock_structure_mutation()
    data = command_data(actor, person_id, command)
    person = get_object_or_404(Person.objects.select_for_update(), pk=person_id)
    today = timezone.localdate()
    current = current_for_change(person, today)
    digest = command_digest(actor, data)
    receipt = (
        PersonnelChange.objects.select_related("assignment")
        .filter(person=person, idempotency_key=data["idempotency_key"])
        .first()
    )
    if receipt:
        if receipt.request_digest != digest:
            raise HttpError(409, "幂等键已经用于不同的任职命令")
        if (
            receipt.assignment_id is None
            or receipt.assignment.person_id != person.pk
            or receipt.status not in {"APPLIED", "UNCHANGED"}
            or receipt.result_version is None
            or receipt.result_version > person.assignment_version
        ):
            raise HttpError(409, "任职幂等结果不完整，请先核实")
        return receipt.assignment
    if person.assignment_version != data["expected_version"]:
        raise HttpError(409, "任职已更新，请重新加载后编辑")
    require_direct_manager_editable(person, current, data["manager_id"])
    company, department, position, manager = target_resources(person, data)
    validate_preview(actor, person, data, preview_token)
    before = assignment_ids(current) if current else {}
    after = dict(
        company_id=company.pk,
        organization_id=department.pk,
        position_id=position.pk if position else None,
        manager_id=manager.pk if manager else None,
    )
    changed = current is None or before != after
    if changed:
        assignment = replace_assignment(
            actor=actor,
            person=person,
            current=current,
            company=company,
            department=department,
            position=position,
            manager=manager,
            date=today,
            reason=data["reason"],
        )
        advance_authorization_revision()
        audit.record_business_operation(
            actor=actor,
            action="assignment.changed",
            object_type="assignment",
            object_id=person.pk,
            before={**before, "assignment_version": data["expected_version"]},
            after={
                **after,
                "assignment_id": assignment.pk,
                "assignment_version": person.assignment_version,
            },
            reason=data["reason"],
        )
    else:
        assignment = current
    change = PersonnelChange.objects.create(
        person=person,
        company_id=company.pk,
        assignment=assignment,
        idempotency_key=data["idempotency_key"],
        request_digest=digest,
        result_version=person.assignment_version,
        status="APPLIED" if changed else "UNCHANGED",
        applied_at=timezone.now(),
        details={
            "source": "MANUAL_ASSIGNMENT",
            "actor_id": actor.pk,
            "before": before,
            "after": after,
            "reason": data["reason"],
        },
    )
    if changed and assignment is not None and assignment.source_change_id is None:
        assignment.source_change_id = change.pk
        assignment.save(update_fields=["source_change_id", "updated_at"])
    return assignment
