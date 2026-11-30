"""部门局部写、完整子树授权及层级变更防提权；使用真实 HTTP 和数据库。"""

from datetime import timedelta

import pytest
from django.contrib.auth.models import Group, Permission
from django.utils import timezone
from tests import test_organization_scope as read_tests

from granular_helpers import grant_operation
from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment
from modules.iam import services as iam
from modules.iam.models import AuthorizationBinding, PermissionScope, RoleProfile
from modules.organization.models import Organization

_roster = pytest.fixture(name="roster")(read_tests.roster.__wrapped__)
pytestmark = pytest.mark.django_db


def patch(r, row, **fields):
    return r.client.patch(
        f"/api/v1/organization/departments/{row.pk}",
        data={"company_id": r.company.pk, "expected_version": row.version, **fields},
        content_type="application/json",
    )


def grant(r, operation, scope="all", *, departments=(), effect="allow"):
    result = grant_operation(r.person, "organization." + operation, scope, effect=effect)
    result.departments.add(*departments)
    return result


def role_on(r, department, permission_code, *, future=False):
    app, name = permission_code.split(".")
    permission = Permission.objects.get(content_type__app_label=app, codename=name)
    role = RoleProfile.objects.create(group=Group.objects.create(name=f"tree-{name}"))
    role.permissions.add(permission)
    binding = AuthorizationBinding.objects.create(
        role=role,
        target_type="department",
        department=department,
        include_descendants=True,
        valid_from=timezone.now() + timedelta(days=1) if future else None,
    )
    PermissionScope.objects.create(binding=binding, permission=permission, scope="all")
    return binding


@pytest.mark.parametrize("scope", ["department", "department_tree", "departments"])
def test_local_edit_is_allowed_but_other_department_is_not(roster, scope):
    r = roster
    grant(r, "view_departments")
    grant(r, "edit_department", scope, departments=[r.department] if scope == "departments" else [])
    assert patch(r, r.department, name="已授权编辑").status_code == 200
    assert patch(r, r.other, name="不允许").status_code == 403
    r.other.refresh_from_db()
    assert r.other.organization_name == "其他部门"


def test_deny_applies_to_all_edit_and_noop_does_not_leak_hidden_object(roster):
    r = roster
    grant(r, "view_departments", "department")
    grant(r, "edit_department")
    grant(r, "edit_department", "departments", departments=[r.department], effect="deny")
    assert patch(r, r.department, name="被禁止").status_code == 403
    assert patch(r, r.other).status_code == 404
    assert BusinessOperation.objects.count() == 0


def test_revocation_is_immediate_and_mixed_update_is_atomic(roster):
    r = roster
    grant(r, "view_departments")
    edit = grant(r, "edit_department", "departments", departments=[r.child])
    assert patch(r, r.child, name="修改后").status_code == 200
    r.child.refresh_from_db()
    assert patch(r, r.child, name="不能部分保存", status="INACTIVE").status_code == 403
    edit.departments.clear()
    assert patch(r, r.child, name="撤权后").status_code == 403
    r.child.refresh_from_db()
    assert (r.child.organization_name, r.child.status, r.child.version) == ("修改后", "ACTIVE", 1)


def test_status_scope_does_not_imply_edit_and_stop_keeps_existing_assignment(roster):
    r = roster
    grant(r, "view_departments")
    grant(r, "set_department_status", "department_tree")
    assert patch(r, r.child, name="不能顺带改名", status="INACTIVE").status_code == 403
    # 停用新规则：部门可带在岗任职停用，已有人员与任职保持不变，只禁止新选择。
    assert patch(r, r.child, status="INACTIVE").status_code == 200
    r.child.refresh_from_db()
    r.junior.refresh_from_db()
    assert (r.child.organization_name, r.child.status) == ("下级部门", "INACTIVE")
    assert r.child.assignment_access_preserved is True
    assert (r.junior.organization_id, r.junior.status) == (r.child.pk, "ACTIVE")
    assert EmploymentAssignment.objects.filter(
        person=r.junior, organization=r.child, status="ACTIVE", effective_to__isnull=True
    ).exists()
    assert patch(r, r.other, status="INACTIVE").status_code == 403
    r.other.refresh_from_db()
    assert r.other.status == "ACTIVE"


