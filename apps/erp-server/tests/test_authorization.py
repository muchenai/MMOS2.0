from datetime import timedelta

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import attach_company_fixture

from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, Person
from modules.iam import services
from modules.iam.models import (
    AuthorizationBinding,
    AuthorizationRevision,
    PermissionScope,
    RoleProfile,
    User,
)
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return User.objects.create(username="admin", is_superuser=True)


@pytest.fixture
def employee():
    department = Organization.objects.create(organization_code="dep", organization_name="部门")
    position = Position.objects.create(
        position_code="pos", position_name="经理", organization=department
    )
    person = Person.objects.create(
        employee_no="P1", name="甲", organization=department, position=position
    )
    assignment = EmploymentAssignment.objects.create(
        person=person,
        organization=department,
        position=position,
        effective_from=timezone.localdate(),
    )
    attach_company_fixture(person)
    department.refresh_from_db()
    position.refresh_from_db()
    assignment.refresh_from_db()
    return person, department, position, assignment


def save(admin, **data):
    data.setdefault("reason", "测试")
    preview = services.authorization_preview(admin, data)
    return services.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})


def role(admin, codes=None):
    return save(
        admin, kind="role", name="项目查看", permission_codes=codes or ["annotation.view_project"]
    )["id"]


def test_authorization_requires_superuser(admin):
    actor = User.objects.create(username="ordinary")
    with pytest.raises(PermissionDenied):
        services.authorization_preview(actor, {"kind": "role", "name": "role", "reason": "test"})
    with pytest.raises(PermissionDenied):
        services.authorization_state(actor)
    actor.user_permissions.add(Permission.objects.get(codename="view_permission_management"))
    actor = User.objects.get(pk=actor.pk)
    assert services.authorization_state(actor)["catalog"]
    with pytest.raises(PermissionDenied):
        services.authorization_preview(actor, {"kind": "role", "name": "role", "reason": "test"})
    actor.is_active = False
    with pytest.raises(PermissionDenied):
        services.authorization_state(actor)


def test_combination_scope_denial_and_legacy_isolation(admin, employee):
    person, department, position, _ = employee
    role_id = role(admin, ["annotation.view_project", "annotation.change_project"])
    save(
        admin,
        kind="binding",
        role_id=role_id,
        target_type="department_position",
        department_id=department.pk,
        position_id=position.pk,
        scopes=[
            {"permission_code": "annotation.view_project", "scope": "all"},
            {"permission_code": "annotation.change_project", "scope": "self"},
        ],
    )
    result = services.authorization_explain(admin, person.pk)
    assert [o["effective_scope"] for o in result["operations"]] == ["all", "self"]
    save(
        admin,
        kind="exception",
        person_id=person.pk,
        effect="deny",
        scopes=[{"permission_code": "annotation.view_project", "scope": "self"}],
    )
    result = services.authorization_explain(admin, person.pk)
    assert [o["effective_scope"] for o in result["operations"]] == ["all_except_self", "self"]
    user = User.objects.create(username="legacy")
    user.groups.add(RoleProfile.objects.get(pk=role_id).group)
    assert not user.has_perm("annotation.view_project")
    assert not RoleProfile.objects.get(pk=role_id).group.permissions.exists()
    assert BusinessOperation.objects.filter(object_type="authorization").count() == 3


def test_descendants_and_invalid_assignment(admin, employee):
    person, department, position, assignment = employee
    parent = Organization.objects.create(
        organization_code="parent",
        organization_name="总部",
        company_id=person.company_id,
        parent_id=person.company_id,
    )
    department.parent = parent
    department.save()
    role_id = role(admin)
    binding = save(
        admin,
        kind="binding",
        role_id=role_id,
        target_type="department",
        department_id=parent.pk,
        include_descendants=True,
        scopes=[{"permission_code": "annotation.view_project", "scope": "self"}],
    )
    assert services.authorization_explain(admin, person.pk)["operations"]
    # 停用新规则：按新规则停用的岗位保留已有任职资格；未复核的旧停用资料才使任职无效。
    position.status = "INACTIVE"
    position.save()
    assert services.authorization_explain(admin, person.pk)["operations"]
    position.assignment_access_preserved = False
    position.save()
    assert not services.authorization_explain(admin, person.pk)["operations"]
    position.status = "ACTIVE"
    position.save()
    assignment.effective_to = timezone.localdate()
    assignment.save()
    assert not services.authorization_explain(admin, person.pk)["operations"]
    save(
        admin,
        kind="exception",
        person_id=person.pk,
        scopes=[{"permission_code": "annotation.view_project", "scope": "self"}],
    )
    assert services.authorization_explain(admin, person.pk)["operations"]
    assert AuthorizationBinding.objects.filter(pk=binding["id"]).exists()


