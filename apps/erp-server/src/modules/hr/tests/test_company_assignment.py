"""公司任职事务；真实记录验证历史、幂等和投影，暂不接旧 HTTP。"""

from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.audit import services as audit
from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.models import EmploymentAssignment, Person, PersonnelChange
from modules.iam.models import BusinessPermissionCutover, User
from modules.organization import services as organization
from modules.organization.models import WorkLocation
from modules.organization.types import CompanyCommand, DepartmentCommand, PositionCommand

pytestmark = pytest.mark.django_db


@pytest.fixture
def roster(settings):
    activate_granular_permissions()
    actor = User.objects.create(username="assignment-admin", is_superuser=True)
    company = organization.save_company(actor, CompanyCommand("重庆沐晨人工智能科技有限公司"))
    first, second = [
        organization.save_department(actor, DepartmentCommand(name, company.pk, company.pk))
        for name in ["数据部", "质量部"]
    ]
    position = organization.save_position(actor, PositionCommand("标注专员", company.pk))
    person = Person.objects.create(employee_no="E-1", name="成员", company=company)
    manager = Person.objects.create(employee_no="E-2", name="主管", company=company)
    return SimpleNamespace(
        actor=actor,
        company=company,
        first=first,
        second=second,
        position=position,
        person=person,
        manager=manager,
    )


def command(r, **changes):
    assert callable(getattr(services, "change_primary_assignment", None)), "缺少公司任职事务服务"
    from modules.hr import types

    return replace(
        types.AssignmentCommand(
            company_id=r.company.pk,
            department_id=r.first.pk,
            position_id=r.position.pk,
            manager_id=r.manager.pk,
            expected_version=0,
            idempotency_key="assign-1",
            reason="初次任职",
        ),
        **changes,
    )


def change(r, **changes):
    data = command(r, **changes)
    return execute(r.actor, r.person.pk, data)


def execute(actor, person_id, data):
    # 重放不要求重新预览已经生效的旧版本，但生产服务必须再次校验即时写权限。
    receipt = PersonnelChange.objects.filter(
        person_id=person_id, idempotency_key=data.idempotency_key
    ).exists()
    token = "" if receipt else services.preview_assignment(actor, person_id, data)["preview_token"]
    return services.change_primary_assignment(actor, person_id, data, preview_token=token)


def error(code, call):
    with pytest.raises(HttpError) as caught:
        call()
    assert caught.value.status_code == code


def test_shared_company_position_can_move_between_departments(roster):
    r = roster
    first = change(r)
    second = change(r, department_id=r.second.pk, expected_version=1, idempotency_key="assign-2")
    r.person.refresh_from_db()
    first.refresh_from_db()
    assert (r.person.company_id, r.person.organization_id, r.person.position_id) == (
        r.company.pk,
        r.second.pk,
        r.position.pk,
    )
    assert r.person.employee_no == "E-1" and r.person.assignment_version == 2
    assert first.status == "CLOSED" and first.effective_to == second.effective_from
    assert second.status == "ACTIVE" and second.changed_by_id == r.actor.pk
    assert second.company_name_snapshot == "重庆沐晨人工智能科技有限公司"
    assert second.department_name_snapshot == "质量部"
    assert second.position_name_snapshot == "标注专员" and second.manager_name_snapshot == "主管"
    log = BusinessOperation.objects.filter(
        action="assignment.changed", object_id=r.person.pk
    ).last()
    assert log.after["company_id"] == r.company.pk and log.after["assignment_version"] == 2


def test_assignment_preserves_location_name_after_location_rename(roster):
    r = roster
    location = WorkLocation.objects.create(
        name="测试总部",
        code="LOC-HISTORY",
        status="IN_USE",
        validity_mode="ALWAYS_ENABLED",
        creation_key=uuid4(),
        created_by=r.actor,
    )
    r.person.work_location_ref = location
    r.person.save(update_fields=["work_location_ref"])
    first = change(r)
    location.name = "测试新总部"
    location.save(update_fields=["name"])
    second = change(r, department_id=r.second.pk, expected_version=1, idempotency_key="assign-2")

    first.refresh_from_db()
    assert first.work_location_id == second.work_location_id == location.pk
    assert first.work_location_name_snapshot == "测试总部"
    assert second.work_location_name_snapshot == "测试新总部"
    rows = services.assignment_history(r.actor, r.person.pk)["items"]
    assert [row["work_location_name_snapshot"] for row in rows] == ["测试新总部", "测试总部"]


