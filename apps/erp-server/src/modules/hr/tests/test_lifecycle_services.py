import pytest

from modules.hr.models import Person
from modules.hr.services import apply_lifecycle_approval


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
