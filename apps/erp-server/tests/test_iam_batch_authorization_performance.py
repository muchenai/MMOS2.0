"""One-call authorization projections must preserve live grants at bounded SQL cost."""

from datetime import timedelta

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests.company_commands import department as save_department
from tests.company_commands import position as save_position
from tests.granular_helpers import attach_company_fixture

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.hr import services as hr_services
from modules.hr.models import EmploymentAssignment, Person
from modules.iam import services
from modules.iam.models import (
    AuthorizationBinding,
    FeishuIdentity,
    LoginGrant,
    PermissionScope,
    ProjectAuthorizationPolicy,
    RoleProfile,
    User,
)
from modules.iam.use_cases.directory_accounts import DIRECTORY_SYNC_OPERATIONS
from modules.organization.models import Organization, Position
from modules.organization.services import department_options

pytestmark = pytest.mark.django_db


def candidates():
    service = getattr(services, "project_reviewer_candidates", None)
    assert callable(service), "Missing batched public reviewer service"
    return service()


def reviewer(settings, suffix, *, granular):
    actor, person = create_ready_actor(settings, suffix=suffix)
    attach_company_fixture(person)
    policy = ProjectAuthorizationPolicy.objects.filter(pk=1).first()
    if policy is None:
        role = RoleProfile.objects.create(group=Group.objects.create(name="reviewer-policy"))
        policy = ProjectAuthorizationPolicy.objects.create(
            pk=1, department_id=person.organization_id, role=role
        )
    binding = AuthorizationBinding.objects.create(
        role=policy.role, target_type="person", person=person
    )
    if granular:
        grant_operation(person, "annotation.view_application", "all")
        grant_operation(person, "annotation.approve_application", "all")
    else:
        manage = Permission.objects.get(codename="manage_all_projects")
        policy.role.permissions.add(manage)
        PermissionScope.objects.create(binding=binding, permission=manage, scope="all")
    return actor, person, binding


@pytest.mark.parametrize("granular", [False, True])
def test_reviewer_scan_does_not_grow_with_eligible_and_unqualified_users(settings, granular):
    if granular:
        activate_granular_permissions()
    first_user, first_person, _ = reviewer(settings, "first", granular=granular)
    with CaptureQueriesContext(connection) as initial:
        assert candidates() == [
            (first_user.pk, first_person.pk if granular else None, "all", "all")
        ]
    extra = [reviewer(settings, f"extra-{index}", granular=granular) for index in range(5)]
    for index in range(5):
        create_ready_actor(settings, suffix=f"ordinary-{index}")
    with CaptureQueriesContext(connection) as expanded:
        result = candidates()
    assert result == [
        (actor.pk, person.pk if granular else None, "all", "all")
        for actor, person in [(first_user, first_person), *((u, p) for u, p, _ in extra)]
    ]
    assert len(expanded) <= len(initial) + 2
    assert len(expanded) <= 30


@pytest.mark.parametrize("granular", [False, True])
def test_reviewer_scan_keeps_id_order_after_an_indexed_user_update(settings, granular):
    if granular:
        activate_granular_permissions()
    first, first_person, _ = reviewer(settings, "ordered-first", granular=granular)
    second, second_person, _ = reviewer(settings, "ordered-second", granular=granular)
    # 更新索引列令 PostgreSQL 生成非 HOT 新元组；不能依赖物理扫描顺序。
    User.objects.filter(pk=first.pk).update(username="moved-indexed-reviewer")
    assert candidates() == [
        (first.pk, first_person.pk if granular else None, "all", "all"),
        (second.pk, second_person.pk if granular else None, "all", "all"),
    ]


@pytest.mark.parametrize("granular", [False, True])
@pytest.mark.parametrize(
    "revocation",
    ["user", "person", "external", "grant", "tenant", "identity", "binding", "role", "expiry"],
)
def test_reviewer_scan_reloads_qualification_revocations(settings, granular, revocation):
    if granular:
        activate_granular_permissions()
    actor, person, binding = reviewer(settings, "revoked", granular=granular)
    assert candidates()
    if revocation == "user":
        User.objects.filter(pk=actor.pk).update(is_active=False)
    elif revocation == "person":
        Person.objects.filter(pk=person.pk).update(status="RESIGNED")
    elif revocation == "external":
        Person.objects.filter(pk=person.pk).update(person_type="EXTERNAL")
    elif revocation == "grant":
        LoginGrant.objects.filter(user=actor).update(is_active=False)
    elif revocation == "tenant":
        LoginGrant.objects.filter(user=actor).update(tenant_key="outside")
    elif revocation == "identity":
        FeishuIdentity.objects.filter(user=actor).update(is_active=False)
    elif revocation == "binding":
        AuthorizationBinding.objects.filter(pk=binding.pk).update(is_active=False)
    elif revocation == "role":
        RoleProfile.objects.filter(pk=binding.role_id).update(is_active=False)
    else:
        AuthorizationBinding.objects.filter(pk=binding.pk).update(
            valid_until=timezone.now() - timedelta(seconds=1)
        )
    assert candidates() == []


