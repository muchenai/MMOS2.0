"""Read-only list of grants that need a manual journal view before statement import moves."""

import json
from io import StringIO

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command

from modules.hr.models import Person
from modules.iam.models import (
    AuthorizationBinding,
    PermissionScope,
    RoleProfile,
    User,
)
from modules.iam.services import bank_import_journal_gaps

pytestmark = pytest.mark.django_db

IMPORT = "annotation.import_bank_statements"
POST = "annotation.post_bank_statements"
JOURNAL = "annotation.view_cash_journal"
SOURCE = "annotation.view_bank_sources"


def permission(value):
    app, codename = value.split(".")
    return Permission.objects.get(content_type__app_label=app, codename=codename)


def person(code):
    return Person.objects.create(employee_no=code, name="测试" + code)


def role_binding(name, codes, *, target, is_active=True):
    role = RoleProfile.objects.create(group=Group.objects.create(name=name))
    role.permissions.set([permission(c) for c in codes])
    binding = AuthorizationBinding.objects.create(
        role=role, target_type="person", person=target, reason="测试", is_active=is_active
    )
    for value in codes:
        PermissionScope.objects.create(binding=binding, permission=permission(value), scope="all")
    return role, binding


def counts():
    return tuple(
        model.objects.count()
        for model in (RoleProfile, AuthorizationBinding, PermissionScope, Group, User)
    )


def test_lists_only_grants_missing_the_journal_view_without_writing():
    target = person("gap-1")
    missing, binding = role_binding("缺日记账角色", (IMPORT, POST), target=target)
    role_binding("完整角色", (IMPORT, JOURNAL), target=target)
    role_binding("仅原件角色", (SOURCE,), target=target)
    role_binding("停用绑定角色", (IMPORT,), target=target, is_active=False)
    exception_person, covered_person = person("gap-2"), person("gap-3")
    PermissionScope.objects.create(
        person=exception_person, permission=permission(IMPORT), scope="all"
    )
    for value in (IMPORT, JOURNAL):
        PermissionScope.objects.create(
            person=covered_person, permission=permission(value), scope="all"
        )
    legacy_group = Group.objects.create(name="旧导入组")
    legacy_group.permissions.add(permission(POST))
    journal_group = Group.objects.create(name="旧日记账组")
    journal_group.permissions.add(permission(JOURNAL))
    covered = User.objects.create_user(username="covered-legacy", password="unused-secret")
    covered.user_permissions.add(permission(IMPORT))
    covered.groups.add(journal_group)
    direct = User.objects.create_user(username="direct-legacy", password="unused-secret")
    direct.user_permissions.add(permission(IMPORT))
    User.objects.create_superuser(username="root-legacy").user_permissions.add(permission(IMPORT))

    before = counts()
    result = bank_import_journal_gaps()
    assert counts() == before
    assert result["required_permission"] == JOURNAL
    assert [
        (r["role_name"], r["binding_id"], r["permission_codes"]) for r in result["role_bindings"]
    ] == [("缺日记账角色", binding.pk, [IMPORT, POST])]
    assert result["role_bindings"][0]["role_id"] == missing.pk
    assert result["person_exceptions"] == [
        {"person_id": exception_person.pk, "permission_codes": [IMPORT]}
    ]
    assert [g["group_name"] for g in result["legacy_groups"]] == ["旧导入组"]
    assert result["legacy_users"] == [{"user_id": direct.pk, "permission_codes": [IMPORT]}]


def test_command_prints_json_without_user_identities():
    direct = User.objects.create_user(username="private-name", email="x@example.invalid")
    direct.user_permissions.add(permission(IMPORT))
    output = StringIO()
    call_command("report_bank_import_journal_gaps", stdout=output)
    text = output.getvalue()
    assert json.loads(text)["legacy_users"] == [
        {"user_id": direct.pk, "permission_codes": [IMPORT]}
    ]
    assert "private-name" not in text and "example.invalid" not in text and "password" not in text
