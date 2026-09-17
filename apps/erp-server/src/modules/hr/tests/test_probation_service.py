import pytest

from modules.hr.models import Person, ProbationConversion
from modules.hr.services import apply_probation_approval


@pytest.mark.django_db
def test_apply_probation_approval_updates_person_once():
    person = Person.objects.create(employee_no="E-100", name="测试员工", status="PROBATION")
    payload = {"instance_code": "inst-100", "employee_no": "E-100", "effective_date": "2026-09-15"}

    first = apply_probation_approval(payload)
    second = apply_probation_approval(payload)

    person.refresh_from_db()
    assert person.status == "ACTIVE"
    assert first.id == second.id
    assert ProbationConversion.objects.count() == 1
