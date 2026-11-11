"""公司级组织服务，不允许按旧部门外键推断职位公司。"""

from datetime import date
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.audit import services as audit
from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import AuthorizationBinding, RoleProfile
from modules.organization import services, types
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db


@pytest.fixture
def roster(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="company-resources")
    for operation in (
        "view_companies",
        "create_company",
        "view_departments",
        "create_department",
        "edit_department",
        "reparent_department",
        "set_department_status",
        "view_positions",
        "create_position",
        "edit_position",
        "set_position_status",
    ):
        grant_operation(person, "organization." + operation)
    company = services.save_company(actor, types.CompanyCommand("重庆沐晨人工智能科技有限公司"))
    return SimpleNamespace(actor=actor, person=person, company=company)


def department(r, name="数据部", parent=None, **kwargs):
    entry = getattr(services, "save_department", None)
    assert callable(entry), "缺少公司部门公开服务"
    return entry(
        r.actor,
        types.DepartmentCommand(
            name=name,
            company_id=r.company.pk,
            parent_id=r.company.pk if parent is None else parent.pk,
            **kwargs,
        ),
    )


def position(r, name="工程师", **kwargs):
    entry = getattr(services, "save_position", None)
    assert callable(entry), "缺少公司职位公开服务"
    return entry(r.actor, types.PositionCommand(name=name, company_id=r.company.pk, **kwargs))


def expect_error(code, call):
    with pytest.raises(HttpError) as error:
        call()
    assert error.value.status_code == code


def test_department_uses_explicit_company_root_and_preserves_code(roster):
    r = roster
    root = department(r)
    child = department(r, name="标注组", parent=root)
    assert (child.company_id, child.parent_id, child.version) == (r.company.pk, root.pk, 0)
    code = child.organization_code
    saved = services.save_department(
        r.actor,
        types.DepartmentCommand(
            name="质检组",
            company_id=r.company.pk,
            parent_id=root.pk,
            expected_version=0,
        ),
        child.pk,
    )
    assert (saved.organization_name, saved.version, saved.organization_code) == ("质检组", 1, code)
    log = BusinessOperation.objects.filter(action="department.updated", object_id=child.pk).get()
    assert log.after["company_id"] == r.company.pk and log.after["version"] == 1


def test_position_created_without_department_and_name_is_not_identity(roster):
    r = roster
    first, second = position(r), position(r)
    assert first.pk != second.pk
    assert (first.company_id, first.organization_id, first.version) == (r.company.pk, None, 0)
    assert second.position_code != first.position_code
    saved = services.save_position(
        r.actor,
        types.PositionCommand(
            name="标注专员",
            company_id=r.company.pk,
            expected_version=0,
        ),
        first.pk,
    )
    assert saved.position_code == first.position_code and saved.version == 1
    assert (
        BusinessOperation.objects.get(action="position.updated", object_id=first.pk).after[
            "company_id"
        ]
        == r.company.pk
    )


@pytest.mark.parametrize("kind", ["department", "position"])
def test_resource_missing_stale_and_boolean_versions_are_rejected(roster, kind):
    r = roster
    resource = department(r) if kind == "department" else position(r)
    save = services.save_department if kind == "department" else services.save_position
    command = types.DepartmentCommand if kind == "department" else types.PositionCommand
    fields = dict(name="新名称", company_id=r.company.pk)
    if kind == "department":
        fields["parent_id"] = r.company.pk
    for version, code in [(None, 422), (True, 422), (-1, 422), (3, 409)]:
        expect_error(
            code,
            lambda version=version: save(
                r.actor, command(**fields, expected_version=version), resource.pk
            ),
        )
    resource.refresh_from_db()
    assert resource.version == 0


