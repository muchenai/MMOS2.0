from datetime import date

import pytest
from ninja.errors import HttpError

from modules.hr.models import EmploymentAssignment, Person
from modules.hr.services import apply_assignment_approval
from modules.organization.models import Organization, Position


@pytest.mark.django_db
def test_unverified_transfer_preserves_previous_assignment():
    old_org = Organization.objects.create(organization_code="OLD", organization_name="旧部门")
    new_org = Organization.objects.create(organization_code="NEW", organization_name="新部门")
    old_pos = Position.objects.create(
        position_code="P-OLD", position_name="旧岗位", organization=old_org
    )
    new_pos = Position.objects.create(
        position_code="P-NEW", position_name="新岗位", organization=new_org
    )
    person = Person.objects.create(
        employee_no="E-300",
        name="调岗员工",
        status="ACTIVE",
        organization=old_org,
        position=old_pos,
    )
    EmploymentAssignment.objects.create(
        person=person,
        organization=old_org,
        position=old_pos,
        effective_from=date(2026, 1, 1),
        status="ACTIVE",
    )
    with pytest.raises(HttpError) as caught:
        apply_assignment_approval(
            {
                "approval_type": "DEPARTMENT_TRANSFER",
                "employee_no": "E-300",
                "instance_code": "move-1",
                "organization_id": new_org.pk,
                "position_id": new_pos.pk,
            }
        )
    assert caught.value.status_code == 503
    person.refresh_from_db()
    assert person.organization_id == old_org.pk
    assert person.position_id == old_pos.pk
    assert EmploymentAssignment.objects.filter(person=person, status="ACTIVE").count() == 1
    assert EmploymentAssignment.objects.count() == 1
