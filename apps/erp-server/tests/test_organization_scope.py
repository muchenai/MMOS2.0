"""P2 read boundaries exercise real permissions and HTTP, not a mocked policy."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.utils import timezone

from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.hr import services as hr
from modules.hr.models import EmploymentAssignment, Person
from modules.iam import services as iam
from modules.iam.models import AuthorizationBinding, FeishuIdentity, PermissionScope, RoleProfile
from modules.organization import services as org
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


@pytest.fixture
def roster(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="scope")
    company = attach_company_fixture(person)
    department = person.organization
    child = Organization.objects.create(
        organization_code="scope-child",
        organization_name="下级部门",
        company=company,
        parent=department,
    )
    other = Organization.objects.create(
        organization_code="scope-other",
        organization_name="其他部门",
        company=company,
        parent=company,
    )

    def employee(number, dept):
        row = Person.objects.create(
            employee_no=number,
            name=number,
            company=company,
            organization=dept,
        )
        EmploymentAssignment.objects.create(
            person=row,
            company=company,
            organization=dept,
            effective_from=timezone.localdate(),
        )
        return row

    peer, junior, outsider = (
        employee("scope-peer", department),
        employee("scope-junior", child),
        employee("scope-outsider", other),
    )
    unknown = Person.objects.create(employee_no="unknown-company", name="待确认人员")
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return SimpleNamespace(
        actor=actor,
        person=person,
        company=company,
        department=department,
        child=child,
        other=other,
        peer=peer,
        junior=junior,
        outsider=outsider,
        unknown=unknown,
        client=client,
    )


def ids(page):
    return {row["person_id"] for row in page["items"]}


@pytest.mark.parametrize(
    "scope, expected",
    [
        ("self", ("person",)),
        ("department", ("person", "peer")),
        ("department_tree", ("person", "peer", "junior")),
        ("departments", ("outsider",)),
        ("people", ("junior",)),
    ],
)
def test_people_list_count_and_search_share_range(roster, scope, expected):
    r = roster
    grant = grant_operation(r.person, "hr.view_people", scope)
    if scope == "departments":
        grant.departments.add(r.other)
    if scope == "people":
        grant.people.add(r.junior)
    response = r.client.get("/api/v1/hr/people", {"limit": 100})
    assert response.status_code == 200
    assert ids(response.json()) == {getattr(r, key).pk for key in expected}
    assert response.json()["count"] == len(expected)
    hidden = r.client.get("/api/v1/hr/people", {"search": "unknown-company"})
    assert hidden.status_code == 200
    assert hidden.json() == {"count": 0, "items": []}


def test_all_minus_department_and_person_denies_is_not_all(roster):
    r = roster
    grant_operation(r.person, "hr.view_people")
    deny = grant_operation(r.person, "hr.view_people", "departments", effect="deny")
    deny.departments.add(r.other)
    deny = grant_operation(r.person, "hr.view_people", "people", effect="deny")
    deny.people.add(r.peer)
    page = hr.people_page(r.actor)
    assert ids(page) == {r.person.pk, r.junior.pk, r.unknown.pk}
    assert page["count"] == 3
    assert iam.business_permission_scope(r.actor, "hr.view_people") == "restricted"
    assert not iam.business_has_permission(
        r.actor,
        "hr.view_people",
        owner_person_id=r.outsider.pk,
    )


@pytest.mark.parametrize(
    "scope, expected",
    [
        ("department", ("department",)),
        ("department_tree", ("department", "child")),
        ("departments", ("other",)),
    ],
)
def test_department_list_does_not_expand_a_local_grant(roster, scope, expected):
    r = roster
    grant = grant_operation(r.person, "organization.view_departments", scope)
    if scope == "departments":
        grant.departments.add(r.other)
    response = r.client.get("/api/v1/organization/departments")
    assert response.status_code == 200
    assert {row["organization_id"] for row in response.json()} == {
        getattr(r, key).pk for key in expected
    }


def test_role_binding_department_scope_and_person_deny(roster):
    r = roster
    permission = Permission.objects.get(content_type__app_label="hr", codename="view_people")
    role = RoleProfile.objects.create(group=Group.objects.create(name="范围查看角色"))
    role.permissions.add(permission)
    binding = AuthorizationBinding.objects.create(
        role=role,
        target_type="person",
        person=r.person,
        reason="测试角色",
    )
    PermissionScope.objects.create(binding=binding, permission=permission, scope="department_tree")
    deny = grant_operation(r.person, "hr.view_people", "people", effect="deny")
    deny.people.add(r.junior)
    assert ids(hr.people_page(r.actor)) == {r.person.pk, r.peer.pk}
    role.is_active = False
    role.save(update_fields=["is_active"])
    with pytest.raises(PermissionDenied):
        hr.people_page(r.actor)


def test_expired_grants_and_revocation_are_immediate_for_same_actor(roster):
    r = roster
    grant = grant_operation(r.person, "hr.view_people", "people")
    grant.people.add(r.junior)
    assert ids(hr.people_page(r.actor)) == {r.junior.pk}
    grant.valid_until = timezone.now() - timedelta(seconds=1)
    grant.save(update_fields=["valid_until"])
    assert r.client.get("/api/v1/hr/people").status_code == 403


def test_department_scope_does_not_use_conflicting_projection(roster):
    r = roster
    grant_operation(r.person, "hr.view_people", "department_tree")
    Person.objects.filter(pk=r.person.pk).update(organization=r.other)
    response = r.client.get("/api/v1/hr/people")
    assert response.status_code in {200, 403}
    if response.status_code == 200:
        assert response.json() == {"count": 0, "items": []}


def test_assignment_history_enforces_its_own_scope(roster):
    r = roster
    grant_operation(r.person, "hr.view_people")
    grant_operation(r.person, "hr.view_assignment_history", "department_tree")
    assert r.client.get(f"/api/v1/hr/people/{r.junior.pk}/assignments").status_code == 200
    assert r.client.get(f"/api/v1/hr/people/{r.outsider.pk}/assignments").status_code == 404
    assert r.client.get("/api/v1/hr/people/999999/assignments").status_code == 404


def test_disabled_direct_patch_cannot_leak_out_of_view_range(roster):
    r = roster
    grant_operation(r.person, "hr.view_people", "self")
    grant_operation(r.person, "hr.edit_person")
    for person_id in (r.outsider.pk, 999999):
        response = r.client.patch(
            f"/api/v1/hr/people/{person_id}",
            data={"name": r.outsider.name},
            content_type="application/json",
        )
        assert response.status_code == 403


def test_read_grants_cannot_get_assignment_or_creation_options(roster):
    r = roster
    grant_operation(r.person, "hr.view_people", "department")
    grant_operation(r.person, "organization.view_departments", "department")
    assert (
        r.client.get(
            "/api/v1/hr/assignment-options",
            {"person_id": r.outsider.pk},
        ).status_code
        == 403
    )
    assert r.client.get("/api/v1/organization/department-options").status_code == 403
    assert not iam.business_has_permission(r.actor, "hr.unknown_operation")


def test_scope_reads_do_not_write_or_change_other_domain_scope(roster):
    r = roster
    grant_operation(r.person, "hr.view_people", "department_tree")
    grant_operation(r.person, "organization.view_departments", "department_tree")
    org.list_organizations(r.actor)
    hr.people_page(r.actor)
    assert (
        "department"
        not in iam.business_permission_catalog()["annotation.view_project"].supported_scopes
    )
    assert Person.objects.count() == 5


def test_capabilities_and_permission_explanation_accept_restricted_scope(roster):
    r = roster
    grant_operation(r.person, "hr.view_people", "department_tree")
    assert r.client.get("/api/v1/annotation-projects/capabilities").status_code == 200
    explanation = iam.authorization_explain(
        type(r.actor).objects.create(username="scope-admin", is_superuser=True),
        r.person.pk,
    )
    operation = next(
        row for row in explanation["operations"] if row["permission_code"] == "hr.view_people"
    )
    assert operation["effective_scope"] == "restricted"


def test_read_scopes_share_one_authorization_graph_per_request(roster, mocker):
    from modules.iam.read_scope import read_scope
    from modules.iam.use_cases import (
        business_authorization,
        organization_scope,
        project_authorization,
    )

    r = roster
    grant_operation(r.person, "hr.view_people", "department")
    query = mocker.spy(business_authorization, "evaluation_context")
    scope_query = mocker.spy(project_authorization, "evaluation_context")
    with read_scope():
        for _ in range(4):
            organization_scope.business_read_scope(r.actor, "hr.view_people")
    assert query.call_count + scope_query.call_count == 1


def test_scoped_person_write_keeps_one_fresh_permission_evaluation(roster, mocker):
    from modules.iam.use_cases import business_authorization

    r = roster
    grant_operation(r.person, "hr.view_people", "department")
    grant_operation(r.person, "hr.edit_person")
    # 读写两侧现在共用 business_authorization 的摘要，授权图只构建一次。
    query = mocker.spy(business_authorization, "evaluation_context")
    result = hr.save_person(r.actor, {"name": "修改资料"}, person_id=r.peer.pk)
    assert result.name == "修改资料"
    assert query.call_count == 1


def test_assignment_preview_keeps_potential_local_scope_for_unopened_person(roster):
    from modules.hr.schemas import CompanyAssignmentPreview
    from modules.hr.types import AssignmentCommand

    r = roster
    permission = Permission.objects.get(content_type__app_label="hr", codename="view_people")
    role = RoleProfile.objects.create(group=Group.objects.create(name="职位范围查看"))
    role.permissions.add(permission)
    binding = AuthorizationBinding.objects.create(
        role=role,
        target_type="position",
        position=r.person.position,
        reason="按职位授予",
    )
    PermissionScope.objects.create(binding=binding, permission=permission, scope="department_tree")
    admin = type(r.actor).objects.create(username="preview-scope-admin", is_superuser=True)
    result = hr.preview_assignment(
        admin,
        r.outsider.pk,
        AssignmentCommand(
            company_id=r.company.pk,
            department_id=r.department.pk,
            position_id=r.person.position_id,
            manager_id=None,
            expected_version=0,
            idempotency_key="local-preview",
            reason="任职预览",
        ),
    )
    response = CompanyAssignmentPreview.model_validate(result)
    assert [(p.permission_code, p.scope) for p in response.potential_permissions] == [
        ("hr.view_people", "department_tree"),
    ]


def test_pagination_counts_only_visible_people(roster):
    r = roster
    grant_operation(r.person, "hr.view_people", "department_tree")
    first = r.client.get("/api/v1/hr/people", {"offset": 0, "limit": 2}).json()
    second = r.client.get("/api/v1/hr/people", {"offset": 2, "limit": 2}).json()
    assert first["count"] == second["count"] == 3
    assert len(first["items"]) == 2
    assert len(second["items"]) == 1
    assert ids(first).isdisjoint(ids(second))
    assert ids(first) | ids(second) == {r.person.pk, r.peer.pk, r.junior.pk}


@pytest.mark.parametrize("scope", ["departments", "people"])
def test_empty_explicit_grant_is_not_a_global_grant(roster, scope):
    r = roster
    grant_operation(r.person, "hr.view_people", scope)
    assert r.client.get("/api/v1/hr/people").status_code == 403


def test_people_grant_requires_explicit_company_ownership(roster):
    r = roster
    grant = grant_operation(r.person, "hr.view_people", "people")
    grant.people.add(r.unknown)
    assert r.client.get("/api/v1/hr/people").status_code == 403


def test_unresolvable_department_deny_fails_closed(roster):
    r = roster
    grant_operation(r.person, "hr.view_people")
    grant_operation(r.person, "hr.view_people", "department_tree", effect="deny")
    Person.objects.filter(pk=r.person.pk).update(organization=r.other)
    assert r.client.get("/api/v1/hr/people").status_code == 403


def test_bad_explicit_department_deny_is_not_silently_ignored(roster):
    r = roster
    grant_operation(r.person, "hr.view_people")
    deny = grant_operation(r.person, "hr.view_people", "departments", effect="deny")
    # 测试人为损坏数据，不经过生产结构写服务；禁止仍须 fail closed。
    Organization.objects.filter(pk=r.other.pk).update(parent=r.other)
    deny.departments.add(r.other)
    assert r.client.get("/api/v1/hr/people").status_code == 403


def test_explicit_person_membership_removal_revokes_on_next_read(roster):
    r = roster
    grant = grant_operation(r.person, "hr.view_people", "people")
    grant.people.add(r.junior, r.outsider)
    assert ids(hr.people_page(r.actor)) == {r.junior.pk, r.outsider.pk}
    grant.people.remove(r.outsider)
    assert ids(hr.people_page(r.actor)) == {r.junior.pk}


def test_relative_scope_moves_with_current_company_assignment(roster):
    r = roster
    grant_operation(r.person, "hr.view_people", "department_tree")
    assert ids(hr.people_page(r.actor)) == {r.person.pk, r.peer.pk, r.junior.pk}
    # 明确测试事实及投影同时变化，验证同一 actor 不复用旧任职范围。
    EmploymentAssignment.objects.filter(person=r.person, is_primary=True).update(
        organization=r.other
    )
    Person.objects.filter(pk=r.person.pk).update(organization=r.other)
    assert ids(hr.people_page(r.actor)) == {r.person.pk, r.outsider.pk}


def test_historical_person_check_requires_full_read_and_create_grants(roster):
    r = roster
    Person.objects.filter(pk=r.outsider.pk).update(employee_no="MCE00000123")
    url = "/api/v1/hr/historical-person-check"
    query = {"employee_no": "MCE00000123"}
    grant_operation(r.person, "hr.create_person")
    grant_operation(r.person, "hr.view_people", "self")
    assert r.client.get(url, query).status_code == 403
    grant_operation(r.person, "hr.view_people")
    assert r.client.get(url, query).json() == {
        "already_recorded": True,
        "source_ready": False,
        "source_evidence": None,
    }
    missing = {"employee_no": "MCE00000124"}
    assert r.client.get(url, missing).json() == {
        "already_recorded": False,
        "source_ready": False,
        "source_evidence": None,
    }
    assert not Person.objects.filter(employee_no=missing["employee_no"]).exists()