def test_granular_reviewer_keeps_scope_intersection_and_special_superuser(settings):
    activate_granular_permissions()
    actor, person, binding = reviewer(settings, "scoped", granular=True)
    grant_operation(person, "annotation.view_application", "self", effect="deny")
    PermissionScope.objects.filter(
        person=person, permission__codename="approve_application"
    ).update(scope="self")
    admin = User.objects.create(username="batch-admin", is_superuser=True)
    disabled_admin = User.objects.create(
        username="batch-disabled-admin", is_superuser=True, is_active=False
    )
    assert candidates() == [
        (actor.pk, person.pk, "all_except_self", "self"),
        (admin.pk, None, "all", "all"),
    ]
    assert disabled_admin.pk not in {row[0] for row in candidates()}
    binding.is_legacy_source = True
    binding.save(update_fields=["is_legacy_source"])
    assert candidates() == [(admin.pk, None, "all", "all")]


@pytest.mark.parametrize("source", ["direct", "group"])
def test_legacy_reviewer_combines_live_django_grants_and_denies(settings, source):
    actor, person, binding = reviewer(settings, "legacy", granular=False)
    PermissionScope.objects.filter(binding=binding).delete()
    manage = Permission.objects.get(codename="manage_all_projects")
    if source == "direct":
        actor.user_permissions.add(manage)
    else:
        group = Group.objects.create(name="legacy-reviewers")
        group.permissions.add(manage)
        actor.groups.add(group)
    actor.get_all_permissions()
    assert candidates() == [(actor.pk, None, "all", "all")]
    deny = grant_operation(person, "annotation.view_project", "self", effect="deny")
    assert candidates() == []
    deny.delete()
    assert candidates()
    if source == "direct":
        actor.user_permissions.clear()
    else:
        group.permissions.clear()
    assert candidates() == []


def test_granular_superuser_owner_uses_active_person_rules_independent_of_identity(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="superuser-owner")
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    FeishuIdentity.objects.filter(user=actor).update(is_active=False)
    assert candidates() == [(actor.pk, person.pk, "all", "all")]
    LoginGrant.objects.filter(user=actor).update(employee_no="mismatch")
    assert candidates() == [(actor.pk, None, "all", "all")]


@pytest.mark.parametrize("granular", [False, True])
def test_department_binding_requires_valid_assignment_and_descendant_policy(settings, granular):
    if granular:
        activate_granular_permissions()
    actor, person, binding = reviewer(settings, "descendant", granular=granular)
    parent = Organization.objects.create(
        organization_code="reviewer-parent",
        organization_name="上级部门",
        company_id=person.company_id,
        parent_id=person.company_id,
    )
    department = person.organization
    department.parent = parent
    department.save(update_fields=["parent"])
    binding.target_type = "department"
    binding.person = None
    binding.department = parent
    binding.include_descendants = True
    binding.save()
    assert candidates() == [(actor.pk, person.pk if granular else None, "all", "all")]
    EmploymentAssignment.objects.filter(person=person).update(effective_to=timezone.localdate())
    assert candidates() == []


def test_summary_keeps_granular_scopes_and_never_reuses_actor_permission_cache(settings):
    service = getattr(services, "business_authorization_summary", None)
    assert callable(service)
    actor, person = create_ready_actor(settings, suffix="summary")
    actor.user_permissions.add(Permission.objects.get(codename="manage_structure"))
    actor.get_all_permissions()
    grant_operation(person, "hr.view_people")
    assert service(actor)["scopes"]["hr.view_people"] == "none"
    activate_granular_permissions()
    first = service(actor)
    assert first["person_id"] == person.pk
    assert first["scopes"]["hr.view_people"] == "all"
    assert first["scopes"]["organization.view_departments"] == "none"
    PermissionScope.objects.filter(person=person).update(is_active=False)
    assert service(actor)["scopes"]["hr.view_people"] == "none"
    assert first["scopes"]["hr.view_people"] == "all"


def test_directory_sync_conjunction_uses_one_context_and_rechecks_same_actor(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="directory")
    for code in DIRECTORY_SYNC_OPERATIONS:
        grant_operation(person, code)
    with CaptureQueriesContext(connection) as queries:
        assert services.directory_sync_eligible(actor)
    assert len(queries) <= 24
    deny = grant_operation(person, "organization.set_position_status", "all", effect="deny")
    assert not services.directory_sync_eligible(actor)
    deny.delete()
    assert services.directory_sync_eligible(actor)
    User.objects.filter(pk=actor.pk).update(is_active=False)
    assert not services.directory_sync_eligible(actor)


