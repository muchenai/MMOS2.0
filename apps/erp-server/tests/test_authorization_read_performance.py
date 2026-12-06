"""Authorization projections must stay bounded as real grants and users grow."""

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.hr.models import Person
from modules.iam import services
from modules.iam.models import (
    AuthorizationBinding,
    LoginGrant,
    PermissionScope,
    RoleProfile,
    User,
)
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return User.objects.create(username="projection-admin", is_superuser=True)


def add_grants(index):
    department = Organization.objects.create(
        organization_code=f"projection-{index}", organization_name=f"部门{index}"
    )
    person = Person.objects.create(employee_no=f"projection-{index}", name=f"人员{index}")
    group = Group.objects.create(name=f"projection-group-{index}")
    view = Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    change = Permission.objects.get(content_type__app_label="annotation", codename="change_project")
    group.permissions.add(view)
    role = RoleProfile.objects.create(group=group, description=f"角色{index}")
    role.permissions.add(view, change)
    binding = AuthorizationBinding.objects.create(
        role=role, target_type="person", person=person, reason="范围投影"
    )
    people_scope = PermissionScope.objects.create(binding=binding, permission=view, scope="people")
    people_scope.people.add(person)
    department_scope = PermissionScope.objects.create(
        binding=binding, permission=change, scope="departments"
    )
    department_scope.departments.add(department)
    exception = PermissionScope.objects.create(
        person=person, permission=view, scope="self", effect="deny", reason="例外投影"
    )
    user = User.objects.create(username=f"projection-user-{index}")
    user.groups.add(group)
    user.user_permissions.add(change)
    LoginGrant.objects.create(
        user=user,
        tenant_key="projection-tenant",
        employee_no=person.employee_no,
        display_name=person.name,
    )
    return role, binding, exception, person, department, user


def test_state_queries_do_not_grow_with_roles_scopes_and_users(admin):
    add_grants(0)
    with CaptureQueriesContext(connection) as first:
        initial = services.authorization_state(admin)
    for index in range(1, 5):
        add_grants(index)
    with CaptureQueriesContext(connection) as expanded:
        result = services.authorization_state(admin)
    assert len(result["roles"]) == len(initial["roles"]) + 4
    assert len(result["bindings"]) == len(initial["bindings"]) + 4
    assert len(result["exceptions"]) == len(initial["exceptions"]) + 4
    assert len(result["legacy"]) == len(initial["legacy"]) + 4
    assert len(expanded) <= len(first)
    assert len(expanded) <= 30


def test_legacy_page_queries_do_not_grow_with_users(admin):
    for index in range(5):
        add_grants(index)
    with CaptureQueriesContext(connection) as first:
        initial = services.authorization_legacy(admin, "projection-user-", limit=1)
    with CaptureQueriesContext(connection) as expanded:
        result = services.authorization_legacy(admin, "projection-user-", limit=5)
    assert initial["count"] == result["count"] == 5
    assert len(initial["items"]) == 1
    assert len(result["items"]) == 5
    assert len(expanded) <= len(first)
    assert len(expanded) <= 12


def test_state_preserves_role_binding_and_exception_projection(admin):
    role, binding, exception, person, department, _ = add_grants(0)
    result = services.authorization_state(admin)
    assert next(row for row in result["roles"] if row["id"] == role.pk) == {
        "id": role.pk,
        "name": "projection-group-0",
        "description": "角色0",
        "is_active": True,
        "permission_codes": ["annotation.change_project", "annotation.view_project"],
        "version": 1,
    }
    assert next(row for row in result["bindings"] if row["id"] == binding.pk) == {
        "kind": "binding",
        "is_legacy_source": False,
        "id": binding.pk,
        "role_id": role.pk,
        "target_type": "person",
        "department_id": None,
        "position_id": None,
        "person_id": person.pk,
        "include_descendants": False,
        "is_active": True,
        "valid_from": None,
        "valid_until": None,
        "scopes": [
            {
                "permission_code": "annotation.view_project",
                "scope": "people",
                "department_ids": [],
                "person_ids": [person.pk],
            },
            {
                "permission_code": "annotation.change_project",
                "scope": "departments",
                "department_ids": [department.pk],
                "person_ids": [],
            },
        ],
        "reason": "范围投影",
    }
    assert next(row for row in result["exceptions"] if row["id"] == exception.pk) == {
        "kind": "exception",
        "is_legacy_source": False,
        "id": exception.pk,
        "person_id": person.pk,
        "is_active": True,
        "effect": "deny",
        "valid_from": None,
        "valid_until": None,
        "scopes": [
            {
                "permission_code": "annotation.view_project",
                "scope": "self",
                "department_ids": [],
                "person_ids": [],
            }
        ],
        "reason": "例外投影",
    }


