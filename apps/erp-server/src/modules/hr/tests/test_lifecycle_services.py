from datetime import date

import pytest
from django.contrib.auth import get_user_model

from modules.hr.models import EmploymentAssignment, Person
from modules.hr.services import apply_lifecycle_approval, change_primary_assignment
from modules.organization.models import Organization, Position


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("approval_type", "expected_status"),
    [("ONBOARDING", "ACTIVE"), ("RESIGNATION", "RESIGNED")],
)
def test_lifecycle_approval_updates_person_status(approval_type, expected_status):
    person = Person.objects.create(employee_no="E-200", name="生命周期员工", status="PENDING")
    result = apply_lifecycle_approval(
        {"approval_type": approval_type, "employee_no": "E-200", "instance_code": approval_type}
    )
    person.refresh_from_db()
    assert result.status == "APPROVED"
    assert person.status == expected_status


@pytest.mark.django_db
def test_resignation_closes_current_primary_assignment():
    actor = get_user_model().objects.create_superuser(username="hr-resignation", password="unused")
    organization = Organization.objects.create(organization_code="D1", organization_name="研发")
    position = Position.objects.create(
        position_code="P1", position_name="工程师", organization=organization
    )
    person = Person.objects.create(employee_no="E-201", name="离职员工", status="ACTIVE")
    change_primary_assignment(actor, person.pk, organization.pk, position.pk, None, "首次任职")
    apply_lifecycle_approval(
        {"approval_type": "RESIGNATION", "employee_no": "E-201", "instance_code": "leave-201"}
    )
    assignment = EmploymentAssignment.objects.get(person=person)
    assert assignment.status == "CLOSED"
    assert assignment.effective_to == date.today()
