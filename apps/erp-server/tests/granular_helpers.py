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
    settings.FEISHU_CLIENT_ID = "granular-tests"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["test-tenant"]
    department = Organization.objects.create(
        organization_code=f"dep-{suffix}", organization_name="测试部门"
    )
    position = Position.objects.create(
        position_code=f"pos-{suffix}", position_name="测试职位", organization=department
    )
    person = Person.objects.create(
        employee_no=f"P-{suffix}", name="测试人员", organization=department, position=position
    )
    EmploymentAssignment.objects.create(
        person=person,
        organization=department,
        position=position,
        effective_from=timezone.localdate(),
    )
    actor = User.objects.create(username=f"actor-{suffix}")
    LoginGrant.objects.create(
        user=actor,
        tenant_key="test-tenant",
        employee_no=person.employee_no,
        display_name=person.name,
    )
    FeishuIdentity.objects.create(
        user=actor,
        app_id="granular-tests",
        tenant_key="test-tenant",
        employee_no=person.employee_no,
        open_id=f"open-{suffix}",
    )
    UserPersonLink.objects.create(user=actor, person=person, created_by=actor)
    return actor, person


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
