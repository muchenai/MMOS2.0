from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import OperationalError, connection, connections, transaction

from modules.hr.models import Person
from modules.hr.services import import_directory_people, save_person
from modules.iam.models import User
from modules.iam.services import provision_access
from modules.organization.services import lock_structure_mutation

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("operation", ["person", "directory", "login_grant"])
def test_snapshot_writers_wait_for_authorization_guard(operation):
    actor = User.objects.create_superuser(username="snapshot-admin")

    def attempt():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '250ms'")
            if operation == "person":
                save_person(actor, {"employee_no": "GUARD-1", "name": "合成员工"})
            elif operation == "directory":
                import_directory_people(
                    [{"employee_no": "GUARD-1", "name": "合成员工", "status": "ACTIVE"}]
                )
            else:
                provision_access(
                    tenant_key="synthetic", employee_no="GUARD-1", display_name="合成员工"
                )
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool, transaction.atomic():
        lock_structure_mutation()
        future = pool.submit(attempt)
        with pytest.raises(OperationalError, match="lock timeout"):
            future.result(timeout=5)
    assert not Person.objects.filter(employee_no="GUARD-1").exists()
    assert User.objects.count() == 1
