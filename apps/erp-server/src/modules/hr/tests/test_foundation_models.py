import pytest

from modules.hr.models import Person


@pytest.mark.django_db
def test_person_employee_no_is_unique():
    person = Person.objects.create(employee_no="E-001", name="张三", status="ACTIVE")
    assert Person.objects.get(employee_no="E-001") == person