@pytest.mark.parametrize("kind", ["department", "position"])
def test_noop_does_not_write_version_or_audit(roster, kind):
    r = roster
    resource = department(r) if kind == "department" else position(r)
    before = BusinessOperation.objects.count()
    command = (
        types.DepartmentCommand(
            name="数据部", company_id=r.company.pk, parent_id=r.company.pk, expected_version=0
        )
        if kind == "department"
        else types.PositionCommand(name="工程师", company_id=r.company.pk, expected_version=0)
    )
    save = services.save_department if kind == "department" else services.save_position
    assert save(r.actor, command, resource.pk).version == 0
    assert BusinessOperation.objects.count() == before


def test_department_cycle_and_invalid_parent_fail_without_partial_update(roster):
    r = roster
    root, child = department(r), None
    child = department(r, name="子部门", parent=root)
    for parent in [root, child, r.person.organization]:
        expect_error(
            422 if parent == r.person.organization else 409,
            lambda parent=parent: services.save_department(
                r.actor,
                types.DepartmentCommand(
                    name="新名称", company_id=r.company.pk, parent_id=parent.pk, expected_version=0
                ),
                root.pk,
            ),
        )
    root.refresh_from_db()
    assert root.parent_id == r.company.pk and root.organization_name == "数据部"


def test_preexisting_ancestor_cycle_is_detected_not_looped(roster):
    r = roster
    first, second, target = department(r, "甲"), department(r, "乙"), department(r, "丙")
    Organization.objects.filter(pk=first.pk).update(parent=second)
    Organization.objects.filter(pk=second.pk).update(parent=first)
    expect_error(
        409,
        lambda: services.save_department(
            r.actor,
            types.DepartmentCommand(
                name="丙",
                company_id=r.company.pk,
                parent_id=first.pk,
                expected_version=0,
            ),
            target.pk,
        ),
    )


@pytest.mark.parametrize("kind", ["department", "position"])
def test_no_company_guessing_for_existing_unmapped_resources(roster, kind):
    r = roster
    resource = (
        r.person.organization
        if kind == "department"
        else Position.objects.create(
            position_code="unmapped", position_name="旧职位", organization=r.person.organization
        )
    )
    command = (
        types.DepartmentCommand(
            name="旧部门", company_id=r.company.pk, parent_id=r.company.pk, expected_version=0
        )
        if kind == "department"
        else types.PositionCommand(name="旧职位", company_id=r.company.pk, expected_version=0)
    )
    save = services.save_department if kind == "department" else services.save_position
    expect_error(409, lambda: save(r.actor, command, resource.pk))
    resource.refresh_from_db()
    assert resource.company_id is None and resource.version == 0


@pytest.mark.parametrize("kind", ["department", "position"])
def test_bad_company_types_or_disabled_company_rejected(roster, kind):
    r = roster
    resource = department(r)
    save = services.save_department if kind == "department" else services.save_position
    command = types.DepartmentCommand if kind == "department" else types.PositionCommand
    fields = {"parent_id": r.company.pk} if kind == "department" else {}
    for company_id in [resource.pk, True]:
        expect_error(
            422,
            lambda company_id=company_id: save(
                r.actor, command(name="错误", company_id=company_id, **fields)
            ),
        )
    Organization.objects.filter(pk=r.company.pk).update(status="INACTIVE")
    expect_error(
        422, lambda: save(r.actor, command(name="错误", company_id=r.company.pk, **fields))
    )


def test_another_company_is_not_supported(roster):
    r = roster
    Organization.objects.create(
        organization_code="other", organization_name="异常第二家公司", organization_type="COMPANY"
    )
    expect_error(409, lambda: department(r))
    expect_error(409, lambda: position(r))


def test_department_stop_does_not_treat_company_position_as_department_dependency(roster):
    r = roster
    dep = department(r)
    role = position(r)
    saved = services.save_department(
        r.actor,
        types.DepartmentCommand(
            name="数据部",
            company_id=r.company.pk,
            parent_id=r.company.pk,
            status="INACTIVE",
            expected_version=0,
        ),
        dep.pk,
    )
    assert saved.status == "INACTIVE"
    role.refresh_from_db()
    assert role.status == "ACTIVE"