def test_preview_rejects_changes_and_replay(admin, employee):
    person, _, _, _ = employee
    data = dict(kind="role", name="新角色", reason="测试")
    preview = services.authorization_preview(admin, data)
    person.name = "乙"
    person.save()
    with pytest.raises(HttpError, match="变化"):
        services.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})
    preview = services.authorization_preview(admin, data)
    services.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})
    with pytest.raises(HttpError):
        services.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})


def test_audit_failure_rolls_back(admin, monkeypatch):
    data = dict(kind="role", name="不能残留", reason="测试")
    preview = services.authorization_preview(admin, data)

    def fail(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr("modules.iam.use_cases.authorization.record_business_operation", fail)
    with pytest.raises(RuntimeError):
        services.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})
    assert not RoleProfile.objects.exists()
    assert AuthorizationRevision.objects.get(pk=1).version == preview["revision"]


def test_role_removal_does_not_revive_scope(admin, employee):
    person, _, _, _ = employee
    role_id = role(admin)
    save(
        admin,
        kind="binding",
        role_id=role_id,
        person_id=person.pk,
        scopes=[{"permission_code": "annotation.view_project", "scope": "self"}],
    )
    save(admin, kind="role", id=role_id, name="项目查看", permission_codes=[])
    save(
        admin,
        kind="role",
        id=role_id,
        name="项目查看",
        permission_codes=["annotation.view_project"],
    )
    assert not services.authorization_explain(admin, person.pk)["operations"]
    assert not PermissionScope.objects.exists()


def test_future_candidate_crossing_expires_preview(admin, employee, monkeypatch):
    person, _, _, _ = employee
    now = timezone.now()
    data = dict(
        kind="exception",
        person_id=person.pk,
        valid_from=now + timedelta(seconds=5),
        scopes=[{"permission_code": "annotation.view_project", "scope": "self"}],
        reason="测试",
    )
    preview = services.authorization_preview(admin, data)
    monkeypatch.setattr(
        "modules.iam.use_cases.authorization.timezone.now", lambda: now + timedelta(seconds=6)
    )
    with pytest.raises(HttpError):
        services.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})


def test_expired_disable_and_deny_only(admin, employee):
    person, _, _, _ = employee
    role_id = role(admin)
    save(
        admin,
        kind="binding",
        role_id=role_id,
        person_id=person.pk,
        valid_until=timezone.now() - timedelta(days=1),
        scopes=[{"permission_code": "annotation.view_project", "scope": "self"}],
    )
    save(
        admin,
        kind="exception",
        person_id=person.pk,
        effect="deny",
        scopes=[{"permission_code": "annotation.view_project", "scope": "all"}],
    )
    operations = services.authorization_explain(admin, person.pk)["operations"]
    assert operations[0]["effective_scope"] == "none"
    assert operations[0]["denies"] and not operations[0]["allows"]
    person.status = "LEFT"
    person.save()
    operations = services.authorization_explain(admin, person.pk)["operations"]
    assert operations[0]["effective_scope"] == "none"
    assert operations[0]["denies"] and not operations[0]["allows"]


def test_read_does_not_create_revision(admin):
    AuthorizationRevision.objects.all().delete()
    services.authorization_state(admin)
    assert not AuthorizationRevision.objects.exists()


def test_stale_payload_actor_and_disabled_role(admin, employee):
    person, _, _, _ = employee
    data = dict(kind="role", name="待保存", reason="测试")
    preview = services.authorization_preview(admin, data)
    with pytest.raises(HttpError):
        services.authorization_save(
            admin, {**data, "name": "篡改", "preview_token": preview["preview_token"]}
        )
    other = User.objects.create(username="otheradmin", is_superuser=True)
    with pytest.raises(HttpError):
        services.authorization_save(other, {**data, "preview_token": preview["preview_token"]})
    role_id = role(admin)
    save(
        admin,
        kind="binding",
        role_id=role_id,
        person_id=person.pk,
        scopes=[{"permission_code": "annotation.view_project", "scope": "self"}],
    )
    save(
        admin,
        kind="role",
        id=role_id,
        name="项目查看",
        is_active=False,
        permission_codes=["annotation.view_project"],
    )
    assert not services.authorization_explain(admin, person.pk)["operations"]


