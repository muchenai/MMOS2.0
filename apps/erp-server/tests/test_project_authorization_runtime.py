from datetime import timedelta

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests.granular_helpers import attach_company_fixture

from modules.annotation.services import capabilities
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import (
    AuthorizationBinding,
    FeishuIdentity,
    LoginGrant,
    PermissionScope,
    RoleProfile,
    User,
    UserPersonLink,
)
from modules.iam.services import (
    initialize_pmo_policy,
    project_direct_eligibility,
    project_has_permission,
    project_permission_scope,
    project_reviewer_eligible,
)
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


@pytest.fixture
def runtime(settings):
    settings.FEISHU_CLIENT_ID = "runtime"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    admin = User.objects.create(username="root", is_superuser=True)
    user = User.objects.create(username="pmo")
    dep = Organization.objects.create(
        organization_code="pmo", organization_name="PMO经营治理办公室"
    )
    person = Person.objects.create(employee_no="pmo", name="PMO", organization=dep)
    assignment = EmploymentAssignment.objects.create(
        person=person, organization=dep, effective_from=timezone.localdate()
    )
    attach_company_fixture(person)
    dep.refresh_from_db()
    assignment.refresh_from_db()
    LoginGrant.objects.create(user=user, tenant_key="tenant", employee_no="pmo", display_name="PMO")
    FeishuIdentity.objects.create(
        user=user, app_id="runtime", tenant_key="tenant", employee_no="pmo", open_id="pmo"
    )
    UserPersonLink.objects.create(user=user, person=person, created_by=admin)
    role = RoleProfile.objects.create(group=Group.objects.create(name="PMO"))
    initialize_pmo_policy(department_id=dep.pk, role_id=role.pk, actor=admin)
    return admin, user, person, dep, role, assignment


def test_new_pmo_binding_grants_real_access_without_django_group(runtime):
    admin, user, person, dep, role, assignment = runtime
    assert not user.has_perm("annotation.manage_all_projects")
    assert project_has_permission(user, "annotation.manage_all_projects")
    assert project_permission_scope(user, "annotation.view_project") == "all"
    assert project_reviewer_eligible(user)
    assert project_direct_eligibility(user)["department_id"] == dep.pk
    assert not user.has_perm("iam.view_permission_management")
    role.is_active = False
    role.save()
    assert not project_has_permission(user, "annotation.manage_all_projects")
    assert not project_reviewer_eligible(user)
    assert not project_direct_eligibility(user)


def test_explicit_denial_subtracts_legacy_and_new_permissions(runtime):
    _, user, person, _, _, _ = runtime
    user.user_permissions.add(Permission.objects.get(codename="manage_all_projects"))
    user.get_all_permissions()
    PermissionScope.objects.create(
        person=person,
        permission=Permission.objects.get(codename="view_project"),
        effect="deny",
        scope="self",
    )
    assert project_permission_scope(user, "annotation.view_project") == "all_except_self"
    assert not project_has_permission(user, "annotation.view_project", owner_person_id=person.pk)
    assert project_has_permission(user, "annotation.view_project", owner_person_id=person.pk + 1)
    PermissionScope.objects.create(
        person=person,
        permission=Permission.objects.get(codename="change_project"),
        effect="deny",
        scope="all",
    )
    assert not project_has_permission(user, "annotation.change_project")


def test_direct_requires_permission_and_identity_not_fixed_department(runtime):
    admin, user, person, dep, role, assignment = runtime
    assert not project_direct_eligibility(admin)
    child = Organization.objects.create(
        organization_code="child", organization_name="下级", parent=dep
    )
    person.organization = child
    person.save()
    assignment.organization = child
    assignment.save()
    assert not project_direct_eligibility(user)
    assert not project_reviewer_eligible(user)
    binding = AuthorizationBinding.objects.create(
        role=role, target_type="person", person=person, reason="授予外部部门PMO"
    )
    PermissionScope.objects.create(
        binding=binding,
        permission=Permission.objects.get(codename="manage_all_projects"),
        scope="all",
    )
    assert project_reviewer_eligible(user)
    # Only manage_all_projects was granted; direct_create_project is still required.
    assert not project_direct_eligibility(user)
    assignment.effective_to = timezone.localdate()
    assignment.save()
    assert project_reviewer_eligible(user)
    binding.is_active = False
    binding.save()
    assert not project_reviewer_eligible(user)


