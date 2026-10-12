from datetime import date

import pytest
from django.contrib.auth import get_user_model
from ninja.errors import HttpError

from modules.hr.models import EmploymentAssignment, Person
from modules.hr.services import apply_lifecycle_approval
from modules.organization.models import Organization, Position


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("approval_type", "expected_status"),
    [("ONBOARDING", "ACTIVE"), ("RESIGNATION", "RESIGNED")],
)
def test_raw_lifecycle_approval_cannot_update_person_status(approval_type, expected_status):
    person = Person.objects.create(employee_no="E-200", name="生命周期员工", status="PENDING")
    with pytest.raises(HttpError) as error:
        apply_lifecycle_approval(
            {"approval_type": approval_type, "employee_no": "E-200", "instance_code": approval_type}
        )
    person.refresh_from_db()
    assert error.value.status_code == 503
    assert person.status == "PENDING"
    assert person.status != expected_status


@pytest.mark.django_db
def test_raw_resignation_does_not_close_current_primary_assignment():
    actor = get_user_model().objects.create_superuser(username="hr-resignation", password="unused")
    organization = Organization.objects.create(organization_code="D1", organization_name="研发")
    position = Position.objects.create(
        position_code="P1", position_name="工程师", organization=organization
    )
    person = Person.objects.create(employee_no="E-201", name="离职员工", status="ACTIVE")
    # 生命周期专项保留旧历史数据，不通过已经退役的无版本写服务建立 fixture。
    person.organization, person.position = organization, position
    person.save()
    EmploymentAssignment.objects.create(
        person=person,
        organization=organization,
        position=position,
        effective_from=date.today(),
        changed_by=actor,
    )
    with pytest.raises(HttpError) as error:
        apply_lifecycle_approval(
            {"approval_type": "RESIGNATION", "employee_no": "E-201", "instance_code": "leave-201"}
        )
    assignment = EmploymentAssignment.objects.get(person=person)
    assert error.value.status_code == 503
    assert assignment.status == "ACTIVE"
    assert assignment.effective_to is None