def test_replay_returns_original_assignment_even_after_later_change(roster):
    r = roster
    first = change(r)
    second = change(r, department_id=r.second.pk, expected_version=1, idempotency_key="assign-2")
    replay = change(r)
    r.person.refresh_from_db()
    assert replay.pk == first.pk != second.pk
    assert r.person.organization_id == r.second.pk and r.person.assignment_version == 2
    assert EmploymentAssignment.objects.filter(person=r.person).count() == 2
    assert PersonnelChange.objects.filter(person=r.person).count() == 2
    assert (
        BusinessOperation.objects.filter(action="assignment.changed", object_id=r.person.pk).count()
        == 2
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"reason": "不同原因"},
        {"expected_version": 1},
        {"manager_id": None},
    ],
)
def test_same_key_different_payload_conflicts(roster, changes):
    r = roster
    first = change(r)
    error(409, lambda: change(r, **changes))
    assert EmploymentAssignment.objects.filter(person=r.person).count() == 1
    assert PersonnelChange.objects.get(person=r.person).assignment_id == first.pk


def test_noop_has_idempotent_receipt_without_new_assignment_or_version(roster):
    r = roster
    first = change(r)
    same = change(r, expected_version=1, idempotency_key="noop", reason="重复确认")
    assert same.pk == first.pk
    assert change(r, expected_version=1, idempotency_key="noop", reason="重复确认").pk == first.pk
    r.person.refresh_from_db()
    assert r.person.assignment_version == 1
    assert EmploymentAssignment.objects.filter(person=r.person).count() == 1
    assert (
        PersonnelChange.objects.get(person=r.person, idempotency_key="noop").status == "UNCHANGED"
    )
    assert (
        BusinessOperation.objects.filter(action="assignment.changed", object_id=r.person.pk).count()
        == 1
    )
    error(409, lambda: change(r, expected_version=1, idempotency_key="noop", reason="改原因"))


def test_stale_version_rejects_even_noop(roster):
    r = roster
    change(r)
    error(409, lambda: change(r, idempotency_key="stale"))
    assert PersonnelChange.objects.filter(person=r.person).count() == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"company_id": True},
        {"department_id": "1"},
        {"position_id": False},
        {"manager_id": 0},
        {"expected_version": True},
        {"expected_version": -1},
        {"idempotency_key": " "},
        {"idempotency_key": "a" * 129},
        {"reason": " "},
    ],
)
def test_command_rejects_coerced_ids_or_invalid_fields(roster, changes):
    error(422, lambda: change(roster, **changes))
    assert not EmploymentAssignment.objects.filter(person=roster.person).exists()


@pytest.mark.parametrize("kind", ["department", "position", "manager"])
def test_unconfirmed_or_wrong_company_resource_cannot_be_used(roster, kind):
    r = roster
    resource = {"department": r.first, "position": r.position, "manager": r.manager}[kind]
    resource.company = None
    resource.save(update_fields=["company"])
    error(422, lambda: change(r))
    assert not PersonnelChange.objects.filter(person=r.person).exists()


@pytest.mark.parametrize("kind", ["company", "department", "position", "manager"])
def test_inactive_resource_rejected_without_writes(roster, kind):
    r = roster
    resource = {
        "company": r.company,
        "department": r.first,
        "position": r.position,
        "manager": r.manager,
    }[kind]
    resource.status = "INACTIVE"
    resource.save(update_fields=["status"])
    error(422, lambda: change(r))
    assert not EmploymentAssignment.objects.filter(person=r.person).exists()


@pytest.mark.parametrize(
    "field,value",
    [
        ("status", "INACTIVE"),
        ("person_type", "EXTERNAL"),
        ("employment_status", "LEFT"),
        ("employment_status", "LEAVING"),
        ("company_id", None),
    ],
)
def test_person_must_have_confirmed_company_and_be_active_internal(roster, field, value):
    r = roster
    setattr(r.person, field, value)
    r.person.save()
    error(409, lambda: change(r))
    assert not PersonnelChange.objects.filter(person=r.person).exists()


def test_optional_position_and_manager_are_explicitly_clearable(roster):
    r = roster
    first = change(r)
    cleared = change(
        r, position_id=None, manager_id=None, expected_version=1, idempotency_key="clear"
    )
    r.person.refresh_from_db()
    assert first.pk != cleared.pk
    assert r.person.position_id is None and r.person.manager_id is None
    assert cleared.position_name_snapshot is None and cleared.manager_name_snapshot is None


@pytest.mark.parametrize("kind", ["self", "descendant", "dirty_cycle"])
def test_manager_cycle_rejected(roster, kind):
    r = roster
    if kind == "self":
        chosen = r.person
    else:
        chosen = r.manager
        chosen.manager = r.person if kind == "descendant" else chosen
        chosen.save(update_fields=["manager"])
    error(422, lambda: change(r, manager_id=chosen.pk))
    assert not EmploymentAssignment.objects.filter(person=r.person).exists()


