from importlib import import_module

import pytest
from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.db.migrations.loader import MigrationLoader
from django.utils import timezone
from tests.granular_helpers import attach_company_fixture

from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import (
    AuthorizationBinding,
    AuthorizationRevision,
    FeishuIdentity,
    LoginGrant,
    PermissionScope,
    RoleProfile,
    User,
    UserPersonLink,
)
from modules.iam.services import project_has_permission, project_permission_scope
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


def test_repair_pm_scope_keeps_only_own_projects_and_preserves_explicit_grants(settings):
    settings.FEISHU_CLIENT_ID = "scope-repair"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    admin = User.objects.create(username="scope-admin", is_superuser=True)
    pm_department = Organization.objects.create(
        organization_code="scope-pm", organization_name="项目部"
    )
    pmo_department = Organization.objects.create(
        organization_code="scope-pmo", organization_name="PMO"
    )
    users = []
    people = []
    for number, department in (
        ("PM-ONE", pm_department),
        ("PM-TWO", pm_department),
        ("PMO-ONE", pmo_department),
    ):
        user = User.objects.create(username=number)
        person = Person.objects.create(employee_no=number, name=number, organization=department)
        EmploymentAssignment.objects.create(
            person=person, organization=department, effective_from=timezone.localdate()
        )
        attach_company_fixture(person)
        LoginGrant.objects.create(
            user=user, tenant_key="tenant", employee_no=number, display_name=number
        )
        FeishuIdentity.objects.create(
            user=user,
            app_id="scope-repair",
            tenant_key="tenant",
            employee_no=number,
            open_id=number,
        )
        UserPersonLink.objects.create(user=user, person=person, created_by=admin)
        users.append(user)
        people.append(person)

    view = Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    change = Permission.objects.get(content_type__app_label="annotation", codename="change_project")
    manage = Permission.objects.get(
        content_type__app_label="annotation", codename="manage_all_projects"
    )
    pm_role = RoleProfile.objects.create(group=Group.objects.create(name="PM"))
    pm_role.permissions.set([view, change, manage])
    pm_role.group.permissions.add(manage)
    users[0].groups.add(pm_role.group)
    pm_binding = AuthorizationBinding.objects.create(
        role=pm_role,
        target_type="department",
        department=pm_department,
        include_descendants=True,
        reason="项目经理授权",
    )
    for permission, scope in ((view, "self"), (change, "self"), (manage, "all")):
        PermissionScope.objects.create(binding=pm_binding, permission=permission, scope=scope)

    pmo_role = RoleProfile.objects.create(group=Group.objects.create(name="PMO"))
    pmo_role.permissions.add(manage)
    pmo_binding = AuthorizationBinding.objects.create(
        role=pmo_role,
        target_type="department",
        department=pmo_department,
        reason="PMO授权",
    )
    PermissionScope.objects.create(binding=pmo_binding, permission=manage, scope="all")
    PermissionScope.objects.create(person=people[1], permission=manage, scope="all")
    revision, _ = AuthorizationRevision.objects.update_or_create(pk=1, defaults={"version": 7})

    assert project_permission_scope(users[0], "annotation.view_project") == "all"
    assert project_has_permission(
        users[0], "annotation.change_project", owner_person_id=people[1].pk
    )

    repair = import_module("modules.iam.migrations.0008_repair_pm_project_scope").repair_pm_scope
    repair(apps, None)

    assert project_permission_scope(users[0], "annotation.view_project") == "self"
    assert project_permission_scope(users[0], "annotation.change_project") == "self"
    assert not project_has_permission(users[0], "annotation.manage_all_projects")
    assert project_has_permission(users[0], "annotation.view_project", owner_person_id=people[0].pk)
    assert not project_has_permission(
        users[0], "annotation.view_project", owner_person_id=people[1].pk
    )
    assert not project_has_permission(
        users[0], "annotation.change_project", owner_person_id=people[1].pk
    )
    assert project_permission_scope(users[1], "annotation.view_project") == "all"
    assert project_has_permission(users[1], "annotation.manage_all_projects")
    assert project_permission_scope(users[2], "annotation.view_project") == "all"
    assert project_has_permission(users[2], "annotation.manage_all_projects")
    assert not pm_role.permissions.filter(pk=manage.pk).exists()
    assert not pm_role.group.permissions.filter(pk=manage.pk).exists()
    assert not pm_binding.scopes.filter(permission=manage).exists()
    assert pm_binding.scopes.filter(permission=view, scope="self").exists()
    assert pm_binding.scopes.filter(permission=change, scope="self").exists()
    assert revision.version + 1 == AuthorizationRevision.objects.get(pk=1).version

    repair(apps, None)
    assert revision.version + 1 == AuthorizationRevision.objects.get(pk=1).version


def test_unapplied_databases_use_replacement_that_keeps_person_target_bindings():
    loader = MigrationLoader(None)
    assert ("iam", "0008_safe_pm_project_scope") in loader.graph.nodes
    assert ("iam", "0008_repair_pm_project_scope") not in loader.graph.nodes

    department = Organization.objects.create(
        organization_code="scope-targets", organization_name="项目部"
    )
    person = Person.objects.create(
        employee_no="PERSON-GRANT", name="指定人员", organization=department
    )
    manage = Permission.objects.get(
        content_type__app_label="annotation", codename="manage_all_projects"
    )
    role = RoleProfile.objects.create(group=Group.objects.create(name="PM"))
    role.permissions.add(manage)
    department_binding = AuthorizationBinding.objects.create(
        role=role, target_type="department", department=department, reason="部门授权"
    )
    person_binding = AuthorizationBinding.objects.create(
        role=role, target_type="person", person=person, reason="指定人员授权"
    )
    PermissionScope.objects.create(binding=department_binding, permission=manage, scope="all")
    PermissionScope.objects.create(binding=person_binding, permission=manage, scope="all")

    safe_repair = import_module("modules.iam.migrations.0008_safe_pm_project_scope").repair_pm_scope
    safe_repair(apps, None)

    assert not department_binding.scopes.filter(permission=manage).exists()
    assert person_binding.scopes.filter(permission=manage, scope="all").exists()
    assert role.permissions.filter(pk=manage.pk).exists()
