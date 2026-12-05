"""局部 HR 写入：操作范围、源/目标交集、撤权和幂等重放。"""

from dataclasses import asdict
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone
from tests import test_organization_scope as read_tests

from granular_helpers import grant_operation
from modules.hr import services as hr
from modules.hr.models import EmploymentAssignment, Person, PersonnelChange
from modules.hr.types import AssignmentCommand
from modules.iam import services as iam
from modules.iam.models import UserPersonLink

_roster = pytest.fixture(name="roster")(read_tests.roster.__wrapped__)
pytestmark = pytest.mark.django_db


def command(r, **changes):
    return AssignmentCommand(
        **{
            "company_id": r.company.pk,
            "department_id": r.department.pk,
            "position_id": None,
            "manager_id": None,
            "expected_version": 0,
            "idempotency_key": "scoped-write",
            "reason": "局部任职调整",
            **changes,
        }
    )


def edit(r, person, data):
    # 人员主库本期不开放直接编辑：granular 模式下 PATCH 路由在 API 层直接拒绝，
    # 编辑范围由 HR 公开服务 save_person 的对象范围校验承担，这里直接驱动该服务。
    return hr.save_person(r.actor, data, person_id=person.pk)


@pytest.mark.parametrize("scope", ["department", "department_tree", "departments", "people"])
def test_person_edit_accepts_only_explicitly_authorized_target(roster, scope):
    r = roster
    grant_operation(r.person, "hr.view_people")
    grant = grant_operation(r.person, "hr.edit_person", scope)
    if scope == "departments":
        grant.departments.add(r.department)
    if scope == "people":
        grant.people.add(r.peer)
    closed = r.client.patch(
        f"/api/v1/hr/people/{r.peer.pk}", data={"name": "直接修改"}, content_type="application/json"
    )
    assert closed.status_code == 403
    assert edit(r, r.peer, {"name": "已授权修改"}).name == "已授权修改"
    r.peer.refresh_from_db()
    assert r.peer.name == "已授权修改"
    with pytest.raises(PermissionDenied):
        edit(r, r.outsider, {"name": "越权修改"})
    r.outsider.refresh_from_db()
    assert r.outsider.name == "scope-outsider"


def test_view_does_not_authorize_edit_and_status_scopes_are_independent(roster):
    r = roster
    grant_operation(r.person, "hr.view_people")
    grant_operation(r.person, "hr.edit_person", "department")
    with pytest.raises(PermissionDenied):
        edit(r, r.peer, {"status": "INACTIVE"})
    with pytest.raises(PermissionDenied):
        edit(r, r.outsider, {"name": "越权"})
    r.peer.refresh_from_db()
    r.outsider.refresh_from_db()
    assert (r.peer.status, r.outsider.name) == ("ACTIVE", "scope-outsider")


def test_status_change_respects_person_deny_without_current_assignment(roster):
    r = roster
    EmploymentAssignment.objects.filter(person=r.peer).delete()
    grant_operation(r.person, "hr.view_people")
    grant_operation(r.person, "hr.set_person_status", "department")
    assert edit(r, r.peer, {"status": "INACTIVE"}).status == "INACTIVE"
    deny = grant_operation(r.person, "hr.set_person_status", "people", effect="deny")
    deny.people.add(r.peer)
    with pytest.raises(PermissionDenied):
        edit(r, r.peer, {"status": "ACTIVE"})
    r.peer.refresh_from_db()
    assert r.peer.status == "INACTIVE"


def test_all_edit_minus_person_deny_cannot_write(roster):
    r = roster
    grant_operation(r.person, "hr.view_people")
    grant_operation(r.person, "hr.edit_person")
    deny = grant_operation(r.person, "hr.edit_person", "people", effect="deny")
    deny.people.add(r.peer)
    with pytest.raises(PermissionDenied):
        edit(r, r.peer, {"name": "被禁止"})
    r.peer.refresh_from_db()
    assert r.peer.name == "scope-peer"
    assert not iam.business_has_permission(r.actor, "hr.edit_person", owner_person_id=r.peer.pk)


