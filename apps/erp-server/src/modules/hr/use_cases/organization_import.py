"""经核对的飞书初始主任职写入。"""

from datetime import date

from django.db import transaction

from modules.organization.models import Organization, Position

from ..models import EmploymentAssignment, Person


@transaction.atomic
def import_primary_assignments(
    rows: list[dict], *, effective_on: date, source_batch_id: int
) -> dict:
    if not isinstance(rows, list) or not isinstance(effective_on, date) or source_batch_id <= 0:
        raise ValueError("assignment_import_invalid")
    seen = set()
    created = unchanged = 0
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("assignment_import_invalid")
        employee_no = row.get("employee_no")
        name = row.get("name")
        organization_id = row.get("organization_id")
        position_id = row.get("position_id")
        if (
            not isinstance(employee_no, str)
            or not employee_no.strip()
            or employee_no in seen
            or not isinstance(name, str)
            or not name.strip()
            or not isinstance(organization_id, int)
            or (position_id is not None and not isinstance(position_id, int))
        ):
            raise ValueError("assignment_import_invalid")
        seen.add(employee_no)
        organization = Organization.objects.get(pk=organization_id)
        if organization.organization_type != "DEPARTMENT" or organization.status != "ACTIVE":
            raise ValueError("assignment_organization_invalid")
        position = Position.objects.get(pk=position_id) if position_id is not None else None
        if position is not None and (
            position.organization.organization_type != "COMPANY" or position.status != "ACTIVE"
        ):
            raise ValueError("assignment_position_invalid")
        person = Person.objects.select_for_update().filter(employee_no=employee_no).first()
        if person is not None and (
            (person.organization_id is not None and person.organization_id != organization_id)
            or (person.position_id is not None and person.position_id != position_id)
        ):
            raise ValueError("assignment_conflict")
        if person is None:
            person = Person.objects.create(
                employee_no=employee_no,
                name=name.strip(),
                status="ACTIVE",
                person_type="INTERNAL",
                organization=organization,
                position=position,
            )
        else:
            changed = []
            if person.organization_id is None:
                person.organization = organization
                changed.append("organization")
            if person.position_id is None and position_id is not None:
                person.position = position
                changed.append("position")
            if changed:
                person.save(update_fields=[*changed, "updated_at"])
        assignment = (
            EmploymentAssignment.objects.select_for_update()
            .filter(person=person, is_primary=True, effective_to__isnull=True)
            .first()
        )
        if assignment is not None:
            if (
                assignment.organization_id != organization_id
                or assignment.position_id != position_id
            ):
                raise ValueError("assignment_conflict")
            unchanged += 1
            continue
        EmploymentAssignment.objects.create(
            person=person,
            organization=organization,
            position=position,
            effective_from=effective_on,
            is_primary=True,
            status="ACTIVE",
        )
        created += 1
    return {"created": created, "unchanged": unchanged}
