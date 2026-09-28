"""lifecycle 人事用例；保留现有事务和业务语义。"""

from datetime import date

from django.db import transaction

from modules.hr.models import EmploymentAssignment, Person, PersonLifecycleHistory, PersonnelChange
from modules.organization.services import lock_structure_mutation


@transaction.atomic
def apply_lifecycle_approval(payload: dict):
    """应用入职、调岗、调部门和离职的通用状态变更骨架。"""
    approval_type = str(payload.get("approval_type", "")).strip().upper()
    employee_no = str(payload.get("employee_no", "")).strip()
    instance_code = str(payload.get("instance_code", "")).strip()
    if not approval_type or not employee_no or not instance_code:
        raise ValueError("approval_type, employee_no and instance_code are required")
    if approval_type == "RESIGNATION":
        lock_structure_mutation()
    person = Person.objects.select_for_update().get(employee_no=employee_no)
    existing = PersonnelChange.objects.filter(details__instance_code=instance_code).first()
    if existing:
        return existing
    target_status = {
        "ONBOARDING": "ACTIVE",
        "RESIGNATION": "RESIGNED",
        "POSITION_TRANSFER": person.status,
        "DEPARTMENT_TRANSFER": person.status,
    }.get(approval_type)
    if target_status is None:
        raise ValueError(f"unsupported lifecycle approval type: {approval_type}")
    change = PersonnelChange.objects.create(
        status="APPROVED",
        details={
            "instance_code": instance_code,
            "person_id": person.person_id,
            "change_type": approval_type,
            "payload": payload,
        },
    )
    previous_status = person.status
    if target_status != previous_status:
        person.status = target_status
        person.save(update_fields=["status", "updated_at"])
    if approval_type == "RESIGNATION":
        for assignment in EmploymentAssignment.objects.select_for_update().filter(
            person=person, is_primary=True, status="ACTIVE", effective_to__isnull=True
        ):
            assignment.status = "CLOSED"
            assignment.effective_to = date.today()
            assignment.save(update_fields=["status", "effective_to", "updated_at"])
    PersonLifecycleHistory.objects.create(
        status="RECORDED",
        details={
            "person_id": person.person_id,
            "event_type": approval_type,
            "from_status": previous_status,
            "to_status": target_status,
            "source_instance_code": instance_code,
        },
    )
    return change