def test_projection_conflict_does_not_get_repaired_silently(roster):
    r = roster
    first = change(r)
    r.person.refresh_from_db()
    r.person.organization = r.second
    r.person.save(update_fields=["organization"])
    error(409, lambda: change(r, expected_version=1, idempotency_key="conflict"))
    first.refresh_from_db()
    assert first.status == "ACTIVE" and first.organization_id == r.first.pk
    assert PersonnelChange.objects.filter(person=r.person).count() == 1


def test_old_history_unknown_names_stay_unknown(roster):
    r = roster
    r.person.organization, r.person.position, r.person.manager = r.first, r.position, r.manager
    r.person.save()
    old = EmploymentAssignment.objects.create(
        person=r.person,
        company=r.company,
        organization=r.first,
        position=r.position,
        manager=r.manager,
        effective_from=timezone.localdate() - timedelta(days=5),
    )
    change(r, department_id=r.second.pk)
    old.refresh_from_db()
    assert old.department_name_snapshot is None and old.position_name_snapshot is None


def test_names_at_write_are_not_replaced_by_later_current_names(roster):
    r = roster
    first = change(r)
    r.first.organization_name = "改名部门"
    r.first.save(update_fields=["organization_name"])
    r.position.position_name = "改名职位"
    r.position.save(update_fields=["position_name"])
    r.manager.name = "改名主管"
    r.manager.save(update_fields=["name"])
    change(r, department_id=r.second.pk, expected_version=1, idempotency_key="after-rename")
    first.refresh_from_db()
    assert (
        first.department_name_snapshot,
        first.position_name_snapshot,
        first.manager_name_snapshot,
    ) == ("数据部", "标注专员", "主管")


def test_local_business_date_and_same_day_sequence_are_preserved(roster, monkeypatch):
    r = roster
    today = timezone.localdate() + timedelta(days=2)
    monkeypatch.setattr(timezone, "localdate", lambda value=None: today)
    first = change(r)
    second = change(r, department_id=r.second.pk, expected_version=1, idempotency_key="same-day")
    first.refresh_from_db()
    assert first.effective_from == first.effective_to == second.effective_from == today
    assert second.pk > first.pk


def test_future_current_assignment_blocks_manual_change(roster):
    r = roster
    first = change(r)
    first.effective_from = timezone.localdate() + timedelta(days=1)
    first.save(update_fields=["effective_from"])
    error(409, lambda: change(r, expected_version=1, idempotency_key="future"))