def test_legacy_permissions_preserve_inactive_superuser_and_fresh_revocation(admin):
    _, _, _, _, _, user = add_grants(0)
    first_group = Group.objects.create(name="A-first")
    user.groups.add(first_group)
    inactive = User.objects.create(username="projection-user-inactive", is_active=False)
    inactive.user_permissions.set(user.user_permissions.all())
    superuser = User.objects.create(username="projection-user-super", is_superuser=True)
    User.objects.create(
        username="projection-user-disabled-super", is_superuser=True, is_active=False
    )
    all_permissions = sorted(
        f"{app}.{name}"
        for app, name in Permission.objects.values_list("content_type__app_label", "codename")
    )
    for rows in (
        services.authorization_legacy(admin, "projection-user-")["items"],
        services.authorization_state(admin)["legacy"],
    ):
        by_id = {row["user_id"]: row for row in rows}
        assert by_id[user.pk] == {
            "user_id": user.pk,
            "username": user.username,
            "display_name": "人员0",
            "is_active": True,
            "is_superuser": False,
            "groups": ["projection-group-0", "A-first"],
            "permissions": ["annotation.change_project", "annotation.view_project"],
        }
        assert by_id[inactive.pk]["permissions"] == []
        assert by_id[superuser.pk]["permissions"] == all_permissions
        assert (
            next(row for row in rows if row["username"] == "projection-user-disabled-super")[
                "permissions"
            ]
            == []
        )
    user.user_permissions.clear()
    user.groups.clear()
    fresh = services.authorization_legacy(admin, "projection-user-0")["items"][0]
    assert fresh["permissions"] == []
    assert fresh["groups"] == []