def test_local_edit_revocation_is_immediate_for_same_user_object(roster):
    r = roster
    grant_operation(r.person, "hr.view_people")
    grant = grant_operation(r.person, "hr.edit_person", "people")
    grant.people.add(r.peer)
    assert hr.save_person(r.actor, {"name": "先修改"}, person_id=r.peer.pk).name == "先修改"
    grant.people.clear()
    with pytest.raises(PermissionDenied):
        hr.save_person(r.actor, {"name": "撤权后修改"}, person_id=r.peer.pk)


def test_assignment_requires_source_and_destination_in_operation_range(roster):
    r = roster
    grant = grant_operation(r.person, "hr.change_primary_assignment", "department_tree")
    move = command(r, department_id=r.child.pk)
    preview = hr.preview_assignment(r.actor, r.peer.pk, move)
    result = hr.change_primary_assignment(
        r.actor, r.peer.pk, move, preview_token=preview["preview_token"]
    )
    assert result.organization_id == r.child.pk
    assert PersonnelChange.objects.filter(person=r.peer).count() == 1
    with pytest.raises(Http404):
        hr.preview_assignment(r.actor, r.outsider.pk, command(r))
    grant.scope = "department"
    grant.save(update_fields=["scope"])
    with pytest.raises(Http404):
        hr.assignment_options(r.actor, r.peer.pk)


def test_cross_department_destination_does_not_leak_or_write(roster):
    r = roster
    grant_operation(r.person, "hr.change_primary_assignment", "department")
    response = r.client.post(
        f"/api/v1/hr/people/{r.peer.pk}/assignments/preview",
        data=asdict(command(r, department_id=r.other.pk)),
        content_type="application/json",
    )
    assert response.status_code == 404
    assert PersonnelChange.objects.count() == 0
    assert EmploymentAssignment.objects.filter(person=r.peer).count() == 1


def test_explicit_person_assignment_cannot_imply_cross_department_authority(roster):
    r = roster
    grant = grant_operation(r.person, "hr.change_primary_assignment", "people")
    grant.people.add(r.peer)
    assert hr.preview_assignment(r.actor, r.peer.pk, command(r))["person_id"] == r.peer.pk
    with pytest.raises(Http404):
        hr.preview_assignment(r.actor, r.peer.pk, command(r, department_id=r.other.pk))
    result = hr.assignment_options(r.actor, r.peer.pk)
    assert [row["id"] for row in result["departments"]] == [r.department.pk]
    assert result["managers"] == []


def test_assignment_all_minus_destination_deny_cannot_bypass_via_preview(roster):
    r = roster
    grant_operation(r.person, "hr.change_primary_assignment")
    deny = grant_operation(r.person, "hr.change_primary_assignment", "departments", effect="deny")
    deny.departments.add(r.other)
    with pytest.raises(Http404):
        hr.preview_assignment(r.actor, r.peer.pk, command(r, department_id=r.other.pk))
    with pytest.raises(Http404):
        iam.assignment_authorization_impact(
            r.actor,
            r.peer.pk,
            company_id=r.company.pk,
            department_id=r.other.pk,
            position_id=None,
            manager_id=None,
        )


def test_assignment_options_filter_before_search_and_limit(roster):
    r = roster
    grant_operation(r.person, "hr.change_primary_assignment", "department_tree")
    result = hr.assignment_options(r.actor, r.peer.pk)
    assert {row["id"] for row in result["departments"]} == {r.department.pk, r.child.pk}
    assert {row["id"] for row in result["managers"]} == {r.person.pk, r.junior.pk}
    assert (
        hr.assignment_options(r.actor, r.peer.pk, search="scope-outsider", limit=1)["managers"]
        == []
    )
    assert (
        hr.assignment_options(r.actor, r.peer.pk, search="其他部门", limit=1)["departments"] == []
    )


def test_direct_manager_id_cannot_bypass_option_scope(roster):
    r = roster
    grant_operation(r.person, "hr.change_primary_assignment", "department")
    with pytest.raises(Http404):
        hr.preview_assignment(r.actor, r.peer.pk, command(r, manager_id=r.outsider.pk))


