"""Real HR/org services and API boundaries under granular authorization."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.utils import timezone
from ninja.errors import HttpError
from tests.company_commands import department as save_department
from tests.company_commands import position as save_position

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation.services import capabilities
from modules.audit.models import BusinessOperation
from modules.hr import services as hr
from modules.hr.models import EmploymentAssignment, Person
from modules.hr.types import AssignmentCommand
from modules.iam import services as iam
from modules.iam.models import (
    AuthorizationBinding,
    BusinessPermissionCutover,
    FeishuIdentity,
    LoginGrant,
    PermissionScope,
    RoleProfile,
    User,
    UserPersonLink,
)
from modules.integration.services import (
    build_directory_preview,
    confirm_directory_batch,
    request_directory_sync,
)
from modules.organization import services as org
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db

FULL15 = (
    "hr.view_people",
    "hr.create_person",
    "hr.edit_person",
    "hr.set_person_status",
    "hr.view_assignment_history",
    "hr.change_primary_assignment",
    "organization.view_departments",
    "organization.create_department",
    "organization.edit_department",
    "organization.reparent_department",
    "organization.set_department_status",
    "organization.view_positions",
    "organization.create_position",
    "organization.edit_position",
    "organization.set_position_status",
)


@pytest.fixture
def ctx(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    company = Organization.objects.create(
        organization_code="company", organization_name="公司", organization_type="COMPANY"
    )
    Organization.objects.filter(pk=person.organization_id).update(company=company, parent=company)
    Position.objects.filter(pk=person.position_id).update(company=company)
    Person.objects.filter(pk=person.pk).update(company=company)
    EmploymentAssignment.objects.filter(person=person).update(company=company)
    person.refresh_from_db()
    target = Person.objects.create(employee_no="target", name="before", company=company)
    parent = Organization.objects.create(
        organization_code="parent", organization_name="parent", company=company, parent=company
    )
    department = Organization.objects.create(
        organization_code="target", organization_name="before", parent=parent, company=company
    )
    position = Position.objects.create(
        position_code="target", position_name="before", organization=department, company=company
    )
    return SimpleNamespace(
        actor=actor,
        person=person,
        target=target,
        parent=parent,
        department=department,
        position=position,
        company=company,
    )


def grant(ctx, *codes):
    return [grant_operation(ctx.person, code) for code in codes]


def client_for(ctx, settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.SESSION_COOKIE_SECURE = False
    client = Client()
    client.force_login(ctx.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    return client


def test_person_editor_mixed_denial_is_atomic_even_with_old_grant(ctx):
    ctx.actor.user_permissions.add(Permission.objects.get(codename="manage_people"))
    grant(ctx, "hr.view_people", "hr.edit_person")
    before = BusinessOperation.objects.count()
    with pytest.raises(PermissionDenied):
        hr.save_person(
            ctx.actor, {"name": "changed", "status": "INACTIVE"}, person_id=ctx.target.pk
        )
    ctx.target.refresh_from_db()
    assert (ctx.target.name, ctx.target.status) == ("before", "ACTIVE")
    assert BusinessOperation.objects.count() == before


def test_person_editor_unchanged_status_and_omitted_status_succeed(ctx):
    grant(ctx, "hr.view_people", "hr.edit_person")
    hr.save_person(ctx.actor, {"name": "changed", "status": "ACTIVE"}, person_id=ctx.target.pk)
    ctx.target.status = "INACTIVE"
    ctx.target.save()
    hr.save_person(ctx.actor, {"name": "again"}, person_id=ctx.target.pk)
    ctx.target.refresh_from_db()
    assert (ctx.target.name, ctx.target.status) == ("again", "INACTIVE")


@pytest.mark.parametrize("entity", ["person", "department", "position"])
def test_inactive_creation_requires_status_permission_and_default_active_does_not(ctx, entity):
    code, status, save, data = {
        "person": (
            "hr.create_person",
            "hr.set_person_status",
            hr.save_person,
            {"employee_no": "new", "name": "new"},
        ),
        "department": (
            "organization.create_department",
            "organization.set_department_status",
            save_department,
            {"organization_name": "new", "parent_id": ctx.parent.pk},
        ),
        "position": (
            "organization.create_position",
            "organization.set_position_status",
            save_position,
            {"position_name": "new"},
        ),
    }[entity]
    grant(ctx, code)
    if entity == "department":
        grant(ctx, "organization.view_departments")
    with pytest.raises(PermissionDenied):
        save(ctx.actor, {**data, "status": "INACTIVE"})
    assert save(ctx.actor, data).status == "ACTIVE"
    grant(ctx, status)
    if entity == "person":
        data = {**data, "employee_no": "another"}
    elif entity == "department":
        # 同一上级下不允许同名部门，第二次创建换用新名称。
        data = {**data, "organization_name": "another"}
    assert save(ctx.actor, {**data, "status": "INACTIVE"}).status == "INACTIVE"


@pytest.mark.parametrize("field,value", [("parent_id", "company"), ("status", "INACTIVE")])
def test_department_editor_cannot_reparent_or_disable_and_no_partial_audit(ctx, field, value):
    ctx.actor.user_permissions.add(Permission.objects.get(codename="manage_structure"))
    grant(ctx, "organization.view_departments", "organization.edit_department")
    before = BusinessOperation.objects.count()
    with pytest.raises(PermissionDenied):
        save_department(
            ctx.actor,
            {
                "organization_name": "changed",
                field: ctx.company.pk if value == "company" else value,
            },
            ctx.department.pk,
        )
    ctx.department.refresh_from_db()
    assert (ctx.department.organization_name, ctx.department.parent_id, ctx.department.status) == (
        "before",
        ctx.parent.pk,
        "ACTIVE",
    )
    assert BusinessOperation.objects.count() == before


def test_department_name_patch_preserves_parent_and_status_and_reparent_is_audited(ctx):
    grant(ctx, "organization.view_departments", "organization.edit_department")
    ctx.department.status = "INACTIVE"
    ctx.department.save()
    save_department(ctx.actor, {"organization_name": "changed"}, ctx.department.pk)
    ctx.department.refresh_from_db()
    assert (ctx.department.parent_id, ctx.department.status) == (ctx.parent.pk, "INACTIVE")
    grant(ctx, "organization.reparent_department")
    save_department(ctx.actor, {"parent_id": ctx.company.pk}, ctx.department.pk)
    audit = BusinessOperation.objects.get(
        action="department.reparented", object_id=ctx.department.pk
    )
    assert audit.before == {"parent_id": ctx.parent.pk}
    assert audit.after == {"parent_id": ctx.company.pk, "company_id": ctx.company.pk, "version": 2}


def test_position_editor_status_is_independent_and_omission_preserves_status(ctx):
    ctx.actor.user_permissions.add(Permission.objects.get(codename="manage_structure"))
    grant(ctx, "organization.view_positions", "organization.edit_position")
    with pytest.raises(PermissionDenied):
        save_position(
            ctx.actor, {"position_name": "changed", "status": "INACTIVE"}, ctx.position.pk
        )
    save_position(ctx.actor, {"position_name": "changed", "status": "ACTIVE"}, ctx.position.pk)
    ctx.position.status = "INACTIVE"
    ctx.position.save()
    save_position(ctx.actor, {"position_name": "again"}, ctx.position.pk)
    ctx.position.refresh_from_db()
    assert (ctx.position.position_name, ctx.position.status, ctx.position.organization_id) == (
        "again",
        "INACTIVE",
        ctx.department.pk,
    )


def test_status_only_person_and_position_updates_need_no_edit_permission(ctx):
    grant(
        ctx,
        "hr.view_people",
        "hr.set_person_status",
        "organization.view_positions",
        "organization.set_position_status",
    )
    assert (
        hr.save_person(ctx.actor, {"status": "INACTIVE"}, person_id=ctx.target.pk).status
        == "INACTIVE"
    )
    assert save_position(ctx.actor, {"status": "INACTIVE"}, ctx.position.pk).status == "INACTIVE"


def test_assignment_history_and_change_are_independent_without_people_view(ctx):
    grant(ctx, "hr.view_assignment_history")
    assert hr.assignment_history(ctx.actor, ctx.target.pk) == {"items": []}
    command = AssignmentCommand(
        ctx.company.pk, ctx.department.pk, ctx.position.pk, ctx.person.pk, 0, "move", "move"
    )
    with pytest.raises(PermissionDenied):
        hr.change_primary_assignment(ctx.actor, ctx.target.pk, command)
    with pytest.raises(PermissionDenied):
        hr.assignment_options(ctx.actor, ctx.target.pk)
    grant(ctx, "hr.change_primary_assignment")
    info = hr.preview_assignment(ctx.actor, ctx.target.pk, command)
    assignment = hr.change_primary_assignment(
        ctx.actor, ctx.target.pk, command, preview_token=info["preview_token"]
    )
    assert (
        hr.assignment_history(ctx.actor, ctx.target.pk)["items"][0]["assignment_id"]
        == assignment.pk
    )
    ctx.target.refresh_from_db()
    assert (ctx.target.organization_id, ctx.target.position_id, ctx.target.manager_id) == (
        ctx.department.pk,
        ctx.position.pk,
        ctx.person.pk,
    )
    with pytest.raises(PermissionDenied):
        hr.people_page(ctx.actor)
    with pytest.raises(PermissionDenied):
        org.list_organizations(ctx.actor)
    with pytest.raises(PermissionDenied):
        org.list_positions(ctx.actor)


def test_minimal_assignment_options_and_independent_api_full_lists(ctx, settings):
    grant(ctx, "hr.change_primary_assignment")
    client = client_for(ctx, settings)
    options = client.get("/api/v1/hr/assignment-options", {"person_id": ctx.target.pk})
    assert options.status_code == 200, options.content
    data = options.json()
    assert set(data) == {
        "company_id",
        "company_name",
        "assignment_version",
        "current_department_id",
        "current_position_id",
        "current_manager_id",
        "current_manager_name",
        "manager_locked",
        "manager_lock_reason",
        "departments",
        "positions",
        "managers",
    }
    assert all(
        set(row) == {"id", "name", "code", "version"}
        for row in data["positions"] + data["departments"]
    )
    assert all(set(row) == {"id", "name", "employee_no"} for row in data["managers"])
    assert any(
        row["id"] == ctx.position.pk and row["name"] == "before" for row in data["positions"]
    )
    for route in ("/hr/people", "/organization/departments", "/organization/positions"):
        assert client.get("/api/v1" + route).status_code == 403
    command = {
        "company_id": ctx.company.pk,
        "department_id": ctx.department.pk,
        "expected_version": 0,
        "idempotency_key": "api-move",
        "reason": "move",
    }
    preview = client.post(
        f"/api/v1/hr/people/{ctx.target.pk}/assignments/preview",
        command,
        content_type="application/json",
    )
    assert preview.status_code == 200, preview.content
    changed = client.post(
        f"/api/v1/hr/people/{ctx.target.pk}/assignments",
        {**command, "preview_token": preview.json()["preview_token"]},
        content_type="application/json",
    )
    assert changed.status_code == 200, changed.content
    assert client.get(f"/api/v1/hr/people/{ctx.target.pk}/assignments").status_code == 403


def test_department_options_allow_position_creator_without_full_department_read(ctx, settings):
    grant(ctx, "organization.create_position")
    client = client_for(ctx, settings)
    options = client.get("/api/v1/organization/department-options")
    assert options.status_code == 200, options.content
    assert all(
        set(row) == {"id", "name", "company_id", "kind", "version"} for row in options.json()
    )
    assert client.get("/api/v1/organization/departments").status_code == 403


def test_partial_person_api_and_readonly_employment_status(ctx, settings):
    grant(ctx, "hr.view_people", "hr.edit_person")
    client = client_for(ctx, settings)
    ctx.target.status = "INACTIVE"
    ctx.target.save()
    route = f"/api/v1/hr/people/{ctx.target.pk}"
    # 人员主库本期不开放直接编辑：granular 下 PATCH 路由关闭，部分更新只经 HR 公开服务。
    response = client.patch(route, {"name": "changed"}, content_type="application/json")
    assert response.status_code == 403, response.content
    ctx.target.refresh_from_db()
    assert ctx.target.name == "before"
    updated = hr.save_person(ctx.actor, {"name": "changed"}, person_id=ctx.target.pk)
    assert (updated.name, updated.status) == ("changed", "INACTIVE")
    for data in ({"employment_status": "LEFT"}, {"name": None}):
        with pytest.raises(HttpError) as error:
            hr.save_person(ctx.actor, data, person_id=ctx.target.pk)
        assert error.value.status_code == 422
    ctx.target.refresh_from_db()
    assert (ctx.target.name, ctx.target.employment_status) == ("changed", None)


def test_role_binding_expiry_and_explicit_denial_apply_immediately(ctx):
    permission = Permission.objects.get(codename="view_people")
    role = RoleProfile.objects.create(group=Group.objects.create(name="reader"))
    role.permissions.add(permission)
    binding = AuthorizationBinding.objects.create(
        role=role, target_type="department", department=ctx.person.organization, reason="reader"
    )
    PermissionScope.objects.create(binding=binding, permission=permission, scope="all")
    assert hr.people_page(ctx.actor)["count"] == 2
    denial = grant_operation(ctx.person, "hr.view_people", effect="deny")
    with pytest.raises(PermissionDenied):
        hr.people_page(ctx.actor)
    denial.delete()
    binding.valid_until = timezone.now() - timedelta(seconds=1)
    binding.save()
    with pytest.raises(PermissionDenied):
        hr.people_page(ctx.actor)


@pytest.mark.parametrize("missing", FULL15)
def test_directory_and_account_sync_require_full_conjunction_and_ignore_old_grants(ctx, missing):
    for codename in ("manage_people", "manage_assignment", "manage_structure"):
        ctx.actor.user_permissions.add(Permission.objects.get(codename=codename))
    grant(ctx, *(code for code in FULL15 if code != missing))
    with pytest.raises(HttpError) as retired:
        request_directory_sync(ctx.actor, enqueue=False)
    assert retired.value.status_code == 503
    with pytest.raises(PermissionDenied):
        iam.sync_directory_accounts(
            ctx.actor, tenant_key="test-tenant", app_id="granular-tests", records=[]
        )
    assert capabilities(ctx.actor)["manage_directory_sync"] is False


def test_directory_sync_full_grants_then_denial_revoke_both_entrypoints(ctx):
    grant(ctx, *FULL15)
    assert iam.directory_sync_eligible(ctx.actor)
    assert capabilities(ctx.actor)["manage_directory_sync"] is True
    with pytest.raises(HttpError) as retired:
        request_directory_sync(ctx.actor, enqueue=False)
    assert retired.value.status_code == 503
    with pytest.raises(HttpError) as retired_accounts:
        iam.sync_directory_accounts(
            ctx.actor, tenant_key="test-tenant", app_id="granular-tests", records=[]
        )
    assert retired_accounts.value.status_code == 503
    grant_operation(ctx.person, "organization.reparent_department", effect="deny")
    assert not iam.directory_sync_eligible(ctx.actor)
    assert capabilities(ctx.actor)["manage_directory_sync"] is False
    with pytest.raises(HttpError) as retired:
        request_directory_sync(ctx.actor, enqueue=False)
    assert retired.value.status_code == 503


def test_capabilities_apply_view_intersection_but_assignment_api_keeps_exception(ctx):
    grant(ctx, "hr.edit_person", "hr.change_primary_assignment", "organization.edit_department")
    operations = capabilities(ctx.actor)["operations"]
    assert operations["hr.edit_person"] is False
    assert operations["organization.edit_department"] is False
    assert operations["hr.change_primary_assignment"] is True
    grant(ctx, "hr.view_people", "organization.view_departments")
    operations = capabilities(ctx.actor)["operations"]
    assert operations["hr.edit_person"] is True
    assert operations["organization.edit_department"] is True


def test_existing_domain_constraints_still_block_authorized_updates(ctx):
    grant(ctx, *FULL15)
    with pytest.raises(HttpError):
        hr.save_person(ctx.actor, {"employee_no": "changed"}, person_id=ctx.person.pk)
    with pytest.raises(HttpError):
        hr.save_person(ctx.actor, {"status": "INACTIVE"}, person_id=ctx.person.pk)
    with pytest.raises(HttpError):
        save_department(ctx.actor, {"parent_id": ctx.department.pk}, ctx.parent.pk)
    # 停用新规则：部门可带在岗人员停用且人员不变；已停用部门仍不能接收新建下级部门。
    in_use = Person.objects.create(
        employee_no="in-use", name="在岗", company=ctx.company, organization=ctx.department
    )
    assert save_department(ctx.actor, {"status": "INACTIVE"}, ctx.department.pk).status == (
        "INACTIVE"
    )
    in_use.refresh_from_db()
    assert (in_use.organization_id, in_use.status) == (ctx.department.pk, "ACTIVE")
    with pytest.raises(HttpError) as error:
        save_department(ctx.actor, {"organization_name": "new", "parent_id": ctx.department.pk})
    assert error.value.status_code == 409


@pytest.mark.parametrize(
    "code,service",
    [
        ("hr.edit_person", "person"),
        ("organization.edit_department", "department"),
        ("organization.edit_position", "position"),
    ],
)
def test_update_needs_own_view_even_when_action_is_granted(ctx, code, service):
    grant(ctx, code)
    with pytest.raises(PermissionDenied):
        if service == "person":
            hr.save_person(ctx.actor, {"name": "changed"}, person_id=ctx.target.pk)
        elif service == "department":
            save_department(ctx.actor, {"organization_name": "changed"}, ctx.department.pk)
        else:
            save_position(ctx.actor, {"position_name": "changed"}, ctx.position.pk)


def test_organization_patch_api_preserves_omissions_and_requires_company_root(ctx, settings):
    grant(
        ctx,
        "organization.view_departments",
        "organization.edit_department",
        "organization.reparent_department",
        "organization.view_positions",
        "organization.edit_position",
    )
    client = client_for(ctx, settings)
    route = f"/api/v1/organization/departments/{ctx.department.pk}"
    response = client.patch(
        route,
        {"name": "renamed", "company_id": ctx.company.pk, "expected_version": 0},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["parent_id"] == ctx.parent.pk
    response = client.patch(
        route,
        {"parent_id": ctx.company.pk, "company_id": ctx.company.pk, "expected_version": 1},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["parent_id"] == ctx.company.pk
    position_route = f"/api/v1/organization/positions/{ctx.position.pk}"
    response = client.patch(
        position_route,
        {"name": "renamed", "company_id": ctx.company.pk, "expected_version": 0},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["organization_id"] == ctx.department.pk
    assert client.patch(route, {"status": None}, content_type="application/json").status_code == 422
    assert (
        client.patch(
            position_route, {"organization_id": None}, content_type="application/json"
        ).status_code
        == 422
    )


@pytest.mark.parametrize("revocation", ["account", "person", "identity", "grant", "link"])
def test_real_people_and_assignment_reads_revoke_with_current_identity(ctx, revocation):
    grant(ctx, "hr.view_people", "hr.view_assignment_history")
    assert hr.people_page(ctx.actor)["count"] == 2
    assert hr.assignment_history(ctx.actor, ctx.target.pk) == {"items": []}
    if revocation == "account":
        User.objects.filter(pk=ctx.actor.pk).update(is_active=False)
    elif revocation == "person":
        Person.objects.filter(pk=ctx.person.pk).update(status="INACTIVE")
    elif revocation == "identity":
        FeishuIdentity.objects.filter(user=ctx.actor).delete()
    elif revocation == "grant":
        LoginGrant.objects.filter(user=ctx.actor).update(is_active=False)
    else:
        UserPersonLink.objects.filter(user=ctx.actor).delete()
    with pytest.raises(PermissionDenied):
        hr.people_page(ctx.actor)
    with pytest.raises(PermissionDenied):
        hr.assignment_history(ctx.actor, ctx.target.pk)


def test_granular_broad_roles_cannot_provision_from_raw_records(ctx):
    grant(ctx, *FULL15)
    with pytest.raises(HttpError) as retired_accounts:
        iam.sync_directory_accounts(
            ctx.actor,
            tenant_key="test-tenant",
            app_id="granular-tests",
            records=[
                dict(employee_no="target", open_id="target-open", name="before", status="ACTIVE")
            ],
        )
    assert retired_accounts.value.status_code == 503
    assert not LoginGrant.objects.filter(employee_no="target").exists()
    assert not UserPersonLink.objects.filter(person=ctx.target).exists()
    assert not FeishuIdentity.objects.filter(open_id="target-open").exists()


def test_granular_directory_confirmation_rechecks_permission_but_old_batch_cannot_import(ctx):
    from modules.integration.models import IntegrationSyncBatch
    from modules.integration.tests.legacy_directory_review import _review_rows

    grant(ctx, *FULL15)
    snapshot = {
        "scope": {"department_ids": ["D1"], "user_ids": [], "complete": True},
        "departments": [
            {"external_id": "external-dep", "name": "Imported", "parent_external_id": "0"}
        ],
        "users": [
            {
                "open_id": "import-open",
                "employee_no": "import-person",
                "name": "Imported",
                "status": "ACTIVE",
                "department_ids": ["external-dep"],
                "job_title": "Importer",
            }
        ],
    }
    departments, items = _review_rows(snapshot, "test-tenant")
    assert items[0]["classification"] == "NEW"
    batch = IntegrationSyncBatch.objects.create(
        tenant_key="test-tenant",
        status="PREVIEW",
        details={"departments": departments, "items": items},
    )
    with pytest.raises(HttpError) as retired:
        build_directory_preview(batch.pk)
    assert retired.value.status_code == 503
    deny = grant_operation(ctx.person, "hr.set_person_status", effect="deny")
    with pytest.raises(HttpError) as caught:
        confirm_directory_batch(ctx.actor, batch.pk)
    assert caught.value.status_code == 503
    assert not Person.objects.filter(employee_no="import-person").exists()
    deny.delete()
    with pytest.raises(HttpError) as caught:
        confirm_directory_batch(ctx.actor, batch.pk)
    assert caught.value.status_code == 503
    assert not Person.objects.filter(employee_no="import-person").exists()
    batch.refresh_from_db()
    assert batch.status == "PREVIEW"


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize("entity", ["department", "position"])
@pytest.mark.parametrize("supply_unchanged_relation", [False, True])
def test_activation_under_inactive_department_rejects_without_mutation_or_audit(
    ctx, mode, entity, supply_unchanged_relation
):
    if mode == "LEGACY":
        BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
        ctx.actor.user_permissions.add(Permission.objects.get(codename="manage_structure"))
    else:
        # Deliberately no edit or reparent capability: unchanged relationships
        # must be validated without being authorized as relationship changes.
        grant(
            ctx,
            "organization.view_departments",
            "organization.set_department_status",
            "organization.view_positions",
            "organization.set_position_status",
        )
    if mode == "LEGACY":
        with pytest.raises(PermissionDenied):
            save_position(ctx.actor, {"status": "INACTIVE"}, ctx.position.pk)
        with pytest.raises(PermissionDenied):
            save_department(ctx.actor, {"status": "INACTIVE"}, ctx.department.pk)
        return
    save_position(ctx.actor, {"status": "INACTIVE"}, ctx.position.pk)
    save_department(ctx.actor, {"status": "INACTIVE"}, ctx.department.pk)
    save_department(ctx.actor, {"status": "INACTIVE"}, ctx.parent.pk)
    target, save, relation, related_id = (
        (ctx.department, save_department, "parent_id", ctx.parent.pk)
        if entity == "department"
        else (ctx.position, save_position, "organization_id", ctx.department.pk)
    )
    payload = {"status": "ACTIVE"}
    if entity == "position":
        if supply_unchanged_relation:
            with pytest.raises(TypeError):
                save(ctx.actor, {**payload, "organization_id": related_id}, target.pk)
        before = BusinessOperation.objects.count()
        assert save(ctx.actor, payload, target.pk).status == "ACTIVE"
        assert BusinessOperation.objects.count() == before + 1
        ctx.department.refresh_from_db()
        assert ctx.department.status == "INACTIVE"
        return
    if supply_unchanged_relation:
        payload[relation] = related_id
    before = BusinessOperation.objects.count()
    with pytest.raises(HttpError) as error:
        save(ctx.actor, payload, target.pk)
    assert error.value.status_code == 409
    target.refresh_from_db()
    assert target.status == "INACTIVE"
    assert getattr(target, relation) == related_id
    assert BusinessOperation.objects.count() == before

    save_department(ctx.actor, {"status": "ACTIVE"}, ctx.parent.pk)
    if entity == "position":
        save_department(ctx.actor, {"status": "ACTIVE"}, ctx.department.pk)
    assert save(ctx.actor, payload, target.pk).status == "ACTIVE"
