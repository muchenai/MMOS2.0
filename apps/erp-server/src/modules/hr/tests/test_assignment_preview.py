"""权限预览绑定命令、身份及主数据，不以试写代替只读模拟。"""

from dataclasses import replace
from datetime import timedelta

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.hr import services
from modules.hr.models import EmploymentAssignment, Person, PersonnelChange
from modules.iam.models import (
    AuthorizationBinding,
    AuthorizationRevision,
    PermissionScope,
    RoleProfile,
    UserPersonLink,
)

from . import test_company_assignment as assignment_tests

_roster = pytest.fixture(name="roster")(assignment_tests.roster.__wrapped__)
pytestmark = pytest.mark.django_db


def preview(r, actor=None, **changes):
    assert callable(getattr(services, "preview_assignment", None)), "缺少任职影响预览"
    return services.preview_assignment(
        actor or r.actor, r.person.pk, assignment_tests.command(r, **changes)
    )


def bind(r, *, scope="all", code="iam.view_permission_management", future=False, target="position"):
    app, codename = code.split(".")
    permission = Permission.objects.get(content_type__app_label=app, codename=codename)
    role = RoleProfile.objects.create(group=Group.objects.create(name="受保护角色"))
    role.permissions.add(permission)
    binding = AuthorizationBinding.objects.create(
        role=role,
        target_type=target,
        position=r.position if target == "position" else None,
        department=r.first if target == "department" else None,
        valid_from=timezone.now() + timedelta(days=1) if future else None,
        reason="目标岗位授权",
    )
    PermissionScope.objects.create(binding=binding, permission=permission, scope=scope)
    return binding


def test_preview_is_read_only_and_does_not_create_login_or_assignment(roster):
    r = roster
    before = (
        EmploymentAssignment.objects.count(),
        PersonnelChange.objects.count(),
        AuthorizationRevision.objects.count(),
        UserPersonLink.objects.count(),
    )
    result = preview(r)
    assert result["person_id"] == r.person.pk and result["assignment_version"] == 0
    assert result["before"] == {} and result["after"]["department_id"] == r.first.pk
    assert not result["login_ready"]
    assert result["operations_after"] == []
    assert before == (
        EmploymentAssignment.objects.count(),
        PersonnelChange.objects.count(),
        AuthorizationRevision.objects.count(),
        UserPersonLink.objects.count(),
    )


def test_preview_matches_complete_response_schema(roster):
    from modules.hr import schemas

    assert getattr(schemas, "CompanyAssignmentPreview", None), "缺少完整预览响应 DTO"
    result = schemas.CompanyAssignmentPreview.model_validate(preview(roster))
    assert result.after.department_id == roster.first.pk
    assert result.before.department_id is None
    assert result.assignment_version == 0


@pytest.mark.parametrize(
    "target,future", [("position", False), ("department", False), ("position", True)]
)
def test_non_superuser_cannot_assign_protected_target_even_without_target_login(
    roster, settings, target, future
):
    r = roster
    actor, person = create_ready_actor(settings, suffix="protected-operator")
    grant_operation(person, "hr.change_primary_assignment")
    bind(r, target=target, future=future)
    with pytest.raises(PermissionDenied):
        preview(r, actor)
    assert not PersonnelChange.objects.filter(person=r.person).exists()


def test_target_scope_cannot_exceed_actor_scope(roster, settings):
    r = roster
    actor, person = create_ready_actor(settings, suffix="scope-ceiling")
    grant_operation(person, "hr.change_primary_assignment")
    grant_operation(person, "annotation.view_project", scope="self")
    bind(r, code="annotation.view_project", scope="all")
    with pytest.raises(PermissionDenied):
        preview(r, actor)


def test_superuser_sees_pending_grants_without_provisioning_target(roster):
    bind(roster)
    result = preview(roster)
    assert result["potential_permissions"] == [
        {"permission_code": "iam.view_permission_management", "scope": "all"}
    ]
    assert not result["login_ready"] and result["operations_after"] == []


def test_departing_operator_cannot_preview_or_replay(roster, settings):
    r = roster
    actor, person = create_ready_actor(settings, suffix="departing-operator")
    grant_operation(person, "hr.change_primary_assignment")
    result = preview(r, actor)
    services.change_primary_assignment(
        actor, r.person.pk, assignment_tests.command(r), preview_token=result["preview_token"]
    )
    Person.objects.filter(pk=person.pk).update(employment_status="LEFT")
    with pytest.raises(PermissionDenied):
        preview(r, actor, expected_version=1, idempotency_key="other")
    with pytest.raises(PermissionDenied):
        services.change_primary_assignment(actor, r.person.pk, assignment_tests.command(r))


def test_linked_target_preview_explains_effective_company_position_grants(roster, settings):
    r = roster
    _, person = create_ready_actor(settings, suffix="linked-target")
    person.company = r.company
    person.save(update_fields=["company"])
    person.assignments.update(company=r.company)
    person.organization.company, person.organization.parent = r.company, r.company
    person.organization.save(update_fields=["company", "parent"])
    person.position.company = r.company
    person.position.save(update_fields=["company"])
    grant_operation(person, "annotation.view_project", scope="self")
    r.person = person
    bind(r, code="annotation.view_project", scope="all")
    result = preview(r)
    assert result["login_ready"]
    assert result["operations_before"] == [
        {"permission_code": "annotation.view_project", "effective_scope": "self"}
    ]
    assert result["operations_after"] == [
        {"permission_code": "annotation.view_project", "effective_scope": "all"}
    ]
    # 模拟没有把主档投影或原任职写入目标职位。
    person.refresh_from_db()
    assert person.position_id != r.position.pk and person.assignment_version == 0