def test_assignment_preview_and_idempotent_replay_recheck_destination_deny(roster):
    r = roster
    grant_operation(r.person, "hr.change_primary_assignment")
    move = command(r, department_id=r.child.pk)
    preview = hr.preview_assignment(r.actor, r.peer.pk, move)
    result = hr.change_primary_assignment(
        r.actor, r.peer.pk, move, preview_token=preview["preview_token"]
    )
    deny = grant_operation(r.person, "hr.change_primary_assignment", "departments", effect="deny")
    deny.departments.add(r.child)
    with pytest.raises(Http404):
        hr.change_primary_assignment(
            r.actor, r.peer.pk, move, preview_token=preview["preview_token"]
        )
    assert PersonnelChange.objects.filter(person=r.peer).count() == 1
    assert Person.objects.get(pk=r.peer.pk).organization_id == result.organization_id


def test_assignment_local_scope_still_protects_own_and_superuser_person(roster):
    r = roster
    grant_operation(r.person, "hr.change_primary_assignment", "department_tree")
    with pytest.raises(PermissionDenied):
        hr.preview_assignment(r.actor, r.person.pk, command(r))
    admin = type(r.actor).objects.create(username="scoped-root", is_superuser=True)
    UserPersonLink.objects.create(user=admin, person=r.peer, created_by=admin)
    with pytest.raises(PermissionDenied):
        hr.preview_assignment(r.actor, r.peer.pk, command(r))


def test_edit_and_status_intersection_prevents_partial_write(roster):
    r = roster
    grant_operation(r.person, "hr.view_people")
    grant_operation(r.person, "hr.edit_person", "department")
    grant = grant_operation(r.person, "hr.set_person_status", "people")
    grant.people.add(r.outsider)
    with pytest.raises(PermissionDenied):
        edit(r, r.peer, {"name": "不能部分保存", "status": "INACTIVE"})
    r.peer.refresh_from_db()
    assert (r.peer.name, r.peer.status) == ("scope-peer", "ACTIVE")


def test_person_allow_does_not_override_department_deny(roster):
    r = roster
    grant_operation(r.person, "hr.view_people")
    grant_operation(r.person, "hr.edit_person")
    extra = grant_operation(r.person, "hr.edit_person", "people")
    extra.people.add(r.outsider)
    deny = grant_operation(r.person, "hr.edit_person", "departments", effect="deny")
    deny.departments.add(r.other)
    with pytest.raises(PermissionDenied):
        edit(r, r.outsider, {"name": "允许不得覆盖禁止"})
    r.outsider.refresh_from_db()
    assert r.outsider.name == "scope-outsider"


def test_assignment_confirmation_rechecks_revoked_target_and_preserves_state(roster):
    r = roster
    grant = grant_operation(r.person, "hr.change_primary_assignment", "departments")
    grant.departments.add(r.department, r.child)
    move = command(r, department_id=r.child.pk)
    preview = hr.preview_assignment(r.actor, r.peer.pk, move)
    grant.departments.remove(r.child)
    response = r.client.post(
        f"/api/v1/hr/people/{r.peer.pk}/assignments",
        data={**asdict(move), "preview_token": preview["preview_token"]},
        content_type="application/json",
    )
    assert response.status_code == 404
    r.peer.refresh_from_db()
    assert (r.peer.organization_id, r.peer.assignment_version) == (r.department.pk, 0)
    assert EmploymentAssignment.objects.filter(person=r.peer, status="ACTIVE").count() == 1
    assert PersonnelChange.objects.count() == 0


