import importlib
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.db import connection

from modules.hr.models import Person
from modules.iam.models import (
    AuthorizationBinding,
    BusinessPermissionCutover,
    PermissionScope,
    RoleProfile,
    User,
)
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db

MIGRATION = importlib.import_module("modules.iam.migrations.0048_fresh_install_granular")


def run_migration():
    MIGRATION.fresh_install_granular(apps, SimpleNamespace(connection=connection))
    return BusinessPermissionCutover.objects.filter(pk=1).values_list("mode", "mapping").first()


def start_legacy():
    BusinessPermissionCutover.objects.update_or_create(
        pk=1, defaults={"mode": "LEGACY", "mapping": {}}
    )


def department(code):
    return Organization.objects.create(organization_code=code, organization_name="部门")


def add_user():
    User.objects.create(username="existing-user")


def add_group_permission():
    group = Group.objects.create(name="旧权限组")
    group.permissions.add(Permission.objects.get(codename="view_permission_management"))


def add_binding():
    role = RoleProfile.objects.create(group=Group.objects.create(name="旧角色"))
    AuthorizationBinding.objects.create(
        role=role, target_type="department", department=department("fresh-b"), reason="旧授权"
    )


def add_scope():
    person = Person.objects.create(
        employee_no="FRESH-1", name="人员", organization=department("fresh-s")
    )
    PermissionScope.objects.create(
        person=person,
        permission=Permission.objects.get(codename="view_permission_management"),
        scope="all",
    )


def test_pristine_legacy_database_becomes_granular():
    start_legacy()
    assert run_migration() == ("GRANULAR", {"origin": "fresh_install"})


@pytest.mark.parametrize("source", [add_user, add_group_permission, add_binding, add_scope])
def test_database_with_anything_to_convert_keeps_legacy(source):
    start_legacy()
    source()
    assert run_migration() == ("LEGACY", {})


def test_granular_or_missing_row_is_left_untouched():
    BusinessPermissionCutover.objects.update_or_create(
        pk=1, defaults={"mode": "GRANULAR", "mapping": {"kept": True}}
    )
    assert run_migration() == ("GRANULAR", {"kept": True})
    BusinessPermissionCutover.objects.filter(pk=1).delete()
    assert run_migration() is None
