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