def test_audit_failure_rolls_back_history_projection_version_and_receipt(roster, monkeypatch):
    r = roster
    first = change(r)

    def fail(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(audit, "record_business_operation", fail)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        change(r, department_id=r.second.pk, expected_version=1, idempotency_key="rollback")
    first.refresh_from_db()
    r.person.refresh_from_db()
    assert first.status == "ACTIVE" and first.effective_to is None
    assert r.person.organization_id == r.first.pk and r.person.assignment_version == 1
    assert EmploymentAssignment.objects.filter(person=r.person).count() == 1
    assert not PersonnelChange.objects.filter(person=r.person, idempotency_key="rollback").exists()


def test_legacy_mode_cannot_call_new_service(roster):
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    with pytest.raises(PermissionDenied):
        change(roster)


def test_replay_still_checks_live_permission_and_actor(roster, settings):
    r = roster
    actor, operator = create_ready_actor(settings, suffix="assignment-operator")
    permission = grant_operation(operator, "hr.change_primary_assignment")
    data = command(r)
    first = execute(actor, r.person.pk, data)
    permission.is_active = False
    permission.save(update_fields=["is_active"])
    with pytest.raises(PermissionDenied):
        services.change_primary_assignment(actor, r.person.pk, command(r))
    error(409, lambda: change(r))  # 另一操作人不能领取相同幂等结果
    assert first.pk == PersonnelChange.objects.get(person=r.person).assignment_id


def test_same_key_is_scoped_by_person_not_shared_across_roster(roster):
    r = roster
    first = change(r, manager_id=None)
    second = execute(r.actor, r.manager.pk, command(r, manager_id=None))
    assert first.pk != second.pk and PersonnelChange.objects.count() == 2


def test_non_superuser_cannot_change_own_assignment(roster, settings):
    r = roster
    actor, person = create_ready_actor(settings, suffix="self-change")
    grant_operation(person, "hr.change_primary_assignment")
    person.company = r.company
    person.save(update_fields=["company"])
    person.assignments.update(company=r.company)
    person.organization.company, person.organization.parent = r.company, r.company
    person.organization.save(update_fields=["company", "parent"])
    person.position.company = r.company
    person.position.save(update_fields=["company"])
    data = command(r, manager_id=None)
    with pytest.raises(PermissionDenied):
        services.change_primary_assignment(actor, person.pk, data)
    person.refresh_from_db()
    assert (
        person.assignment_version == 0
        and not PersonnelChange.objects.filter(person=person).exists()
    )


def test_dictionary_is_not_a_public_assignment_command(roster):
    r = roster
    error(422, lambda: services.change_primary_assignment(r.actor, r.person.pk, {}))


def test_department_must_be_connected_and_cannot_be_company_node(roster):
    r = roster
    error(422, lambda: change(r, department_id=r.company.pk))
    r.first.parent = None
    r.first.save(update_fields=["parent"])
    error(409, lambda: change(r))


def test_database_receipt_uniqueness_preserves_legacy_null_keys(roster):
    r = roster
    change(r)
    with pytest.raises(IntegrityError), transaction.atomic():
        PersonnelChange.objects.create(person=r.person, idempotency_key="assign-1")
    old = PersonnelChange.objects.create(details={"instance_code": "old"})
    other = PersonnelChange.objects.create(details={"instance_code": "other"})
    assert old.pk != other.pk


@pytest.mark.parametrize("kind", ["missing_version", "wrong_person"])
def test_corrupt_idempotent_receipt_fails_closed(roster, kind):
    r = roster
    assignment = change(r)
    if kind == "missing_version":
        PersonnelChange.objects.filter(person=r.person).update(result_version=None)
    else:
        assignment.person = r.manager
        assignment.save(update_fields=["person"])
        # 当前投影仍需一致，使用显式合法记录，而非以修补投影方式放过损坏结果。
        EmploymentAssignment.objects.create(
            person=r.person,
            company=r.company,
            organization=r.first,
            position=r.position,
            manager=r.manager,
            effective_from=timezone.localdate(),
        )
    error(409, lambda: change(r))


def test_assignment_does_not_reassign_project_roles_or_change_pm_data_scope(roster, settings):
    from modules.annotation import services as projects
    from modules.annotation.models import Customer, Project, ProjectRequirement

    r = roster
    actor, person = create_ready_actor(settings, suffix="project-pm")
    grant_operation(person, "annotation.view_project", scope="self")
    customer = Customer.objects.create(customer_code="assignment-customer", customer_name="客户")
    requirement = ProjectRequirement.objects.create(name="需求", customer=customer)
    owned = Project.objects.create(
        project_code="assignment-project",
        project_name="项目",
        customer=customer,
        pm=person,
        deputy_pm=r.manager,
        requirement=requirement,
        is_legacy=False,
    )
    owned.role_assignments.create(role="PA", person=person)
    owned.role_assignments.create(role="QA", person=person)
    Project.objects.create(
        project_code="assignment-other",
        project_name="他人项目",
        customer=customer,
        pm=r.person,
        requirement=requirement,
        is_legacy=False,
    )
    person.company = r.company
    person.save(update_fields=["company"])
    person.assignments.update(company=r.company)
    before = [row["project_id"] for row in projects.projects(actor)["items"]]
    execute(r.actor, person.pk, command(r, manager_id=None))
    after = [row["project_id"] for row in projects.projects(actor)["items"]]
    assert before == after == [owned.pk]
    owned.refresh_from_db()
    assert (
        owned.pm_id,
        list(owned.role_assignments.values_list("person_id", flat=True)),
        owned.deputy_pm_id,
    ) == (
        person.pk,
        [person.pk, person.pk],
        r.manager.pk,
    )


def test_confirmed_position_must_match_department_and_be_current(roster):
    r = roster
    p = organization.save_position_profile(
        r.actor,
        dict(
            name="新确认岗位",
            company_id=r.company.pk,
            department_id=r.first.pk,
            status="ACTIVE",
            validity_mode="ALWAYS_ENABLED",
            idempotency_key=uuid4(),
        ),
    )
    with pytest.raises(HttpError) as exc:
        services.preview_assignment(
            r.actor, r.person.pk, command(r, department_id=r.second.pk, position_id=p.pk)
        )
    assert exc.value.status_code == 422
    p.validity_mode = "ALWAYS_DISABLED"
    p.save(update_fields=["validity_mode"])
    with pytest.raises(HttpError) as exc:
        services.preview_assignment(r.actor, r.person.pk, command(r, position_id=p.pk))
    assert exc.value.status_code == 422
