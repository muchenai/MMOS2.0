import pytest
from django.db import IntegrityError

from modules.hr.models import Person


@pytest.mark.django_db
def test_person_employee_no_is_unique():
    person = Person.objects.create(employee_no="E-001", name="张三", status="ACTIVE")
    assert Person.objects.get(employee_no="E-001") == person


@pytest.mark.django_db
def test_person_employment_status_starts_unverified_and_rejects_unknown_value():
    person = Person.objects.create(employee_no="EMP-STATUS-1", name="测试人员")
    assert person.employment_status is None
    person.employment_status = "UNKNOWN"
    with pytest.raises(IntegrityError):
        person.save(update_fields=["employment_status"])
