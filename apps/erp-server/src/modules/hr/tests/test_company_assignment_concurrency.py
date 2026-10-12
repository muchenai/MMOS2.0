"""独立 PostgreSQL 连接验证版本、幂等和主管环，不模拟事务锁。"""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import close_old_connections, connections
from ninja.errors import HttpError
from tests.granular_helpers import activate_granular_permissions

from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, Person, PersonnelChange
from modules.hr.services import change_primary_assignment, preview_assignment
from modules.hr.types import AssignmentCommand
from modules.iam.models import User
from modules.organization.services import save_company, save_department, save_position
from modules.organization.types import CompanyCommand, DepartmentCommand, PositionCommand

pytestmark = pytest.mark.django_db(transaction=True)


def setup():
    activate_granular_permissions()
    actor = User.objects.create(username="assignment-concurrent", is_superuser=True)
    company = save_company(actor, CompanyCommand("公司"))
    department = save_department(actor, DepartmentCommand("部门", company.pk, company.pk))
    position = save_position(actor, PositionCommand("职位", company.pk))
    person = Person.objects.create(employee_no="thread-1", name="甲", company=company)
    return actor, company, department, position, person


def pair(actor, items):
    barrier = Barrier(2)
    previews = [
        (person_id, command, preview_assignment(actor, person_id, command)["preview_token"])
        for person_id, command in items
    ]

    def run(item):
        close_old_connections()
        try:
            operator = User.objects.get(pk=actor.pk)
            barrier.wait(timeout=10)
            try:
                assignment = change_primary_assignment(
                    operator, item[0], item[1], preview_token=item[2]
                )
                return 200, assignment.pk
            except HttpError as error:
                return error.status_code, None
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(run, previews))


@pytest.mark.parametrize("same_request", [False, True])
def test_concurrent_assignment_only_writes_one_result(same_request):
    actor, company, department, position, person = setup()
    commands = [
        AssignmentCommand(company.pk, department.pk, position.pk, None, 0, key, "任职")
        for key in ["same", "same" if same_request else "other"]
    ]
    results = pair(actor, [(person.pk, command) for command in commands])
    assert sorted(row[0] for row in results) == ([200, 200] if same_request else [200, 409])
    if same_request:
        assert results[0][1] == results[1][1]
    person.refresh_from_db()
    assert person.assignment_version == 1
    assert EmploymentAssignment.objects.filter(person=person).count() == 1
    assert PersonnelChange.objects.filter(person=person).count() == 1
    assert (
        BusinessOperation.objects.filter(action="assignment.changed", object_id=person.pk).count()
        == 1
    )


def test_concurrent_mutual_managers_cannot_form_cycle():
    actor, company, department, position, person = setup()
    other = Person.objects.create(employee_no="thread-2", name="乙", company=company)
    # 先建立合法主任职，以便两个命令仅改变主管，而不是修补无事实的投影。
    for employee in [person, other]:
        command = AssignmentCommand(
            company.pk, department.pk, position.pk, None, 0, "initial", "任职"
        )
        change_primary_assignment(
            actor,
            employee.pk,
            command,
            preview_token=preview_assignment(actor, employee.pk, command)["preview_token"],
        )
    results = pair(
        actor,
        [
            (
                person.pk,
                AssignmentCommand(
                    company.pk, department.pk, position.pk, other.pk, 1, "move", "调整"
                ),
            ),
            (
                other.pk,
                AssignmentCommand(
                    company.pk, department.pk, position.pk, person.pk, 1, "move", "调整"
                ),
            ),
        ],
    )
    assert sorted(row[0] for row in results) == [200, 422]
    person.refresh_from_db()
    other.refresh_from_db()
    assert not (person.manager_id == other.pk and other.manager_id == person.pk)
    assert (
        EmploymentAssignment.objects.filter(status="ACTIVE", effective_to__isnull=True).count() == 2
    )
