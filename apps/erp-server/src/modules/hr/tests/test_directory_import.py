import pytest

from modules.hr.models import Person
from modules.hr.services import import_directory_people
from modules.iam.models import LoginGrant


@pytest.mark.django_db
def test_directory_import_upserts_by_employee_no_and_keeps_absent_people():
    current = Person.objects.create(employee_no="E-1", name="旧名", status="INACTIVE")
    current.employment_status = "LEAVING"
    current.save(update_fields=["employment_status"])
    absent = Person.objects.create(employee_no="E-2", name="不在快照", status="ACTIVE")

    result = import_directory_people(
        [
            {"employee_no": "E-1", "name": "新名", "status": "ACTIVE"},
            {"employee_no": "  ", "name": "无工号", "status": "ACTIVE"},
            {"employee_no": "E-3", "name": "新增", "status": "INACTIVE"},
            {"employee_no": "E-4", "name": "", "status": "ACTIVE"},
        ]
    )

    current.refresh_from_db()
    absent.refresh_from_db()
    created = Person.objects.get(employee_no="E-3")
    assert (current.name, current.status, current.person_type) == ("新名", "ACTIVE", "INTERNAL")
    assert current.employment_status == "LEAVING"
    assert (absent.name, absent.status) == ("不在快照", "ACTIVE")
    assert (created.name, created.status, created.person_type) == ("新增", "INACTIVE", "INTERNAL")
    assert result == {
        "created": 1,
        "updated": 1,
        "unchanged": 0,
        "skipped_without_employee_no": 1,
        "skipped_invalid": 1,
    }
    assert not LoginGrant.objects.exists()


@pytest.mark.django_db
def test_directory_import_is_unchanged_when_snapshot_matches():
    Person.objects.create(employee_no="E-1", name="张三", status="ACTIVE")
    result = import_directory_people([{"employee_no": "E-1", "name": "张三", "status": "ACTIVE"}])
    assert result["unchanged"] == 1
    assert result["updated"] == 0


@pytest.mark.django_db
def test_duplicate_employee_no_writes_nothing():
    Person.objects.create(employee_no="KEEP", name="原有", status="ACTIVE")
    with pytest.raises(ValueError, match="identity_duplicate"):
        import_directory_people(
            [
                {"employee_no": "E-1", "name": "甲", "status": "ACTIVE"},
                {"employee_no": "E-1", "name": "乙", "status": "ACTIVE"},
            ]
        )
    assert list(Person.objects.values_list("employee_no", flat=True)) == ["KEEP"]
    assert not Person.objects.filter(employee_no="E-1").exists()