def test_targeted_evaluation_context_skips_unrelated_people_and_bindings(admin, settings):
    from datetime import timedelta

    from django.utils import timezone

    from modules.hr.models import EmploymentAssignment
    from modules.iam.models import FeishuIdentity, UserPersonLink
    from modules.iam.use_cases.authorization import evaluation_context, explanation
    from modules.iam.use_cases.business_authorization import business_explanation
    from modules.organization.models import Position

    settings.FEISHU_CLIENT_ID = "targeted-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["targeted-tenant"]
    now = timezone.now()
    today = timezone.localdate(now)

    company = Organization.objects.create(
        organization_code="TARGET-CO",
        organization_name="目标公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    parent_dept = Organization.objects.create(
        organization_code="TARGET-ROOT",
        organization_name="总部",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
        status="ACTIVE",
    )
    child_dept = Organization.objects.create(
        organization_code="TARGET-SUB",
        organization_name="交付一组",
        organization_type="DEPARTMENT",
        company=company,
        parent=parent_dept,
        status="ACTIVE",
    )
    other_dept = Organization.objects.create(
        organization_code="TARGET-OTHER",
        organization_name="财务部",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
        status="ACTIVE",
    )
    pos = Position.objects.create(
        position_code="TARGET-POS", position_name="PM", company=company, status="ACTIVE"
    )
    grand_mgr = Person.objects.create(
        employee_no="T-GM", name="总监", company=company, organization=parent_dept
    )
    mgr = Person.objects.create(
        employee_no="T-MGR",
        name="主管",
        company=company,
        organization=parent_dept,
        manager=grand_mgr,
    )
    target = Person.objects.create(
        employee_no="T-EMP",
        name="目标员工",
        company=company,
        organization=child_dept,
        position=pos,
        manager=mgr,
    )
    scoped_target = Person.objects.create(
        employee_no="T-SCOPED", name="范围人员", company=company, organization=other_dept
    )
    EmploymentAssignment.objects.create(
        person=target,
        company=company,
        organization=child_dept,
        position=pos,
        manager=mgr,
        is_primary=True,
        status="ACTIVE",
        effective_from=today,
    )
    user = User.objects.create(username="targeted-emp")
    UserPersonLink.objects.create(user=user, person=target, created_by=admin)
    LoginGrant.objects.create(
        user=user, tenant_key="targeted-tenant", employee_no="T-EMP", display_name="目标员工"
    )
    FeishuIdentity.objects.create(
        user=user,
        app_id="targeted-app",
        tenant_key="targeted-tenant",
        employee_no="T-EMP",
        open_id="open-t-emp",
        union_id="union-t-emp",
    )

    # Create unrelated people and unrelated heavy bindings.
    unrelated = [
        Person.objects.create(
            employee_no=f"T-UNREL-{i}",
            name=f"无关人员{i}",
            company=company,
            organization=other_dept,
        )
        for i in range(25)
    ]
    view_people = Permission.objects.get(content_type__app_label="hr", codename="view_people")
    view_project = Permission.objects.get(
        content_type__app_label="annotation", codename="view_project"
    )
    active_group = Group.objects.create(name="targeted-dept-role")
    active_role = RoleProfile.objects.create(group=active_group)
    active_role.permissions.add(view_people, view_project)
    matched_binding = AuthorizationBinding.objects.create(
        role=active_role,
        target_type="department",
        department=parent_dept,
        include_descendants=True,
        reason="上级部门继承",
    )
    people_scope = PermissionScope.objects.create(
        binding=matched_binding, permission=view_people, scope="people"
    )
    people_scope.people.add(scoped_target)
    PermissionScope.objects.create(binding=matched_binding, permission=view_project, scope="self")

    expired_binding = AuthorizationBinding.objects.create(
        role=active_role,
        target_type="person",
        person=target,
        valid_until=now - timedelta(days=1),
        reason="已过期",
    )
    PermissionScope.objects.create(binding=expired_binding, permission=view_project, scope="all")

    other_group = Group.objects.create(name="targeted-other-role")
    other_role = RoleProfile.objects.create(group=other_group)
    other_role.permissions.add(view_project)
    other_binding = AuthorizationBinding.objects.create(
        role=other_role, target_type="person", person=unrelated[0], reason="他人绑定"
    )
    PermissionScope.objects.create(binding=other_binding, permission=view_project, scope="all")

    # Active superuser skips binding and scope reads altogether in runtime mode.
    super_person = Person.objects.create(
        employee_no="T-SUPER", name="超管", company=company, organization=parent_dept
    )
    super_user = User.objects.create(username="targeted-super", is_superuser=True)
    UserPersonLink.objects.create(user=super_user, person=super_person, created_by=admin)
    LoginGrant.objects.create(
        user=super_user, tenant_key="targeted-tenant", employee_no="T-SUPER", display_name="超管"
    )
    FeishuIdentity.objects.create(
        user=super_user,
        app_id="targeted-app",
        tenant_key="targeted-tenant",
        employee_no="T-SUPER",
        open_id="open-t-super",
        union_id="union-t-super",
    )

    # Targeted runtime evaluation loads only target + manager chain + scope.people, never all 25.
    targeted = evaluation_context(now, person_id=target.pk)
    full = evaluation_context(now)

    def _normalize(result):
        return {
            **result,
            "operations": sorted(result["operations"], key=lambda row: row["permission_code"]),
        }

    assert set(targeted["people"]) == {target.pk, mgr.pk, grand_mgr.pk, scoped_target.pk}
    assert {b.pk for b in targeted["bindings"]} == {matched_binding.pk}
    assert _normalize(explanation(target, now, targeted)) == _normalize(
        explanation(target, now, full)
    )
    assert _normalize(business_explanation(target, now, targeted)) == _normalize(
        business_explanation(target, now, full)
    )

    # Diagnostic mode keeps expired/inactive candidate bindings for diagnosis_sources.
    diagnostic = evaluation_context(now, person_id=target.pk, include_diagnostic_sources=True)
    assert {b.pk for b in diagnostic["bindings"]} == {matched_binding.pk, expired_binding.pk}

    with CaptureQueriesContext(connection) as super_queries:
        super_ctx = evaluation_context(now, person_id=super_person.pk)
    assert super_ctx["bindings"] == []
    assert super_ctx["exceptions"] == []
    assert not any("authorizationbinding" in q["sql"].lower() for q in super_queries)
    assert not any("permissionscope" in q["sql"].lower() for q in super_queries)
    assert _normalize(business_explanation(super_person, now, super_ctx)) == _normalize(
        business_explanation(super_person, now, full)
    )
    assert _normalize(explanation(super_person, now, super_ctx)) == _normalize(
        explanation(super_person, now, full)
    )
