import json
from io import StringIO

import pytest
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.core.management.base import CommandError
from tests.granular_helpers import activate_granular_permissions, create_ready_actor

from modules.audit.models import BusinessOperation
from modules.iam.models import (
    AuthorizationBinding,
    AuthorizationRevision,
    ProjectAuthorizationPolicy,
    RoleProfile,
    User,
)
from modules.iam.services import configure_pmo_policy, project_reviewer_eligible
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db

ACTION = "authorization.pmo_policy_configured"


@pytest.fixture
def pmo(settings):
    """A fresh GRANULAR install: a role holder exists, but no PMO policy yet."""
    activate_granular_permissions()
    admin = User.objects.create(username="pmo-policy-root", is_superuser=True)
    reviewer, person = create_ready_actor(settings, suffix="pmo-policy-reviewer")
    department = Organization.objects.get(pk=person.organization_id)
    role = RoleProfile.objects.create(group=Group.objects.create(name="PMO 策略测试角色"))
    other_role = RoleProfile.objects.create(group=Group.objects.create(name="其他测试角色"))
    AuthorizationBinding.objects.create(
        role=role, target_type="person", person=person, reason="PMO 成员"
    )
    return admin, reviewer, department, role, other_role


def revision():
    return AuthorizationRevision.objects.filter(pk=1).values_list("version", flat=True).first() or 0


def test_granular_install_configures_policy_and_qualifies_role_holders(pmo):
    admin, reviewer, department, role, _ = pmo
    assert not ProjectAuthorizationPolicy.objects.exists()
    assert not project_reviewer_eligible(reviewer)
    start = revision()

    result = configure_pmo_policy(
        actor=admin, department_id=department.pk, role_id=role.pk, reason="上线前配置 PMO 审核人"
    )

    assert result == {
        "changed": True,
        "created": True,
        "revision": start + 1,
        "department_id": department.pk,
        "role_id": role.pk,
    }
    policy = ProjectAuthorizationPolicy.objects.get(pk=1)
    assert (policy.department_id, policy.role_id) == (department.pk, role.pk)
    assert revision() == start + 1
    event = BusinessOperation.objects.get(action=ACTION)
    assert (event.object_type, event.object_id, event.actor_id) == ("authorization", 1, admin.pk)
    assert event.before == {}
    assert event.after == {"configuration": {"department_id": department.pk, "role_id": role.pk}}
    assert event.reason == "上线前配置 PMO 审核人"
    assert project_reviewer_eligible(reviewer)


def test_same_configuration_is_idempotent_without_audit_or_revision(pmo):
    admin, _, department, role, _ = pmo
    configure_pmo_policy(
        actor=admin, department_id=department.pk, role_id=role.pk, reason="首次配置"
    )
    start = revision()

    result = configure_pmo_policy(
        actor=admin, department_id=department.pk, role_id=role.pk, reason="重复执行"
    )

    assert result == {
        "changed": False,
        "created": False,
        "department_id": department.pk,
        "role_id": role.pk,
    }
    assert revision() == start
    assert BusinessOperation.objects.filter(action=ACTION).count() == 1


def test_replacing_policy_requires_explicit_flag_and_records_before_after(pmo):
    admin, reviewer, department, role, other_role = pmo
    configure_pmo_policy(
        actor=admin, department_id=department.pk, role_id=role.pk, reason="首次配置"
    )

    with pytest.raises(ValueError, match="显式替换"):
        configure_pmo_policy(
            actor=admin, department_id=department.pk, role_id=other_role.pk, reason="改角色"
        )
    assert ProjectAuthorizationPolicy.objects.get(pk=1).role_id == role.pk

    result = configure_pmo_policy(
        actor=admin,
        department_id=department.pk,
        role_id=other_role.pk,
        reason="改为新的 PMO 角色",
        replace=True,
    )

    assert result["changed"] and not result["created"]
    assert ProjectAuthorizationPolicy.objects.get(pk=1).role_id == other_role.pk
    event = BusinessOperation.objects.filter(action=ACTION).order_by("-pk").first()
    assert event.before == {"configuration": {"department_id": department.pk, "role_id": role.pk}}
    assert event.after == {
        "configuration": {"department_id": department.pk, "role_id": other_role.pk}
    }
    # The old role's binding no longer qualifies its holder as a reviewer.
    assert not project_reviewer_eligible(reviewer)


@pytest.mark.parametrize("subject", ["ordinary", "inactive", "integration", "unsaved"])
def test_only_active_interactive_superuser_may_configure(pmo, subject):
    admin, reviewer, department, role, _ = pmo
    if subject == "ordinary":
        actor = reviewer
    elif subject == "unsaved":
        actor = User(username="unsaved-root", is_superuser=True)
    else:
        # The database only allows a non-superuser, non-staff integration principal.
        changes = (
            {"is_active": False}
            if subject == "inactive"
            else {
                "is_integration_principal": True,
                "is_superuser": False,
                "is_staff": False,
                "password": "!noninteractive-test-principal",
            }
        )
        User.objects.filter(pk=admin.pk).update(**changes)
        actor = User.objects.get(pk=admin.pk)

    with pytest.raises(PermissionDenied):
        configure_pmo_policy(
            actor=actor, department_id=department.pk, role_id=role.pk, reason="越权配置"
        )
    assert not ProjectAuthorizationPolicy.objects.exists()
    assert not BusinessOperation.objects.filter(action=ACTION).exists()


@pytest.mark.parametrize("problem", ["reason", "long_reason", "department", "role"])
def test_invalid_input_is_rejected_without_writes(pmo, problem):
    admin, _, department, role, _ = pmo
    arguments = dict(department_id=department.pk, role_id=role.pk, reason="有效原因")
    if problem == "reason":
        arguments["reason"] = "   "
    elif problem == "long_reason":
        arguments["reason"] = "长" * 1001
    elif problem == "department":
        Organization.objects.filter(pk=department.pk).update(status="INACTIVE")
    else:
        RoleProfile.objects.filter(pk=role.pk).update(is_active=False)

    with pytest.raises(ValueError):
        configure_pmo_policy(actor=admin, **arguments)
    assert not ProjectAuthorizationPolicy.objects.exists()
    assert not BusinessOperation.objects.filter(action=ACTION).exists()


def test_management_command_configures_and_reports_errors(pmo):
    admin, _, department, role, other_role = pmo
    output = StringIO()
    call_command(
        "configure_pmo_policy",
        "--actor-id",
        str(admin.pk),
        "--department-id",
        str(department.pk),
        "--role-id",
        str(role.pk),
        "--reason",
        "命令行配置",
        stdout=output,
    )
    assert json.loads(output.getvalue())["created"] is True

    with pytest.raises(CommandError, match="显式替换"):
        call_command(
            "configure_pmo_policy",
            "--actor-id",
            str(admin.pk),
            "--department-id",
            str(department.pk),
            "--role-id",
            str(other_role.pk),
            "--reason",
            "未确认的替换",
        )
    with pytest.raises(CommandError, match="Actor not found"):
        call_command(
            "configure_pmo_policy",
            "--actor-id",
            "999999",
            "--department-id",
            str(department.pk),
            "--role-id",
            str(role.pk),
            "--reason",
            "不存在的操作者",
        )
