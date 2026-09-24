from datetime import date

import pytest

from modules.hr import services
from modules.hr.models import EmploymentAssignment, Person
from modules.organization.models import Organization, Position


@pytest.mark.django_db
def test_import_primary_assignment_creates_person_and_is_idempotent():
    company = Organization.objects.create(
        organization_code="COMPANY", organization_name="总公司", organization_type="COMPANY"
    )
    department = Organization.objects.create(
        organization_code="HR", organization_name="人事处", parent=company
    )
    position = Position.objects.create(
        position_code="P1", position_name="招聘专员", organization=company
    )
    rows = [
        {
            "employee_no": "E-1",
            "name": "张三",
            "organization_id": department.pk,
            "position_id": position.pk,
        }
    ]

    first = services.import_primary_assignments(
        rows, effective_on=date(2026, 9, 24), source_batch_id=7
    )
    second = services.import_primary_assignments(
        rows, effective_on=date(2026, 9, 24), source_batch_id=7
    )

    person = Person.objects.get(employee_no="E-1")
    assert first == {"created": 1, "unchanged": 0}
    assert second == {"created": 0, "unchanged": 1}
    assert person.organization_id == department.pk
    assert person.position_id == position.pk
    assert list(
        EmploymentAssignment.objects.filter(person=person).values_list("effective_from", flat=True)
    ) == [date(2026, 9, 24)]


@pytest.mark.django_db
def test_import_primary_assignment_rejects_existing_different_assignment():
    company = Organization.objects.create(
        organization_code="COMPANY", organization_name="总公司", organization_type="COMPANY"
    )
    old = Organization.objects.create(
        organization_code="OLD", organization_name="旧部门", parent=company
    )
    new = Organization.objects.create(
        organization_code="NEW", organization_name="新部门", parent=company
    )
    person = Person.objects.create(employee_no="E-1", name="张三", organization=old)

    with pytest.raises(ValueError, match="assignment_conflict"):
        services.import_primary_assignments(
            [
                {
                    "employee_no": "E-1",
                    "name": "张三",
                    "organization_id": new.pk,
                    "position_id": None,
                }
            ],
            effective_on=date(2026, 9, 24),
            source_batch_id=7,
        )

    person.refresh_from_db()
    assert person.organization_id == old.pk