def test_candidate_activation_invalidates_unexpired_preview(roster, monkeypatch):
    r = roster
    now = timezone.now()
    binding = bind(r, future=True)
    binding.valid_from = now + timedelta(minutes=1)
    binding.save(update_fields=["valid_from"])
    result = preview(r)
    monkeypatch.setattr(timezone, "now", lambda: now + timedelta(minutes=2))
    with pytest.raises(HttpError) as caught:
        services.change_primary_assignment(
            r.actor, r.person.pk, assignment_tests.command(r), preview_token=result["preview_token"]
        )
    assert caught.value.status_code == 409
    assert not PersonnelChange.objects.filter(person=r.person).exists()


def test_operator_permission_from_company_position_uses_company_qualification(roster, settings):
    r = roster
    actor, person = create_ready_actor(settings, suffix="company-role-operator")
    person.company = r.company
    person.save(update_fields=["company"])
    person.assignments.update(company=r.company)
    bind(r, code="hr.change_primary_assignment")
    assignment_tests.execute(r.actor, person.pk, assignment_tests.command(r, manager_id=None))
    result = preview(r, actor)
    assert result["after"]["position_id"] == r.position.pk


def test_missing_preview_is_rejected_before_assignment_write(roster):
    r = roster
    with pytest.raises(HttpError) as caught:
        services.change_primary_assignment(r.actor, r.person.pk, assignment_tests.command(r))
    assert caught.value.status_code == 409
    assert not PersonnelChange.objects.filter(person=r.person).exists()


@pytest.mark.parametrize(
    "kind", ["payload", "actor", "revision", "rename", "identity", "authorization", "tamper"]
)
def test_stale_or_substituted_preview_rejected(roster, settings, kind):
    r = roster
    actor, person = create_ready_actor(settings, suffix="stale-operator")
    grant_operation(person, "hr.change_primary_assignment")
    result = preview(r, actor)
    data = assignment_tests.command(r)
    token = result["preview_token"]
    if kind == "payload":
        data = replace(data, reason="不同原因")
    elif kind == "actor":
        actor = r.actor
    elif kind == "revision":
        AuthorizationRevision.objects.update_or_create(
            pk=1, defaults={"version": result["authorization_revision"] + 1}
        )
    elif kind == "rename":
        r.position.position_name = "改名"
        r.position.save(update_fields=["position_name"])
    elif kind == "identity":
        UserPersonLink.objects.filter(user=actor).delete()
    elif kind == "authorization":
        bind(r)
    else:
        token = "invalid"
    with pytest.raises((HttpError, PermissionDenied)):
        services.change_primary_assignment(actor, r.person.pk, data, preview_token=token)
    assert not PersonnelChange.objects.filter(person=r.person).exists()


def test_permission_expiry_invalidates_preview_without_revision_change(
    roster, settings, monkeypatch
):
    r = roster
    actor, person = create_ready_actor(settings, suffix="expiry-operator")
    now = timezone.now()
    grant_operation(person, "hr.change_primary_assignment", valid_until=now + timedelta(minutes=1))
    result = preview(r, actor)
    monkeypatch.setattr(timezone, "now", lambda: now + timedelta(minutes=2))
    with pytest.raises(PermissionDenied):
        services.change_primary_assignment(
            actor, r.person.pk, assignment_tests.command(r), preview_token=result["preview_token"]
        )


def test_valid_preview_applies_and_revision_advances_once_then_replays(roster):
    r = roster
    result = preview(r)
    data = assignment_tests.command(r)
    assignment = services.change_primary_assignment(
        r.actor, r.person.pk, data, preview_token=result["preview_token"]
    )
    assert AuthorizationRevision.objects.get(pk=1).version == result["authorization_revision"] + 1
    assert (
        services.change_primary_assignment(
            r.actor, r.person.pk, data, preview_token="expired-retry"
        ).pk
        == assignment.pk
    )
    assert AuthorizationRevision.objects.get(pk=1).version == result["authorization_revision"] + 1


@pytest.mark.parametrize("kind", ["company", "department", "position"])
def test_structure_changes_advance_revision_but_noops_do_not(roster, kind):
    from modules.organization import services as organization
    from modules.organization.types import CompanyCommand, DepartmentCommand, PositionCommand

    r = roster
    result = preview(r)
    resource = {"company": r.company, "department": r.first, "position": r.position}[kind]

    def operation(name, version):
        if kind == "company":
            return organization.save_company(
                r.actor, CompanyCommand(name, expected_version=version), resource.pk
            )
        if kind == "department":
            return organization.save_department(
                r.actor,
                DepartmentCommand(name, r.company.pk, r.company.pk, expected_version=version),
                resource.pk,
            )
        return organization.save_position(
            r.actor, PositionCommand(name, r.company.pk, expected_version=version), resource.pk
        )

    operation("新名称", resource.version)
    assert AuthorizationRevision.objects.get(pk=1).version == result["authorization_revision"] + 1
    resource.refresh_from_db()
    operation("新名称", resource.version)
    assert AuthorizationRevision.objects.get(pk=1).version == result["authorization_revision"] + 1
