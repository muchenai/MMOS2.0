from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from time import sleep

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections, transaction
from ninja.errors import HttpError

from modules.hr.models import Person
from modules.hr.services import change_primary_assignment
from modules.organization.models import Organization, Position
from modules.organization.services import save_organization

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
    actor = get_user_model().objects.create_superuser(username="hr-structure", password="unused")
    _blocked_by_structure_guard(lambda: save_organization(actor, {"organization_name": "研发"}))
    assert Organization.objects.filter(organization_name="研发").count() == 1


def test_assignment_changes_wait_for_structure_guard():
    actor = get_user_model().objects.create_superuser(username="hr-assignment", password="unused")
    organization = Organization.objects.create(organization_code="D1", organization_name="研发")
    position = Position.objects.create(
        position_code="P1", position_name="工程师", organization=organization
    )
    person = Person.objects.create(employee_no="E1", name="张三")
    _blocked_by_structure_guard(
        lambda: change_primary_assignment(
            actor, person.pk, organization.pk, position.pk, None, "首次任职"
        )
    )
    person.refresh_from_db()
    assert person.organization_id == organization.pk


def test_simultaneous_parent_swaps_cannot_form_cycle():
    actor = get_user_model().objects.create_superuser(username="hr-tree", password="unused")
    first = Organization.objects.create(organization_code="A", organization_name="甲")
    second = Organization.objects.create(organization_code="B", organization_name="乙")
    barrier = Barrier(2)

    def move(department, parent):
        close_old_connections()
        try:
            barrier.wait(timeout=5)
            try:
                save_organization(
                    actor,
                    {"organization_name": department.organization_name, "parent_id": parent.pk},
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