def test_identity_and_binding_revocation_are_immediate(runtime):
    _, user, _, _, role, _ = runtime
    identity = FeishuIdentity.objects.get(user=user)
    identity.is_active = False
    identity.save()
    assert not project_has_permission(user, "annotation.manage_all_projects")
    identity.is_active = True
    identity.save()
    binding = AuthorizationBinding.objects.get(role=role)
    binding.valid_until = timezone.now() - timedelta(seconds=1)
    binding.save()
    assert not project_reviewer_eligible(user)
    assert not project_direct_eligibility(user)


@pytest.mark.parametrize("denied_scope", ["all", "self"])
def test_ineligible_person_never_drops_explicit_denial_of_legacy_grant(runtime, denied_scope):
    _, user, person, _, _, _ = runtime
    user.user_permissions.add(Permission.objects.get(codename="manage_all_projects"))
    PermissionScope.objects.create(
        person=person,
        permission=Permission.objects.get(codename="view_project"),
        effect="deny",
        scope=denied_scope,
    )
    assert not project_has_permission(user, "annotation.view_project", owner_person_id=person.pk)
    person.status = "RESIGNED"
    person.save(update_fields=["status"])
    assert project_permission_scope(user, "annotation.view_project") == "none"


def test_capabilities_evaluates_permissions_once_and_reloads_revocations(runtime):
    _, user, person, _, role, _ = runtime
    with CaptureQueriesContext(connection) as queries:
        result = capabilities(user)
    assert result["manage_all_projects"]
    assert result["can_view_projects"]
    assert result["can_direct_create_project"]
    assert result["person_id"] == person.pk
    # One project IAM evaluation serves every project flag: its identity context
    # and project policy rows are each read once.
    sql = [query["sql"] for query in queries]
    assert sum('"iam_feishuidentity"' in statement for statement in sql) == 1
    assert sum('"iam_projectauthorizationpolicy"' in statement for statement in sql) == 1
    # 23 project IAM SQL (identity context, explanation, policy, Django grants), plus
    # 34 from capability groups that each re-check live authority by design: position
    # cost scope 1, actor grant cache 2, project existence 1, integration login gates 4,
    # system status 1, permission diagnosis 1, finance/bank/part-time/cash balance 24.
    assert len(queries) <= 57

    role.is_active = False
    role.save(update_fields=["is_active"])
    revoked = capabilities(user)
    assert not revoked["manage_all_projects"]
    assert not revoked["can_view_projects"]
    assert not revoked["can_direct_create_project"]


@pytest.mark.parametrize("subject", ["pmo", "admin", "inactive", "denied", "unready"])
def test_capabilities_keeps_existing_authorization_decisions(runtime, subject):
    admin, user, person, _, _, _ = runtime
    if subject == "admin":
        user = admin
    elif subject == "inactive":
        user.is_active = False
        user.save(update_fields=["is_active"])
    elif subject == "denied":
        PermissionScope.objects.create(
            person=person,
            permission=Permission.objects.get(codename="view_project"),
            effect="deny",
            scope="all",
        )
    elif subject == "unready":
        FeishuIdentity.objects.filter(user=user).update(is_active=False)
    expected = {
        "can_view_projects": project_has_permission(user, "annotation.view_project"),
        "manage_all_projects": user.is_active
        and project_has_permission(user, "annotation.manage_all_projects"),
        "manage_customers": project_has_permission(user, "annotation.manage_customers"),
        "can_direct_create_project": bool(project_direct_eligibility(user)),
        "can_edit_projects": project_has_permission(user, "annotation.change_project")
        and project_has_permission(user, "annotation.view_project"),
        "can_view_settlement": project_has_permission(user, "annotation.view_settlement")
        and project_has_permission(user, "annotation.view_project"),
    }
    result = capabilities(user)
    assert {key: result[key] for key in expected} == expected