@pytest.mark.parametrize(
    "dependency", ["child", "person", "assignment", "binding", "unmapped_position"]
)
def test_department_deactivation_preserves_dependencies(roster, dependency):
    r = roster
    dep = department(r)
    if dependency == "child":
        department(r, name="子部门", parent=dep)
    elif dependency == "person":
        Person.objects.create(
            employee_no="D-P", name="在职人员", organization=dep, company=r.company
        )
    elif dependency == "assignment":
        worker = Person.objects.create(employee_no="D-A", name="任职依赖", status="INACTIVE")
        EmploymentAssignment.objects.create(
            person=worker, organization=dep, company=r.company, effective_from=date(2026, 1, 1)
        )
    elif dependency == "binding":
        from django.contrib.auth.models import Group

        role = RoleProfile.objects.create(group=Group.objects.create(name="dept-role"))
        AuthorizationBinding.objects.create(role=role, target_type="department", department=dep)
    else:
        Position.objects.create(
            position_code="unknown-company", position_name="未回填职位", organization=dep
        )
    before = [
        list(model.objects.order_by("pk").values())
        for model in (Person, EmploymentAssignment, AuthorizationBinding)
    ]
    saved = services.save_department(
        r.actor,
        types.DepartmentCommand(
            name="数据部",
            company_id=r.company.pk,
            parent_id=r.company.pk,
            status="INACTIVE",
            expected_version=0,
        ),
        dep.pk,
    )
    assert saved.status == "INACTIVE"
    assert before == [
        list(model.objects.order_by("pk").values())
        for model in (Person, EmploymentAssignment, AuthorizationBinding)
    ]


@pytest.mark.parametrize("dependency", ["person", "assignment", "binding"])
def test_position_deactivation_preserves_dependencies(roster, dependency):
    r = roster
    dep, role = department(r), position(r)
    if dependency == "person":
        Person.objects.create(employee_no="P-P", name="在职人员", position=role, company=r.company)
    elif dependency == "assignment":
        worker = Person.objects.create(employee_no="P-A", name="任职依赖", status="INACTIVE")
        EmploymentAssignment.objects.create(
            person=worker,
            organization=dep,
            position=role,
            company=r.company,
            effective_from=date(2026, 1, 1),
        )
    else:
        from django.contrib.auth.models import Group

        profile = RoleProfile.objects.create(group=Group.objects.create(name="position-role"))
        AuthorizationBinding.objects.create(role=profile, target_type="position", position=role)
    before = [
        list(model.objects.order_by("pk").values())
        for model in (Person, EmploymentAssignment, AuthorizationBinding)
    ]
    saved = services.save_position(
        r.actor,
        types.PositionCommand(
            name="工程师", company_id=r.company.pk, status="INACTIVE", expected_version=0
        ),
        role.pk,
    )
    assert saved.status == "INACTIVE"
    assert before == [
        list(model.objects.order_by("pk").values())
        for model in (Person, EmploymentAssignment, AuthorizationBinding)
    ]


@pytest.mark.parametrize("kind", ["department", "position"])
def test_mixed_update_checks_all_permissions_before_writing(roster, kind):
    r = roster
    resource = department(r) if kind == "department" else position(r)
    r.person.permissionscope_set.filter(permission__codename=f"set_{kind}_status").delete()
    command = (
        types.DepartmentCommand(
            name="修改",
            company_id=r.company.pk,
            parent_id=r.company.pk,
            status="INACTIVE",
            expected_version=0,
        )
        if kind == "department"
        else types.PositionCommand(
            name="修改", company_id=r.company.pk, status="INACTIVE", expected_version=0
        )
    )
    save = services.save_department if kind == "department" else services.save_position
    with pytest.raises(PermissionDenied):
        save(r.actor, command, resource.pk)
    resource.refresh_from_db()
    assert resource.version == 0 and resource.status == "ACTIVE"