def test_creation_checks_parent_scope_not_inferred_new_object_scope(roster):
    r = roster
    grant(r, "view_departments")
    grant(r, "create_department", "department")

    def create(parent):
        return r.client.post(
            "/api/v1/organization/departments",
            data={"name": "新组", "company_id": r.company.pk, "parent_id": parent.pk},
            content_type="application/json",
        )

    assert create(r.department).status_code == 200
    assert create(r.other).status_code == 404
    assert create(r.company).status_code == 404
    assert Organization.objects.filter(organization_name="新组").count() == 1


def test_creation_requires_parent_read_access_even_with_all_create_permission(roster):
    r = roster
    grant(r, "create_department")
    response = r.client.post(
        "/api/v1/organization/departments",
        data={"name": "不允许创建", "company_id": r.company.pk, "parent_id": r.department.pk},
        content_type="application/json",
    )
    assert response.status_code == 403
    assert not Organization.objects.filter(organization_name="不允许创建").exists()
    assert BusinessOperation.objects.count() == 0


def test_move_must_cover_whole_subtree_and_destination(roster):
    r = roster
    grant(r, "view_departments")
    move = grant(r, "reparent_department", "departments", departments=[r.other, r.department])
    assert patch(r, r.other, parent_id=r.department.pk).status_code == 200
    r.other.refresh_from_db()
    # 根节点在范围内，但子部门不在；拒绝整个移层，不只是检查根。
    assert patch(r, r.department, parent_id=r.company.pk).status_code == 200  # unchanged
    move.departments.remove(r.other)
    assert patch(r, r.child, parent_id=r.other.pk).status_code == 403


def test_moving_root_requires_every_child_not_only_root_and_parent(roster):
    r = roster
    branch = Organization.objects.create(
        organization_code="move-root",
        organization_name="待移动分支",
        company=r.company,
        parent=r.company,
    )
    child = Organization.objects.create(
        organization_code="move-leaf",
        organization_name="分支下级",
        company=r.company,
        parent=branch,
    )
    grant(r, "view_departments")
    rights = grant(r, "reparent_department", "departments", departments=[branch, r.other])
    assert patch(r, branch, parent_id=r.other.pk).status_code == 403
    branch.refresh_from_db()
    assert branch.parent_id == r.company.pk and branch.version == 0
    rights.departments.add(child)
    assert patch(r, branch, parent_id=r.other.pk).status_code == 200


def test_move_to_uncovered_destination_is_404_and_does_not_write(roster):
    r = roster
    grant(r, "view_departments")
    grant(r, "reparent_department", "departments", departments=[r.child])
    assert patch(r, r.child, parent_id=r.other.pk).status_code == 404
    assert BusinessOperation.objects.count() == 0


def test_department_with_superuser_person_cannot_be_moved_by_ordinary_operator(roster):
    from modules.iam.models import User, UserPersonLink

    r = roster
    admin = User.objects.create(username="protected-admin", is_superuser=True)
    UserPersonLink.objects.create(user=admin, person=r.junior, created_by=admin)
    grant(r, "view_departments")
    grant(r, "reparent_department")
    assert patch(r, r.child, parent_id=r.other.pk).status_code == 403


def test_authorized_ceiling_allows_inherited_role_without_changing_person_history(roster):
    r = roster
    grant(r, "view_departments")
    grant(r, "reparent_department")
    grant_operation(r.person, "iam.manage_person_links")
    role_on(r, r.other, "iam.manage_person_links")
    assert patch(r, r.child, parent_id=r.other.pk).status_code == 200
    assert EmploymentAssignment.objects.filter(person=r.junior).count() == 1


def test_move_cannot_expand_another_persons_future_direct_tree_scope(roster):
    r = roster
    grant(r, "view_departments")
    grant(r, "reparent_department")
    grant_operation(
        r.outsider,
        "hr.view_people",
        "department_tree",
        valid_from=timezone.now() + timedelta(days=1),
    )
    assert patch(r, r.child, parent_id=r.other.pk).status_code == 403
    assert BusinessOperation.objects.count() == 0


def test_move_cannot_expand_future_direct_department_tree_grant(roster):
    r = roster
    grant(r, "view_departments")
    grant(r, "reparent_department")
    grant_operation(
        r.person, "hr.view_people", "department_tree", valid_from=timezone.now() + timedelta(days=1)
    )
    assert patch(r, r.other, parent_id=r.department.pk).status_code == 403


def test_move_cannot_expand_future_person_role_tree_scope(roster):
    r = roster
    grant(r, "view_departments")
    grant(r, "reparent_department")
    binding = role_on(r, r.department, "hr.view_people", future=True)
    binding.target_type, binding.department, binding.person = "person", None, r.person
    binding.save()
    binding.scopes.update(scope="department_tree")
    assert patch(r, r.other, parent_id=r.department.pk).status_code == 403