def test_position_id_not_name_and_projection_conflict(admin, employee):
    person, _, _, assignment = employee
    other_dep = Organization.objects.create(organization_code="other", organization_name="另一部门")
    same_name = Position.objects.create(
        position_code="same", position_name="经理", organization=other_dep
    )
    role_id = role(admin)
    save(
        admin,
        kind="binding",
        role_id=role_id,
        target_type="position",
        position_id=same_name.pk,
        scopes=[{"permission_code": "annotation.view_project", "scope": "self"}],
    )
    assert not services.authorization_explain(admin, person.pk)["operations"]
    save(
        admin,
        kind="binding",
        role_id=role_id,
        target_type="position",
        position_id=person.position_id,
        scopes=[{"permission_code": "annotation.view_project", "scope": "self"}],
    )
    assert services.authorization_explain(admin, person.pk)["operations"]
    assignment.organization = other_dep
    assignment.save()
    assert not services.authorization_explain(admin, person.pk)["operations"]


def test_role_scope_deletion_audited(admin, employee):
    person, _, _, _ = employee
    role_id = role(admin)
    save(
        admin,
        kind="binding",
        role_id=role_id,
        person_id=person.pk,
        scopes=[{"permission_code": "annotation.view_project", "scope": "self"}],
    )
    save(admin, kind="role", id=role_id, name="项目查看", permission_codes=[])
    event = BusinessOperation.objects.filter(object_type="authorization").latest("id")
    assert event.before["configuration"]["bindings"][0]["scopes"]
    assert not event.after["configuration"]["bindings"][0]["scopes"]


def test_revoke_person_allow_preserves_department_source(admin, employee):
    person, department, _, _ = employee
    role_id = role(admin)
    save(
        admin,
        kind="binding",
        role_id=role_id,
        target_type="department",
        department_id=department.pk,
        scopes=[{"permission_code": "annotation.view_project", "scope": "self"}],
    )
    exception = save(
        admin,
        kind="exception",
        person_id=person.pk,
        scopes=[{"permission_code": "annotation.view_project", "scope": "all"}],
    )
    save(
        admin,
        kind="exception",
        id=exception["id"],
        person_id=person.pk,
        is_active=False,
        scopes=[{"permission_code": "annotation.view_project", "scope": "all"}],
    )
    result = services.authorization_explain(admin, person.pk)["operations"][0]
    assert result["effective_scope"] == "self"
    assert result["allows"][0]["source"].startswith("department")


def test_unknown_permissions_and_unsupported_scope_rejected(admin, employee):
    with pytest.raises(HttpError):
        save(admin, kind="role", name="未实现", permission_codes=["payroll.export_salary"])
    person, _, _, _ = employee
    with pytest.raises(HttpError):
        save(
            admin,
            kind="exception",
            person_id=person.pk,
            scopes=[{"permission_code": "annotation.view_project", "scope": "department"}],
        )


def test_history_pagination_and_search(admin):
    User.objects.bulk_create([User(username=f"legacy_{i:03d}") for i in range(205)])
    first = services.authorization_legacy(admin, "legacy_", 0, 100)
    last = services.authorization_legacy(admin, "legacy_", 200, 100)
    assert first["count"] == 205 and len(first["items"]) == 100
    assert len(last["items"]) == 5
    assert (
        services.authorization_legacy(admin, "legacy_204")["items"][0]["username"] == "legacy_204"
    )
    BusinessOperation.objects.bulk_create(
        [
            BusinessOperation(
                actor=admin,
                action="authorization.changed",
                object_type="authorization",
                object_id=i + 1,
                reason=f"原因{i:03d}",
            )
            for i in range(205)
        ]
    )
    page = services.authorization_events(admin, "", 200, 100)
    assert page["count"] == 205 and len(page["items"]) == 5
    assert services.authorization_events(admin, "原因204")["count"] == 1
    ordinary = User.objects.get(username="legacy_204")
    with pytest.raises(PermissionDenied):
        services.authorization_events(ordinary)
    with pytest.raises(PermissionDenied):
        services.authorization_legacy(ordinary)