def test_department_move_does_not_move_people_positions_or_history(roster):
    r = roster
    dep, target, role = department(r), department(r, "运维"), position(r)
    worker = Person.objects.create(
        employee_no="stay", name="不调动", company=r.company, organization=dep, position=role
    )
    assignment = EmploymentAssignment.objects.create(
        person=worker,
        company=r.company,
        organization=dep,
        position=role,
        effective_from=date(2026, 1, 1),
        position_name_snapshot="当时工程师",
    )
    services.save_department(
        r.actor,
        types.DepartmentCommand(
            name="数据部",
            company_id=r.company.pk,
            parent_id=target.pk,
            expected_version=0,
        ),
        dep.pk,
    )
    services.save_position(
        r.actor,
        types.PositionCommand(name="新职位名称", company_id=r.company.pk, expected_version=0),
        role.pk,
    )
    worker.refresh_from_db()
    assignment.refresh_from_db()
    assert worker.organization_id == dep.pk and worker.position_id == role.pk
    assert assignment.position_name_snapshot == "当时工程师"
    assert EmploymentAssignment.objects.filter(person=worker).count() == 1


@pytest.mark.parametrize("kind", ["department", "position"])
def test_audit_failure_rolls_back_creation(roster, monkeypatch, kind):
    r = roster
    before = (Organization.objects.count(), Position.objects.count())

    def broken_audit(**kwargs):
        raise RuntimeError("审计写入失败")

    monkeypatch.setattr(audit, "record_business_operation", broken_audit)
    with pytest.raises(RuntimeError):
        department(r) if kind == "department" else position(r)
    assert (Organization.objects.count(), Position.objects.count()) == before


@pytest.mark.parametrize("kind", ["department", "position"])
def test_new_resource_services_reject_legacy_mode_and_revoked_permissions(roster, kind):
    from modules.iam.models import BusinessPermissionCutover

    r = roster
    r.person.permissionscope_set.filter(permission__codename=f"create_{kind}").delete()
    with pytest.raises(PermissionDenied):
        department(r) if kind == "department" else position(r)
    grant_operation(r.person, f"organization.create_{kind}")
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    with pytest.raises(PermissionDenied):
        department(r) if kind == "department" else position(r)


@pytest.mark.parametrize("kind", ["department", "position"])
def test_creation_rejects_update_version_and_dict_commands(roster, kind):
    r = roster
    save = services.save_department if kind == "department" else services.save_position
    expect_error(422, lambda: save(r.actor, {"name": "不能绕过类型", "company_id": r.company.pk}))
    expect_error(
        422,
        lambda: (
            department(r, expected_version=0)
            if kind == "department"
            else position(r, expected_version=0)
        ),
    )


def test_reparent_permission_is_independent_of_edit_permission(roster):
    r = roster
    dep, target = department(r), department(r, "目标")
    r.person.permissionscope_set.filter(permission__codename="reparent_department").delete()
    with pytest.raises(PermissionDenied):
        services.save_department(
            r.actor,
            types.DepartmentCommand(
                name="新名称",
                company_id=r.company.pk,
                parent_id=target.pk,
                expected_version=0,
            ),
            dep.pk,
        )
    dep.refresh_from_db()
    assert dep.parent_id == r.company.pk and dep.organization_name == "数据部" and dep.version == 0


def test_unused_company_position_can_be_disabled_and_reactivated(roster):
    r = roster
    role = position(r)
    code = role.position_code
    services.save_position(
        r.actor,
        types.PositionCommand(
            name="工程师",
            company_id=r.company.pk,
            status="INACTIVE",
            expected_version=0,
        ),
        role.pk,
    )
    saved = services.save_position(
        r.actor,
        types.PositionCommand(
            name="工程师",
            company_id=r.company.pk,
            status="ACTIVE",
            expected_version=1,
        ),
        role.pk,
    )
    assert (saved.status, saved.version, saved.position_code) == ("ACTIVE", 2, code)
    assert (
        BusinessOperation.objects.filter(action="position.updated", object_id=role.pk).count() == 2
    )