@pytest.mark.parametrize("move", [False, True])
def test_activation_and_combined_move_cannot_restore_unmanageable_role(roster, move):
    r = roster
    # 未复核的旧停用资料不保留已有任职资格；重新启用才会恢复，因此必须受防提权检查。
    r.child.status = "INACTIVE"
    r.child.assignment_access_preserved = False
    r.child.save(update_fields=["status", "assignment_access_preserved"])
    grant(r, "view_departments")
    grant(r, "set_department_status")
    grant(r, "reparent_department")
    role_on(r, r.other if move else r.child, "iam.manage_person_links", future=True)
    response = patch(r, r.child, status="ACTIVE", **({"parent_id": r.other.pk} if move else {}))
    assert response.status_code == 403
    r.child.refresh_from_db()
    assert r.child.status == "INACTIVE" and r.child.parent_id == r.department.pk
    assert BusinessOperation.objects.count() == 0


def test_move_denied_descendant_prevents_partial_name_and_parent_change(roster):
    r = roster
    grant(r, "view_departments")
    grant(r, "edit_department")
    grant(r, "reparent_department")
    grant(r, "reparent_department", "departments", departments=[r.child], effect="deny")
    assert patch(r, r.department, name="不可保存", parent_id=r.other.pk).status_code == 403
    r.department.refresh_from_db()
    assert (r.department.organization_name, r.department.parent_id, r.department.version) == (
        "测试部门-scope",
        r.company.pk,
        0,
    )
    assert BusinessOperation.objects.count() == 0


def test_valid_move_keeps_assignments_and_increments_authorization_revision(roster):
    r = roster
    grant(r, "view_departments")
    grant(r, "reparent_department", "departments", departments=[r.child, r.other])
    before = iam.assignment_authorization_stamp()["revision"]
    assert patch(r, r.child, parent_id=r.other.pk).status_code == 200
    r.child.refresh_from_db()
    r.junior.refresh_from_db()
    assert r.child.parent_id == r.other.pk and r.child.version == 1
    assert r.junior.organization_id == r.child.pk
    assert EmploymentAssignment.objects.filter(person=r.junior).count() == 1
    assert iam.assignment_authorization_stamp()["revision"] == before + 1
    assert BusinessOperation.objects.filter(action="department.reparented").count() == 1


@pytest.mark.parametrize("future", [False, True])
def test_move_cannot_grant_unmanageable_inherited_role_even_without_login(roster, future):
    r = roster
    grant(r, "view_departments")
    grant(r, "reparent_department")
    role_on(r, r.other, "iam.manage_person_links", future=future)
    # junior 没有用户/登录资格，仍不能预置将来高权限。
    assert patch(r, r.child, parent_id=r.other.pk).status_code == 403
    r.child.refresh_from_db()
    assert r.child.parent_id == r.department.pk and r.child.version == 0
    assert BusinessOperation.objects.count() == 0


def test_move_cannot_expand_operators_own_department_tree_access(roster):
    r = roster
    grant(r, "view_departments")
    grant(r, "reparent_department")
    grant_operation(r.person, "hr.view_people", "department_tree")
    assert patch(r, r.other, parent_id=r.department.pk).status_code == 403
    r.other.refresh_from_db()
    assert r.other.parent_id == r.company.pk


def test_move_own_department_is_protected_for_non_superuser(roster):
    r = roster
    grant(r, "view_departments")
    grant(r, "reparent_department")
    assert patch(r, r.department, parent_id=r.other.pk).status_code == 403


def test_action_options_are_scoped_and_direct_ids_cannot_bypass(roster):
    r = roster
    grant(r, "view_departments")
    grant(r, "create_department", "department")
    response = r.client.get(
        "/api/v1/organization/department-options", {"operation": "create_department"}
    )
    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == [r.department.pk]
    assert r.client.get("/api/v1/organization/department-options").status_code == 403


def test_reparent_options_exclude_subtree_and_hidden_targets(roster):
    r = roster
    grant(r, "view_departments")
    grant(r, "reparent_department", "departments", departments=[r.child, r.other])
    response = r.client.get(
        "/api/v1/organization/department-options",
        {"operation": "reparent_department", "department_id": r.child.pk},
    )
    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == [r.other.pk]
    assert patch(r, r.child, parent_id=r.company.pk).status_code == 404
