from datetime import date
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from ninja.errors import HttpError
from tests.granular_helpers import activate_granular_permissions

from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, Person
from modules.hr.services import (
    assignment_history,
    change_primary_assignment,
    preview_assignment,
    save_person,
)
from modules.hr.types import AssignmentCommand
from modules.organization.models import Organization, Position


@pytest.fixture
def setup_assignment(db):
    activate_granular_permissions()
    actor = get_user_model().objects.create_superuser(username="hr-admin", password="unused")
    company = Organization.objects.create(
        organization_code="C", organization_name="公司", organization_type="COMPANY"
    )
    dept = Organization.objects.create(
        organization_code="D1", organization_name="研发", company=company, parent=company
    )
    other = Organization.objects.create(
        organization_code="D2", organization_name="交付", company=company, parent=company
    )
    position = Position.objects.create(position_code="P1", position_name="工程师", company=company)
    other_position = Position.objects.create(
        position_code="P2", position_name="项目经理", company=company
    )
    person = Person.objects.create(employee_no="E1", name="张三", company=company)
    return actor, dept, other, position, other_position, person


def change(actor, person_id, department_id, position_id, manager_id, reason):
    person = Person.objects.get(pk=person_id)
    command = AssignmentCommand(
        person.company_id,
        department_id,
        position_id,
        manager_id,
        person.assignment_version,
        str(uuid4()),
        reason,
    )
    token = preview_assignment(actor, person_id, command)["preview_token"]
    return change_primary_assignment(actor, person_id, command, preview_token=token)


def test_assignment_change_records_history_and_audit(setup_assignment):
    actor, dept, other, position, other_position, person = setup_assignment
    first = change(actor, person.pk, dept.pk, position.pk, None, "首次任职")
    second = change(actor, person.pk, other.pk, other_position.pk, None, "部门调整")
    first.refresh_from_db()
    person.refresh_from_db()
    assert first.status == "CLOSED"
    assert first.effective_to == date.today()
    assert second.status == "ACTIVE"
    assert second.changed_by_id == actor.pk
    assert second.change_reason == "部门调整"
    assert (person.organization_id, person.position_id) == (other.pk, other_position.pk)
    assert [row["change_reason"] for row in assignment_history(actor, person.pk)["items"]] == [
        "部门调整",
        "首次任职",
    ]
    assert (
        BusinessOperation.objects.filter(action="assignment.changed", object_id=person.pk).count()
        == 2
    )


def test_assignment_rejects_inactive_position_and_self_manager(setup_assignment):
    actor, dept, _, _, other_position, person = setup_assignment
    other_position.status = "INACTIVE"
    other_position.save(update_fields=["status"])
    with pytest.raises(HttpError):
        change(actor, person.pk, dept.pk, other_position.pk, None, "错配")
    with pytest.raises(HttpError):
        change(actor, person.pk, dept.pk, None, person.pk, "自己")
    assert not EmploymentAssignment.objects.exists()


def test_assignment_requires_permission(setup_assignment):
    _, dept, _, position, _, person = setup_assignment
    actor = get_user_model().objects.create_user(username="ordinary", password="unused")
    with pytest.raises(PermissionDenied):
        change(actor, person.pk, dept.pk, position.pk, None, "未授权")


def test_database_rejects_two_current_primary_assignments(setup_assignment):
    _, dept, _, position, _, person = setup_assignment
    EmploymentAssignment.objects.create(
        person=person, organization=dept, position=position, effective_from=date.today()
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        EmploymentAssignment.objects.create(
            person=person, organization=dept, position=position, effective_from=date.today()
        )


def test_people_editor_cannot_inactivate_person_with_current_assignment(setup_assignment):
    actor, dept, _, position, _, person = setup_assignment
    change(actor, person.pk, dept.pk, position.pk, None, "首次任职")
    with pytest.raises(HttpError, match="任职"):
        save_person(
            actor,
            {"employee_no": "E1", "name": "张三", "status": "INACTIVE"},
            person_id=person.pk,
        )
    person.refresh_from_db()
    assert person.status == "ACTIVE"
