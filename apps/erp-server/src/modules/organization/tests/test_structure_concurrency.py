from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from time import sleep

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections, transaction
from ninja.errors import HttpError
from tests.granular_helpers import activate_granular_permissions

from modules.hr.models import Person
from modules.hr.services import change_primary_assignment, preview_assignment
from modules.hr.types import AssignmentCommand
from modules.organization.models import Organization, Position
from modules.organization.services import save_department
from modules.organization.types import DepartmentCommand

pytestmark = pytest.mark.django_db(transaction=True)


def _blocked_by_structure_guard(operation):
    started = Event()

    def worker():
        close_old_connections()
        try:
            started.set()
            return operation()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(815174221)")
            future = pool.submit(worker)
            assert started.wait(3)
            sleep(0.3)
            assert not future.done(), "structure operation bypassed the serialization guard"
        return future.result(timeout=10)


def test_department_changes_wait_for_structure_guard():
    activate_granular_permissions()
    actor = get_user_model().objects.create_superuser(username="hr-structure", password="unused")
    company = Organization.objects.create(
        organization_code="C", organization_name="公司", organization_type="COMPANY"
    )
    _blocked_by_structure_guard(
        lambda: save_department(actor, DepartmentCommand("研发", company.pk, company.pk))
    )
    assert Organization.objects.filter(organization_name="研发").count() == 1


def test_assignment_changes_wait_for_structure_guard():
    activate_granular_permissions()
    actor = get_user_model().objects.create_superuser(username="hr-assignment", password="unused")
    company = Organization.objects.create(
        organization_code="C", organization_name="公司", organization_type="COMPANY"
    )
    organization = Organization.objects.create(
        organization_code="D1", organization_name="研发", company=company, parent=company
    )
    position = Position.objects.create(position_code="P1", position_name="工程师", company=company)
    person = Person.objects.create(employee_no="E1", name="张三", company=company)
    command = AssignmentCommand(
        company.pk, organization.pk, position.pk, None, 0, "initial", "首次任职"
    )
    token = preview_assignment(actor, person.pk, command)["preview_token"]
    _blocked_by_structure_guard(
        lambda: change_primary_assignment(actor, person.pk, command, preview_token=token)
    )
    person.refresh_from_db()
    assert person.organization_id == organization.pk


def test_simultaneous_parent_swaps_cannot_form_cycle():
    activate_granular_permissions()
    actor = get_user_model().objects.create_superuser(username="hr-tree", password="unused")
    company = Organization.objects.create(
        organization_code="C", organization_name="公司", organization_type="COMPANY"
    )
    first = Organization.objects.create(
        organization_code="A", organization_name="甲", company=company, parent=company
    )
    second = Organization.objects.create(
        organization_code="B", organization_name="乙", company=company, parent=company
    )
    barrier = Barrier(2)

    def move(department, parent):
        close_old_connections()
        try:
            barrier.wait(timeout=5)
            try:
                save_department(
                    actor,
                    DepartmentCommand(
                        department.organization_name, company.pk, parent.pk, expected_version=0
                    ),
                    department.pk,
                )
                return 200
            except HttpError as exc:
                return exc.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = [
            pool.submit(move, first, second),
            pool.submit(move, second, first),
        ]
        assert sorted(future.result(timeout=10) for future in outcomes) == [200, 409]
    first.refresh_from_db()
    second.refresh_from_db()
    assert not (first.parent_id == second.pk and second.parent_id == first.pk)
