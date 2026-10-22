"""普通全局权限与任职预览必须使用同一个公司任职资格。"""

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tests.granular_helpers import activate_granular_permissions, create_ready_actor

from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import AuthorizationBinding, PermissionScope, RoleProfile
from modules.iam.services import business_has_permission, project_authorization_summary
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


@pytest.fixture
def actor(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="company-global")
    company = Organization.objects.create(
        organization_code="C", organization_name="公司", organization_type="COMPANY"
    )
    department = person.organization
    department.company, department.parent = company, company
    department.save()
    position = person.position
    position.company, position.organization = company, None
    position.save()
    person.company = company
    person.save()
    EmploymentAssignment.objects.filter(person=person).update(company=company)
    permission = Permission.objects.get(
        content_type__app_label="organization", codename="create_department"
    )
    role = RoleProfile.objects.create(group=Group.objects.create(name="公司职位授权"))
    role.permissions.add(permission)
    binding = AuthorizationBinding.objects.create(
        role=role, target_type="position", position=position
    )
    PermissionScope.objects.create(binding=binding, permission=permission, scope="all")
    return actor, person


def test_global_position_role_accepts_position_without_department(actor):
    user, _ = actor
    assert business_has_permission(user, "organization.create_department")


@pytest.mark.parametrize("field", ["company", "manager", "job_level"])
def test_global_position_role_rejects_inconsistent_projection(actor, field):
    user, person = actor
    assert business_has_permission(user, "organization.create_department")
    if field == "company":
        person.company = None
    elif field == "manager":
        person.manager = person
    else:
        person.job_level = "changed"
    person.save()
    assert not business_has_permission(user, "organization.create_department")


def test_global_role_rechecks_company_status_without_cache(actor):
    user, person = actor
    assert business_has_permission(user, "organization.create_department")
    Organization.objects.filter(pk=person.company_id).update(status="INACTIVE")
    assert not business_has_permission(user, "organization.create_department")


def test_project_context_rechecks_manager_without_extra_current_person_read(actor):
    user, person = actor
    manager = Person.objects.create(
        employee_no="COMPANY-MANAGER", name="主管", company_id=person.company_id
    )
    person.manager = manager
    person.save(update_fields=["manager"])
    EmploymentAssignment.objects.filter(person=person).update(manager=manager)
    with CaptureQueriesContext(connection) as queries:
        summary = project_authorization_summary(user, granular=True)
    assert summary["scopes"]["organization.create_department"] == "all"
    assert (
        # Deadline annotations contain nested JOINs; count actual Person reads, not SQL tokens.
        sum(query["sql"].startswith('SELECT "person".') for query in queries) == 1
    )
    with CaptureQueriesContext(connection) as queries:
        assert business_has_permission(user, "organization.create_department")
    assert sum(query["sql"].startswith('SELECT "person".') for query in queries) == 1
    Person.objects.filter(pk=manager.pk).update(status="INACTIVE")
    assert (
        project_authorization_summary(user, granular=True)["scopes"][
            "organization.create_department"
        ]
        == "none"
    )
    assert not business_has_permission(user, "organization.create_department")


def test_department_position_binding_uses_company_not_old_department(actor):
    from modules.iam.models import User
    from modules.iam.services import authorization_preview

    _, person = actor
    admin = User.objects.create(username="reviewer", is_superuser=True)
    role = RoleProfile.objects.get(group__name="公司职位授权")
    result = authorization_preview(
        admin,
        {
            "kind": "binding",
            "target_type": "department_position",
            "role_id": role.pk,
            "department_id": person.organization_id,
            "position_id": person.position_id,
            "scopes": [{"permission_code": "organization.create_department", "scope": "all"}],
            "reason": "公司职位授权",
        },
    )
    assert result["preview_token"]