def test_local_assignment_real_http_confirmation_and_replay(roster):
    r = roster
    grant = grant_operation(r.person, "hr.change_primary_assignment", "departments")
    grant.departments.add(r.department, r.child)
    move = command(r, department_id=r.child.pk)
    path = f"/api/v1/hr/people/{r.peer.pk}/assignments"
    preview = r.client.post(path + "/preview", data=asdict(move), content_type="application/json")
    assert preview.status_code == 200
    data = {**asdict(move), "preview_token": preview.json()["preview_token"]}
    result = r.client.post(path, data=data, content_type="application/json")
    replay = r.client.post(path, data=data, content_type="application/json")
    assert result.status_code == replay.status_code == 200
    assert replay.json() == result.json()
    assert result.json()["department_id"] == r.child.pk
    assert result.json()["result_version"] == 1
    assert PersonnelChange.objects.count() == 1


def test_historical_replay_checks_destination_even_if_current_source_is_visible(roster):
    r = roster
    grant_operation(r.person, "hr.change_primary_assignment")
    first = command(r, department_id=r.child.pk)
    preview = hr.preview_assignment(r.actor, r.peer.pk, first)
    hr.change_primary_assignment(r.actor, r.peer.pk, first, preview_token=preview["preview_token"])
    second = command(r, department_id=r.other.pk, expected_version=1, idempotency_key="second-move")
    preview = hr.preview_assignment(r.actor, r.peer.pk, second)
    hr.change_primary_assignment(r.actor, r.peer.pk, second, preview_token=preview["preview_token"])
    deny = grant_operation(r.person, "hr.change_primary_assignment", "departments", effect="deny")
    deny.departments.add(r.child)
    assert hr.assignment_options(r.actor, r.peer.pk)["assignment_version"] == 2
    with pytest.raises(Http404):
        hr.change_primary_assignment(r.actor, r.peer.pk, first)
    assert PersonnelChange.objects.filter(person=r.peer).count() == 2


def test_expired_assignment_scope_cannot_use_old_preview(roster):
    r = roster
    grant = grant_operation(r.person, "hr.change_primary_assignment", "department")
    move = command(r)
    preview = hr.preview_assignment(r.actor, r.peer.pk, move)
    grant.valid_until = timezone.now() - timedelta(seconds=1)
    grant.save(update_fields=["valid_until"])
    with pytest.raises(PermissionDenied):
        hr.change_primary_assignment(
            r.actor, r.peer.pk, move, preview_token=preview["preview_token"]
        )
    assert PersonnelChange.objects.count() == 0


@pytest.mark.parametrize("kind", ["department", "people", "all_minus_deny"])
def test_local_assignment_cannot_get_global_organization_options(roster, kind):
    r = roster
    scope = grant_operation(
        r.person, "hr.change_primary_assignment", "all" if kind == "all_minus_deny" else kind
    )
    if kind == "people":
        scope.people.add(r.peer)
    if kind == "all_minus_deny":
        deny = grant_operation(
            r.person, "hr.change_primary_assignment", "departments", effect="deny"
        )
        deny.departments.add(r.other)
    assert r.client.get("/api/v1/organization/department-options").status_code == 403
    assert hr.assignment_options(r.actor, r.peer.pk)["company_id"] == r.company.pk


def test_completely_denied_object_scope_has_no_grant(roster):
    from modules.iam import services as iam
    from modules.iam.types import OrganizationObjectScope
    from modules.iam.use_cases.organization_scope import business_object_scope

    assert not OrganizationObjectScope(
        company_id=1, allow_people=frozenset({5}), deny_people=frozenset({5})
    ).has_grant
    assert not OrganizationObjectScope(
        company_id=1, allow_departments=frozenset({10}), deny_departments=frozenset({10})
    ).has_grant

    r = roster
    allow = grant_operation(r.person, "hr.edit_person", "people")
    allow.people.add(r.outsider)
    deny = grant_operation(r.person, "hr.edit_person", "departments", effect="deny")
    deny.departments.add(r.other)
    assert iam.business_permission_scope(r.actor, "hr.edit_person") == "none"
    assert not iam.business_has_permission(r.actor, "hr.edit_person")
    with pytest.raises(PermissionDenied):
        business_object_scope(r.actor, "hr.edit_person")
    with pytest.raises(PermissionDenied):
        iam.require_business_permission(r.actor, "hr.edit_person")