def test_department_options_last_permission_does_not_repeat_context(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="department")
    company = attach_company_fixture(person)
    grant_operation(person, "hr.change_primary_assignment")
    with CaptureQueriesContext(connection) as queries:
        result = department_options(actor)
    assert {row["id"] for row in result} == {company.pk, person.organization_id}
    assert all(set(row) == {"id", "name", "company_id", "kind", "version"} for row in result)
    assert len(queries) <= 24
    LoginGrant.objects.filter(user=actor).update(is_active=False)
    with pytest.raises(PermissionDenied):
        department_options(actor)


@pytest.mark.parametrize("granular", [False, True])
def test_authorization_preview_does_not_query_mode_and_django_grants_per_person(settings, granular):
    if granular:
        activate_granular_permissions()
    admin = User.objects.create(username="preview-admin", is_superuser=True)
    first_actor, first_person = create_ready_actor(settings, suffix="preview-first")
    first_actor.user_permissions.add(Permission.objects.get(codename="view_project"))
    data = {
        "kind": "exception",
        "person_id": first_person.pk,
        "effect": "deny",
        "scopes": [{"permission_code": "annotation.view_project", "scope": "self"}],
        "reason": "preview-batch",
    }
    with CaptureQueriesContext(connection) as initial:
        first = services.authorization_preview(admin, data)
    for index in range(6):
        actor, _ = create_ready_actor(settings, suffix=f"preview-{index}")
        actor.user_permissions.add(Permission.objects.get(codename="view_project"))
    with CaptureQueriesContext(connection) as expanded:
        result = services.authorization_preview(admin, data)
    # A new explicit deny is a visible explanation change even without an allow.
    assert result["affected_count"] == first["affected_count"] == 1
    assert result["changes"] == first["changes"]
    assert not PermissionScope.objects.filter(person=first_person).exists()
    assert len(expanded) <= len(initial) + 2


@pytest.mark.parametrize("target", ["person", "department", "position"])
def test_mixed_field_write_evaluates_one_post_lock_context(settings, target, monkeypatch):
    from modules.iam.use_cases import business_authorization

    evaluations = []
    original_context = business_authorization.evaluation_context

    def capture_context(*args, **kwargs):
        evaluations.append(True)
        return original_context(*args, **kwargs)

    monkeypatch.setattr(business_authorization, "evaluation_context", capture_context)
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix=f"mixed-{target}")
    write, row, data, codes = mixed_write(target)
    for code in codes:
        grant_operation(person, code)
    with CaptureQueriesContext(connection) as queries:
        result = write(actor, data, row.pk)
    assert result.pk == row.pk
    row.refresh_from_db()
    assert row.status == "INACTIVE"
    assert len(evaluations) == 1
    # 公司唯一性/版本检查、授权版本与移层审计增加固定成本；不允许重复权限上下文。
    assert len(queries) <= (45 if target == "department" else 35)


@pytest.mark.parametrize("target", ["person", "department", "position"])
def test_mixed_field_write_rejects_last_permission_and_rolls_back(settings, target):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix=f"mixed-denied-{target}")
    write, row, data, codes = mixed_write(target)
    before = dict(type(row).objects.filter(pk=row.pk).values().get())
    for code in codes:
        grant_operation(person, code)
    # Prime a prior successful capability snapshot before revoking its last action.
    assert services.business_authorization_summary(actor)["scopes"][codes[-1]] == "all"
    grant_operation(person, codes[-1], effect="deny")
    with pytest.raises(PermissionDenied):
        write(actor, data, row.pk)
    assert type(row).objects.filter(pk=row.pk).values().get() == before


def mixed_write(target):
    """Mutate unrelated rows so authority remains constant throughout the write."""
    if target == "person":
        row = Person.objects.create(employee_no="mixed-target", name="before")
        return (
            lambda actor, data, pk: hr_services.save_person(actor, data, person_id=pk),
            row,
            {"name": "after", "status": "INACTIVE"},
            ["hr.view_people", "hr.edit_person", "hr.set_person_status"],
        )
    company, _ = Organization.objects.get_or_create(
        organization_type="COMPANY",
        defaults={"organization_code": "C", "organization_name": "公司"},
    )
    parent = Organization.objects.create(
        organization_code="mixed-parent",
        organization_name="父部门",
        company=company,
        parent=company,
    )
    row = Organization.objects.create(
        organization_code="mixed-target",
        organization_name="before",
        company=company,
        parent=company,
    )
    if target == "department":
        return (
            save_department,
            row,
            {"organization_name": "after", "parent_id": parent.pk, "status": "INACTIVE"},
            [
                "organization.view_departments",
                "organization.edit_department",
                "organization.reparent_department",
                "organization.set_department_status",
            ],
        )
    position = Position.objects.create(
        position_code="mixed-position", position_name="before", company=company
    )
    return (
        save_position,
        position,
        {"position_name": "after", "status": "INACTIVE"},
        [
            "organization.view_positions",
            "organization.edit_position",
            "organization.set_position_status",
        ],
    )
