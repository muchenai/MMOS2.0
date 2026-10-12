import pytest
from ninja.errors import HttpError

from modules.hr.models import Person, ProbationConversion
from modules.hr.services import apply_probation_approval


@pytest.mark.django_db
def test_raw_probation_repeated_requests_cannot_update_person():
    person = Person.objects.create(employee_no="E-100", name="测试员工", status="PROBATION")
    payload = {"instance_code": "inst-100", "employee_no": "E-100", "effective_date": "2026-09-15"}

    for _ in range(2):
        with pytest.raises(HttpError) as error:
            apply_probation_approval(payload)
        assert error.value.status_code == 503

    person.refresh_from_db()
    assert person.status == "PROBATION"
    assert ProbationConversion.objects.count() == 0
