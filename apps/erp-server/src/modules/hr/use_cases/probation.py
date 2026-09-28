"""probation 人事用例；保留现有事务和业务语义。"""

from datetime import date

from django.db import transaction

from modules.hr.models import Person, PersonLifecycleHistory, PersonnelChange, ProbationConversion
from modules.organization.services import lock_structure_mutation


@transaction.atomic
def apply_probation_approval(payload: dict) -> ProbationConversion:
    employee_no = str(payload.get("employee_no", "")).strip()
    instance_code = str(payload.get("instance_code", "")).strip()
    if not employee_no or not instance_code:
        raise ValueError("employee_no and instance_code are required")
    lock_structure_mutation()
    person = Person.objects.select_for_update().get(employee_no=employee_no)
    conversion_date = date.fromisoformat(payload["effective_date"])
    existing = ProbationConversion.objects.filter(details__instance_code=instance_code).first()
    if existing:
        return existing
    if person.status not in {"PROBATION", "TRIAL", "ACTIVE"}:
        raise ValueError(f"person status does not allow conversion: {person.status}")
    change = PersonnelChange.objects.create(
        status="APPROVED",
        details={
            "instance_code": instance_code,
            "person_id": person.person_id,
            "change_type": "PROBATION_CONVERSION",
        },
    )
    conversion = ProbationConversion.objects.create(
        status="APPROVED",
        details={
            "instance_code": instance_code,
            "person_id": person.person_id,
            "conversion_date": conversion_date.isoformat(),
            "change_id": change.id,
        },
    )
    previous_status = person.status
    person.status = "ACTIVE"
    person.save(update_fields=["status", "updated_at"])
    PersonLifecycleHistory.objects.create(
        status="RECORDED",
        details={
            "person_id": person.person_id,
            "event_type": "PROBATION_CONVERSION",
            "from_status": previous_status,
            "to_status": "ACTIVE",
            "effective_date": conversion_date.isoformat(),
            "source_instance_code": instance_code,
        },
    )
    return conversion
