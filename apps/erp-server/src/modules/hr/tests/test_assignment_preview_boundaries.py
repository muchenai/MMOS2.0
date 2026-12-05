"""复核预览边界：受保护人员、规则日期变化、预览期间的时钟边界。"""

from datetime import timedelta

import pytest
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.hr import services
from modules.hr.models import PersonnelChange
from modules.iam import services as iam
from modules.iam.models import AuthorizationBinding, PermissionScope, RoleProfile, UserPersonLink

from . import test_assignment_preview as preview_tests
from . import test_company_assignment as assignment_tests

_roster = pytest.fixture(name="roster")(assignment_tests.roster.__wrapped__)
pytestmark = pytest.mark.django_db


def test_scope_date_change_invalidates_preview_even_when_currently_active(roster):
    r = roster
    binding = preview_tests.bind(r)
    result = preview_tests.preview(r)
    binding.scopes.update(valid_until=timezone.now() + timedelta(days=3))
    with pytest.raises(HttpError) as caught:
        services.change_primary_assignment(
            r.actor, r.person.pk, assignment_tests.command(r), preview_token=result["preview_token"]
        )
    assert caught.value.status_code == 409
    assert not PersonnelChange.objects.filter(person=r.person).exists()


def test_normal_operator_cannot_modify_superuser_person(roster, settings):
    r = roster
    actor, person = create_ready_actor(settings, suffix="protected-root-person")
    grant_operation(person, "hr.change_primary_assignment")
    UserPersonLink.objects.create(user=r.actor, person=r.person, created_by=r.actor)
    with pytest.raises(PermissionDenied):
        preview_tests.preview(r, actor)


def test_expiry_boundary_inside_preview_requires_new_preview(roster, monkeypatch):
    r = roster
    now = timezone.now()
    binding = preview_tests.bind(r, future=True)
    binding.valid_from = now + timedelta(minutes=1)
    binding.save(update_fields=["valid_from"])
    original = iam.assignment_authorization_impact
    monkeypatch.setattr(timezone, "now", lambda: now)

    def crossing_clock(*args, **kwargs):
        result = original(*args, **kwargs)
        monkeypatch.setattr(timezone, "now", lambda: now + timedelta(minutes=2))
        return result

    monkeypatch.setattr(iam, "assignment_authorization_impact", crossing_clock)
    with pytest.raises(HttpError) as caught:
        preview_tests.preview(r)
    assert caught.value.status_code == 409
    assert not PersonnelChange.objects.filter(person=r.person).exists()


def test_authorization_stamp_does_not_query_each_role_or_scope(roster):
    binding = preview_tests.bind(roster)
    permission = binding.scopes.get().permission
    with CaptureQueriesContext(connection) as small:
        iam.assignment_authorization_stamp()
    for index in range(5):
        role = RoleProfile.objects.create(group=Group.objects.create(name=f"预览扩展角色{index}"))
        role.permissions.add(permission)
        extra = AuthorizationBinding.objects.create(
            role=role, target_type="position", position=roster.position, reason="预览查询边界"
        )
        PermissionScope.objects.create(binding=extra, permission=permission, scope="all")
    with CaptureQueriesContext(connection) as large:
        iam.assignment_authorization_stamp()
    assert len(large) <= len(small) + 2


def test_non_superuser_cannot_expand_person_relative_scope_or_lift_deny_via_transfer(
    roster, settings
):
    from django.contrib.auth.models import Permission

    r = roster
    actor, op_person = create_ready_actor(settings, suffix="rel-ceil-op")
    grant_operation(op_person, "hr.change_primary_assignment")
    target_user, target = create_ready_actor(settings, suffix="rel-ceil-target")
    target.company = r.company
    target.organization = r.first
    target.position = r.position
    target.save(update_fields=["company", "organization", "position"])
    target.assignments.update(company=r.company, organization=r.first, position=r.position)

    # 1) Person-targeted binding with relative department scope must respect ceiling.
    perm = Permission.objects.get(
        content_type__app_label="hr", codename="view_person_sensitive_profile"
    )
    role = RoleProfile.objects.create(group=Group.objects.create(name="个人相对范围敏感角色"))
    role.permissions.add(perm)
    binding = AuthorizationBinding.objects.create(
        role=role, target_type="person", person=target, reason="个人绑定相对部门范围"
    )
    PermissionScope.objects.create(binding=binding, permission=perm, scope="department")
    move = assignment_tests.command(r, department_id=r.second.pk, position_id=r.position.pk)
    with pytest.raises(PermissionDenied):
        services.preview_assignment(actor, target.pk, move)
    binding.delete()

    # 2) Personal exception with relative department_tree scope must respect ceiling.
    exc = grant_operation(target, "hr.view_person_sensitive_profile", scope="department_tree")
    with pytest.raises(PermissionDenied):
        services.preview_assignment(actor, target.pk, move)
    exc.delete()

    # 3) Unrelated static personal allow:all should not falsely block normal transfers.
    grant_operation(target, "hr.view_people", scope="all")
    result = services.preview_assignment(actor, target.pk, move)
    assert result["after"]["department_id"] == r.second.pk
