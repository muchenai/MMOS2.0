"""Real-model setup; cutover activation is restricted to disposable Pytest databases."""

import os

from django.db import connection
from django.utils import timezone

from modules.hr.models import EmploymentAssignment, Person
from modules.iam import models
from modules.iam.models import FeishuIdentity, LoginGrant, PermissionScope, User, UserPersonLink
from modules.organization.models import Organization, Position


def activate_granular_permissions():
    database = str(connection.settings_dict["NAME"])
    if not os.environ.get("PYTEST_CURRENT_TEST") or not database.startswith("test_mmos_granular_"):
        raise RuntimeError("Granular activation requires a disposable Pytest database")
    models.BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})


def create_ready_actor(settings, *, suffix="one"):
    # A ready Feishu actor requires SSO enabled as well as app/tenant/session
    # evidence; synthetic HTTP fixtures must not depend on a private .env.
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "granular-tests"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["test-tenant"]
    actor = User.objects.create(username=f"actor-{suffix}")
    person = link_ready_person(
        actor, suffix=suffix, tenant_key="test-tenant", app_id="granular-tests"
    )
    return actor, person


def link_ready_person(user, *, suffix, tenant_key, app_id, employee_no=None):
    """Give an existing test user the employed person, login grant and Feishu identity that
    GRANULAR decisions require; Django permissions alone never make a user GRANULAR-ready.

    Reuses the user's login grant or identity when SSO already created them, so their
    employee number decides the person. ``tenant_key`` must be an allowed tenant.
    """
    grant = LoginGrant.objects.filter(user=user).first()
    identity = FeishuIdentity.objects.filter(user=user).first()
    employee_no = (
        employee_no
        or (grant.employee_no if grant else None)
        or (identity.employee_no if identity else None)
        or f"P-{suffix}"
    )
    department = Organization.objects.create(
        organization_code=f"dep-{suffix}", organization_name=f"测试部门-{suffix}"
    )
    position = Position.objects.create(
        position_code=f"pos-{suffix}", position_name="测试职位", organization=department
    )
    person = Person.objects.create(
        employee_no=employee_no, name="测试人员", organization=department, position=position
    )
    EmploymentAssignment.objects.create(
        person=person,
        organization=department,
        position=position,
        effective_from=timezone.localdate(),
    )
    if grant is None:
        LoginGrant.objects.create(
            user=user, tenant_key=tenant_key, employee_no=employee_no, display_name=person.name
        )
    if identity is None:
        FeishuIdentity.objects.create(
            user=user,
            app_id=app_id,
            tenant_key=tenant_key,
            employee_no=employee_no,
            open_id=f"open-{suffix}",
        )
    UserPersonLink.objects.create(user=user, person=person, created_by=user)
    return person


def grant_operation(person, permission_code, scope="all", *, effect="allow", **kwargs):
    from django.contrib.auth.models import Permission

    app, codename = permission_code.split(".")
    return PermissionScope.objects.create(
        person=person,
        permission=Permission.objects.get(content_type__app_label=app, codename=codename),
        scope=scope,
        effect=effect,
        **kwargs,
    )


def attach_company_fixture(person):
    """显式测试夹具升级，不供生产数据回填；部门/任职关系已由测试明确建立。"""
    company, _ = Organization.objects.get_or_create(
        organization_type="COMPANY",
        defaults={"organization_code": "test-company", "organization_name": "测试公司"},
    )
    Organization.objects.filter(pk=person.organization_id).update(company=company, parent=company)
    Position.objects.filter(pk=person.position_id).update(company=company, organization=None)
    Person.objects.filter(pk=person.pk).update(company=company)
    EmploymentAssignment.objects.filter(person=person).update(company=company)
    person.refresh_from_db()
    return company


def bind_project_pmo(person):
    """Assign the current PMO policy role without granting any operation permissions."""
    from django.contrib.auth.models import Group

    role = models.RoleProfile.objects.create(group=Group.objects.create(name="trial-pmo-policy"))
    models.ProjectAuthorizationPolicy.objects.create(
        pk=1, department=person.organization, role=role
    )
    return models.AuthorizationBinding.objects.create(
        role=role, person=person, target_type="person", reason="trial registration"
    )
