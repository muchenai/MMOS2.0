"""assignment 人事用例；保留现有事务和业务语义。"""

from datetime import date

from django.db import transaction

from modules.hr.models import EmploymentAssignment, Person, PersonLifecycleHistory, PersonnelChange
from modules.organization.models import Organization, Position


@transaction.atomic
def apply_assignment_approval(payload: dict):
    approval_type = str(payload.get("approval_type", "")).upper()
    if approval_type not in {"POSITION_TRANSFER", "DEPARTMENT_TRANSFER"}:
        raise ValueError("assignment approval type is required")
    person = Person.objects.select_for_update().get(
        employee_no=str(payload.get("employee_no", "")).strip()
    )
    instance_code = str(payload.get("instance_code", "")).strip()
    existing = PersonnelChange.objects.filter(details__instance_code=instance_code).first()
    if existing:
        return existing
    organization = (
        Organization.objects.get(pk=payload["organization_id"])
        if payload.get("organization_id")
        else person.organization
    )
    position = (
        Position.objects.get(pk=payload["position_id"])
        if payload.get("position_id")
        else person.position
    )
    today = date.fromisoformat(payload.get("effective_date", date.today().isoformat()))
    EmploymentAssignment.objects.filter(
        person=person, status="ACTIVE", effective_to__isnull=True
    ).update(status="CLOSED", effective_to=today)
    EmploymentAssignment.objects.create(
        person=person,
        organization=organization,
        position=position,
        effective_from=today,
        status="ACTIVE",
    )
    change = PersonnelChange.objects.create(
        status="APPROVED",
        details={
            "instance_code": instance_code,
            "person_id": person.pk,
            "change_type": approval_type,
        },
    )
    person.organization = organization
    person.position = position
    person.save(update_fields=["organization", "position", "updated_at"])
    PersonLifecycleHistory.objects.create(
        status="RECORDED",
        details={
            "person_id": person.pk,
            "event_type": approval_type,
            "effective_date": today.isoformat(),
            "source_instance_code": instance_code,
        },
    )
    return change
