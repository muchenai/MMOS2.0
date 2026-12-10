"""Authorization projections must stay bounded as real grants and users grow."""

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.hr.models import Person
from modules.iam import services
from modules.iam.models import (
    AuthorizationBinding,
    LoginGrant,
    PermissionScope,
    RoleProfile,
    User,
)
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return User.objects.create(username="projection-admin", is_superuser=True)


def add_grants(index):
    department = Organization.objects.create(
        organization_code=f"projection-{index}", organization_name=f"部门{index}"
    )
    person = Person.objects.create(employee_no=f"projection-{index}", name=f"人员{index}")
    group = Group.objects.create(name=f"projection-group-{index}")
    view = Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    change = Permission.objects.get(content_type__app_label="annotation", codename="change_project")
    group.permissions.add(view)
    role = RoleProfile.objects.create(group=group, description=f"角色{index}")
    role.permissions.add(view, change)
    binding = AuthorizationBinding.objects.create(
        role=role, target_type="person", person=person, reason="范围投影"
    )
    people_scope = PermissionScope.objects.create(binding=binding, permission=view, scope="people")
    people_scope.people.add(person)
    department_scope = PermissionScope.objects.create(
        binding=binding, permission=change, scope="departments"
    )
    department_scope.departments.add(department)
    exception = PermissionScope.objects.create(
        person=person, permission=view, scope="self", effect="deny", reason="例外投影"
    )
    user = User.objects.create(username=f"projection-user-{index}")
    user.groups.add(group)
    user.user_permissions.add(change)
    LoginGrant.objects.create(
        user=user,
        tenant_key="projection-tenant",
        employee_no=person.employee_no,
        display_name=person.name,
    )
    return role, binding, exception, person, department, user


def test_state_queries_do_not_grow_with_roles_scopes_and_users(admin):
    add_grants(0)
    with CaptureQueriesContext(connection) as first:
        initial = services.authorization_state(admin)
    for index in range(1, 5):
        add_grants(index)
    with CaptureQueriesContext(connection) as expanded:
        result = services.authorization_state(admin)
    assert len(result["roles"]) == len(initial["roles"]) + 4
    assert len(result["bindings"]) == len(initial["bindings"]) + 4
    assert len(result["exceptions"]) == len(initial["exceptions"]) + 4
    assert len(result["legacy"]) == len(initial["legacy"]) + 4
    assert len(expanded) <= len(first)
    assert len(expanded) <= 30


def test_legacy_page_queries_do_not_grow_with_users(admin):
    for index in range(5):
        add_grants(index)
    with CaptureQueriesContext(connection) as first:
        initial = services.authorization_legacy(admin, "projection-user-", limit=1)
    with CaptureQueriesContext(connection) as expanded:
        result = services.authorization_legacy(admin, "projection-user-", limit=5)
    assert initial["count"] == result["count"] == 5
    assert len(initial["items"]) == 1
    assert len(result["items"]) == 5
    assert len(expanded) <= len(first)
    assert len(expanded) <= 12


def test_state_preserves_role_binding_and_exception_projection(admin):
    role, binding, exception, person, department, _ = add_grants(0)
    result = services.authorization_state(admin)
    assert next(row for row in result["roles"] if row["id"] == role.pk) == {
        "id": role.pk,
        "name": "projection-group-0",
        "description": "角色0",
        "is_active": True,
        "permission_codes": ["annotation.change_project", "annotation.view_project"],
        "version": 1,
    }
    assert next(row for row in result["bindings"] if row["id"] == binding.pk) == {
        "kind": "binding",
        "is_legacy_source": False,
        "id": binding.pk,
        "role_id": role.pk,
        "target_type": "person",
        "department_id": None,
        "position_id": None,
        "person_id": person.pk,
        "include_descendants": False,
        "is_active": True,
        "valid_from": None,
        "valid_until": None,
        "scopes": [
            {
                "permission_code": "annotation.view_project",
                "scope": "people",
                "department_ids": [],
                "person_ids": [person.pk],
            },
            {
                "permission_code": "annotation.change_project",
                "scope": "departments",
                "department_ids": [department.pk],
                "person_ids": [],
            },
        ],
        "reason": "范围投影",
    }
    assert next(row for row in result["exceptions"] if row["id"] == exception.pk) == {
        "kind": "exception",
        "is_legacy_source": False,
        "id": exception.pk,
        "person_id": person.pk,
        "is_active": True,
        "effect": "deny",
        "valid_from": None,
        "valid_until": None,
        "scopes": [
            {
                "permission_code": "annotation.view_project",
                "scope": "self",
                "department_ids": [],
                "person_ids": [],
            }
        ],
        "reason": "例外投影",
    }


def test_legacy_permissions_preserve_inactive_superuser_and_fresh_revocation(admin):
    _, _, _, _, _, user = add_grants(0)
    first_group = Group.objects.create(name="A-first")
    user.groups.add(first_group)
    inactive = User.objects.create(username="projection-user-inactive", is_active=False)
    inactive.user_permissions.set(user.user_permissions.all())
    superuser = User.objects.create(username="projection-user-super", is_superuser=True)
    User.objects.create(
        username="projection-user-disabled-super", is_superuser=True, is_active=False
    )
    all_permissions = sorted(
        f"{app}.{name}"
        for app, name in Permission.objects.values_list("content_type__app_label", "codename")
    )
    for rows in (
        services.authorization_legacy(admin, "projection-user-")["items"],
        services.authorization_state(admin)["legacy"],
    ):
        by_id = {row["user_id"]: row for row in rows}
        assert by_id[user.pk] == {
            "user_id": user.pk,
            "username": user.username,
            "display_name": "人员0",
            "is_active": True,
            "is_superuser": False,
            "groups": ["projection-group-0", "A-first"],
            "permissions": ["annotation.change_project", "annotation.view_project"],
        }
        assert by_id[inactive.pk]["permissions"] == []
        assert by_id[superuser.pk]["permissions"] == all_permissions
        assert (
            next(row for row in rows if row["username"] == "projection-user-disabled-super")[
                "permissions"
            ]
            == []
        )
    user.user_permissions.clear()
    user.groups.clear()
    fresh = services.authorization_legacy(admin, "projection-user-0")["items"][0]
    assert fresh["permissions"] == []
    assert fresh["groups"] == []


def test_targeted_evaluation_context_skips_unrelated_people_and_bindings(admin, settings):
    from datetime import timedelta

    from django.utils import timezone

    from modules.hr.models import EmploymentAssignment
    from modules.iam.models import FeishuIdentity, UserPersonLink
    from modules.iam.use_cases.authorization import evaluation_context, explanation
    from modules.iam.use_cases.business_authorization import business_explanation
    from modules.organization.models import Position

    settings.FEISHU_CLIENT_ID = "targeted-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["targeted-tenant"]
    now = timezone.now()
    today = timezone.localdate(now)

    company = Organization.objects.create(
        organization_code="TARGET-CO",
        organization_name="目标公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    parent_dept = Organization.objects.create(
        organization_code="TARGET-ROOT",
        organization_name="总部",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
        status="ACTIVE",
    )
    child_dept = Organization.objects.create(
        organization_code="TARGET-SUB",
        organization_name="交付一组",
        organization_type="DEPARTMENT",
        company=company,
        parent=parent_dept,
        status="ACTIVE",
    )
    other_dept = Organization.objects.create(
        organization_code="TARGET-OTHER",
        organization_name="财务部",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
        status="ACTIVE",
    )
    pos = Position.objects.create(
        position_code="TARGET-POS", position_name="PM", company=company, status="ACTIVE"
    )
    grand_mgr = Person.objects.create(
        employee_no="T-GM", name="总监", company=company, organization=parent_dept
    )
    mgr = Person.objects.create(
        employee_no="T-MGR",
        name="主管",
        company=company,
        organization=parent_dept,
        manager=grand_mgr,
    )
    target = Person.objects.create(
        employee_no="T-EMP",
        name="目标员工",
        company=company,
        organization=child_dept,
        position=pos,
        manager=mgr,
    )
    scoped_target = Person.objects.create(
        employee_no="T-SCOPED", name="范围人员", company=company, organization=other_dept
    )
    EmploymentAssignment.objects.create(
        person=target,
        company=company,
        organization=child_dept,
        position=pos,
        manager=mgr,
        is_primary=True,
        status="ACTIVE",
        effective_from=today,
    )
    user = User.objects.create(username="targeted-emp")
    UserPersonLink.objects.create(user=user, person=target, created_by=admin)
    LoginGrant.objects.create(
        user=user, tenant_key="targeted-tenant", employee_no="T-EMP", display_name="目标员工"
    )
    FeishuIdentity.objects.create(
        user=user,
        app_id="targeted-app",
        tenant_key="targeted-tenant",
        employee_no="T-EMP",
        open_id="open-t-emp",
        union_id="union-t-emp",
    )

    # Create unrelated people and unrelated heavy bindings.
    unrelated = [
        Person.objects.create(
            employee_no=f"T-UNREL-{i}",
            name=f"无关人员{i}",
            company=company,
            organization=other_dept,
        )
        for i in range(25)
    ]
    view_people = Permission.objects.get(content_type__app_label="hr", codename="view_people")
    view_project = Permission.objects.get(
        content_type__app_label="annotation", codename="view_project"
    )
    active_group = Group.objects.create(name="targeted-dept-role")
    active_role = RoleProfile.objects.create(group=active_group)
    active_role.permissions.add(view_people, view_project)
    matched_binding = AuthorizationBinding.objects.create(
        role=active_role,
        target_type="department",
        department=parent_dept,
        include_descendants=True,
        reason="上级部门继承",
    )
    people_scope = PermissionScope.objects.create(
        binding=matched_binding, permission=view_people, scope="people"
    )
    people_scope.people.add(scoped_target)
    PermissionScope.objects.create(binding=matched_binding, permission=view_project, scope="self")

    expired_binding = AuthorizationBinding.objects.create(
        role=active_role,
        target_type="person",
        person=target,
        valid_until=now - timedelta(days=1),
        reason="已过期",
    )
    PermissionScope.objects.create(binding=expired_binding, permission=view_project, scope="all")

    other_group = Group.objects.create(name="targeted-other-role")
    other_role = RoleProfile.objects.create(group=other_group)
    other_role.permissions.add(view_project)
    other_binding = AuthorizationBinding.objects.create(
        role=other_role, target_type="person", person=unrelated[0], reason="他人绑定"
    )
    PermissionScope.objects.create(binding=other_binding, permission=view_project, scope="all")

    # Active superuser skips binding and scope reads altogether in runtime mode.
    super_person = Person.objects.create(
        employee_no="T-SUPER", name="超管", company=company, organization=parent_dept
    )
    super_user = User.objects.create(username="targeted-super", is_superuser=True)
    UserPersonLink.objects.create(user=super_user, person=super_person, created_by=admin)
    LoginGrant.objects.create(
        user=super_user, tenant_key="targeted-tenant", employee_no="T-SUPER", display_name="超管"
    )
    FeishuIdentity.objects.create(
        user=super_user,
        app_id="targeted-app",
        tenant_key="targeted-tenant",
        employee_no="T-SUPER",
        open_id="open-t-super",
        union_id="union-t-super",
    )

    # Targeted runtime evaluation loads only target + manager chain + scope.people, never all 25.
    targeted = evaluation_context(now, person_id=target.pk)
    full = evaluation_context(now)

    def _normalize(result):
        return {
            **result,
            "operations": sorted(result["operations"], key=lambda row: row["permission_code"]),
        }

    assert set(targeted["people"]) == {target.pk, mgr.pk, grand_mgr.pk, scoped_target.pk}
    assert {b.pk for b in targeted["bindings"]} == {matched_binding.pk}
    assert _normalize(explanation(target, now, targeted)) == _normalize(
        explanation(target, now, full)
    )
    assert _normalize(business_explanation(target, now, targeted)) == _normalize(
        business_explanation(target, now, full)
    )

    # Diagnostic mode keeps expired/inactive candidate bindings for diagnosis_sources.
    diagnostic = evaluation_context(now, person_id=target.pk, include_diagnostic_sources=True)
    assert {b.pk for b in diagnostic["bindings"]} == {matched_binding.pk, expired_binding.pk}

    with CaptureQueriesContext(connection) as super_queries:
        super_ctx = evaluation_context(now, person_id=super_person.pk)
    assert super_ctx["bindings"] == []
    assert super_ctx["exceptions"] == []
    assert not any("authorizationbinding" in q["sql"].lower() for q in super_queries)
    assert not any("permissionscope" in q["sql"].lower() for q in super_queries)
    assert _normalize(business_explanation(super_person, now, super_ctx)) == _normalize(
        business_explanation(super_person, now, full)
    )
    assert _normalize(explanation(super_person, now, super_ctx)) == _normalize(
        explanation(super_person, now, full)
    )


def test_authorization_preview_save_and_delete_queries_stay_bounded(admin, settings):
    from modules.iam.permission_catalog import CATALOG, PERMISSION_CATALOG
    from modules.iam.use_cases.pending_permissions import pending

    settings.FEISHU_CLIENT_ID = "perf-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["perf-tenant"]
    # Unrelated people should never inflate preview queries for targeted grants.
    for idx in range(25):
        Person.objects.create(employee_no=f"BOUND-NOISE-{idx}", name=f"无关人员{idx}")
    targets = [
        Person.objects.create(employee_no=f"BOUND-T-{idx}", name=f"目标人员{idx}")
        for idx in range(8)
    ]
    grantable = [
        code for code in CATALOG if not PERMISSION_CATALOG[code].deprecated and not pending(code)
    ]
    small_codes = grantable[:5]
    large_codes = grantable[:45]
    assert len(large_codes) == 45

    def scope_rows(codes):
        return [
            {
                "permission_code": code,
                "scope": CATALOG[code][1][0],
                "department_ids": [],
                "person_ids": [],
            }
            for code in codes
        ]

    # 1. Creating a role with 5 vs 45 permissions must keep preview/save SQL constant.
    with CaptureQueriesContext(connection) as small_role_prev_q:
        small_role_prev = services.authorization_preview(
            admin,
            {
                "kind": "role",
                "name": "小权限角色",
                "permission_codes": small_codes,
                "reason": "性能基线",
            },
        )
    assert small_role_prev["affected_count"] == 0
    with CaptureQueriesContext(connection) as large_role_prev_q:
        large_role_prev = services.authorization_preview(
            admin,
            {
                "kind": "role",
                "name": "大权限角色",
                "permission_codes": large_codes,
                "reason": "性能基线",
            },
        )
    assert large_role_prev["affected_count"] == 0
    assert len(large_role_prev_q) <= len(small_role_prev_q) + 2
    assert len(large_role_prev_q) <= 35

    with CaptureQueriesContext(connection) as large_role_save_q:
        role_saved = services.authorization_save(
            admin,
            {
                "kind": "role",
                "name": "大权限角色",
                "permission_codes": large_codes,
                "reason": "性能基线",
                "preview_token": large_role_prev["preview_token"],
            },
        )
    assert len(large_role_save_q) <= 40

    # 2. Batch person binding: 1 person x 5 scopes vs 7 people x 45 scopes (=315 scopes).
    small_bind_payload = {
        "kind": "binding",
        "role_id": role_saved["id"],
        "target_type": "person",
        "person_ids": [targets[0].pk],
        "scopes": scope_rows(small_codes),
        "reason": "单人小批量",
    }
    with CaptureQueriesContext(connection) as small_bind_prev_q:
        small_bind_prev = services.authorization_preview(admin, small_bind_payload)
    with CaptureQueriesContext(connection) as small_bind_save_q:
        services.authorization_save(
            admin, {**small_bind_payload, "preview_token": small_bind_prev["preview_token"]}
        )

    large_bind_payload = {
        "kind": "binding",
        "role_id": role_saved["id"],
        "target_type": "person",
        "person_ids": [p.pk for p in targets[1:]],
        "scopes": scope_rows(large_codes),
        "reason": "多人大批量",
    }
    with CaptureQueriesContext(connection) as large_bind_prev_q:
        large_bind_prev = services.authorization_preview(admin, large_bind_payload)
    assert len(large_bind_prev_q) <= len(small_bind_prev_q) + 4
    assert len(large_bind_prev_q) <= 75

    with CaptureQueriesContext(connection) as large_bind_save_q:
        large_bind_saved = services.authorization_save(
            admin, {**large_bind_payload, "preview_token": large_bind_prev["preview_token"]}
        )
    assert len(large_bind_save_q) <= len(small_bind_save_q) + 4
    assert len(large_bind_save_q) <= 45
    assert PermissionScope.objects.filter(binding__role_id=role_saved["id"]).count() == (
        len(small_codes) + len(targets[1:]) * len(large_codes)
    )

    # 3. Role sync adding 15 new permissions to all 8 bindings stays bounded in SQL count.
    extra_codes = grantable[45:60]
    assert len(extra_codes) == 15
    sync_payload = {
        "kind": "role",
        "id": role_saved["id"],
        "name": "大权限角色",
        "permission_codes": [*large_codes, *extra_codes],
        "sync_existing_bindings": True,
        "sync_scopes": scope_rows(extra_codes),
        "reason": "批量同步新增权限",
    }
    with CaptureQueriesContext(connection) as sync_prev_q:
        sync_prev = services.authorization_preview(admin, sync_payload)
    assert len(sync_prev_q) <= 85
    with CaptureQueriesContext(connection) as sync_save_q:
        services.authorization_save(
            admin, {**sync_payload, "preview_token": sync_prev["preview_token"]}
        )
    assert len(sync_save_q) <= 55

    # 4. Deleting a 60-scope binding keeps preview/delete SQL bounded.
    delete_payload = {
        "kind": "binding",
        "id": large_bind_saved["id"],
        "reason": "撤销大授权",
    }
    with CaptureQueriesContext(connection) as del_prev_q:
        del_prev = services.authorization_delete_preview(admin, delete_payload)
    assert len(del_prev_q) <= 120
    with CaptureQueriesContext(connection) as del_save_q:
        services.authorization_delete(
            admin, {**delete_payload, "preview_token": del_prev["preview_token"]}
        )
    assert len(del_save_q) <= 120


def test_targeted_preview_matches_full_population_for_departments_and_exceptions(admin, settings):
    from django.utils import timezone

    from modules.hr.models import EmploymentAssignment
    from modules.iam.models import BusinessPermissionCutover, FeishuIdentity, UserPersonLink
    from modules.iam.use_cases.authorization import (
        batch_evaluation_context,
        explanation,
        mutate,
    )
    from modules.organization.models import Position

    settings.FEISHU_CLIENT_ID = "equiv-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["equiv-tenant"]
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    today = timezone.localdate(timezone.now())
    company = Organization.objects.create(
        organization_code="EQ-CO",
        organization_name="等价公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    parent_dept = Organization.objects.create(
        organization_code="EQ-P",
        organization_name="父部门",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
        status="ACTIVE",
    )
    child_dept = Organization.objects.create(
        organization_code="EQ-C",
        organization_name="子部门",
        organization_type="DEPARTMENT",
        company=company,
        parent=parent_dept,
        status="ACTIVE",
    )
    pos = Position.objects.create(
        position_code="EQ-POS", position_name="PM", company=company, status="ACTIVE"
    )
    child_person = Person.objects.create(
        employee_no="EQ-1",
        name="子部门员工",
        company=company,
        organization=child_dept,
        position=pos,
    )
    other_person = Person.objects.create(
        employee_no="EQ-2", name="其他员工", company=company, organization=company
    )
    for person in (child_person, other_person):
        EmploymentAssignment.objects.create(
            person=person,
            company=company,
            organization=person.organization,
            position=pos if person == child_person else None,
            is_primary=True,
            status="ACTIVE",
            effective_from=today,
        )
        u = User.objects.create(username=f"eq-{person.employee_no}")
        UserPersonLink.objects.create(user=u, person=person, created_by=admin)
        LoginGrant.objects.create(
            user=u,
            tenant_key="equiv-tenant",
            employee_no=person.employee_no,
            display_name=person.name,
        )
        FeishuIdentity.objects.create(
            user=u,
            app_id="equiv-app",
            tenant_key="equiv-tenant",
            employee_no=person.employee_no,
            open_id=f"open-{person.employee_no}",
            union_id=f"union-{person.employee_no}",
        )

    role_prev = services.authorization_preview(
        admin,
        {
            "kind": "role",
            "name": "部门等价角色",
            "permission_codes": ["annotation.view_project"],
            "reason": "建立角色",
        },
    )
    role_id = services.authorization_save(
        admin,
        {
            "kind": "role",
            "name": "部门等价角色",
            "permission_codes": ["annotation.view_project"],
            "reason": "建立角色",
            "preview_token": role_prev["preview_token"],
        },
    )["id"]

    binding_payload = {
        "kind": "binding",
        "role_id": role_id,
        "target_type": "department",
        "department_id": parent_dept.pk,
        "include_descendants": True,
        "scopes": [
            {
                "permission_code": "annotation.view_project",
                "scope": "self",
                "department_ids": [],
                "person_ids": [],
            }
        ],
        "reason": "父部门含下级授权",
    }
    targeted_preview = services.authorization_preview(admin, binding_payload)
    assert targeted_preview["affected_count"] == 1
    assert [row["person_id"] for row in targeted_preview["changes"]] == [child_person.pk]

    # Compare directly against a full-population baseline simulation.
    from django.db import transaction

    now = timezone.now()
    all_people = list(Person.objects.order_by("pk"))
    before_ctx = batch_evaluation_context(now)
    before_ops = {p.pk: explanation(p, now, before_ctx)["operations"] for p in all_people}
    with transaction.atomic():
        from modules.iam.use_cases.authorization import validate_change

        mutate(validate_change(binding_payload), capture_audit=False)
        after_ctx = batch_evaluation_context(now)
        full_changes = [
            dict(
                person_id=p.pk,
                name=p.name,
                before=before_ops[p.pk],
                after=explanation(p, now, after_ctx)["operations"],
            )
            for p in all_people
        ]
        full_changes = [row for row in full_changes if row["before"] != row["after"]]
        transaction.set_rollback(True)
    assert targeted_preview["changes"] == full_changes


def test_authorization_state_flags_and_role_events_filter(admin):
    role_a_prev = services.authorization_preview(
        admin,
        {
            "kind": "role",
            "name": "事件筛选角色A",
            "permission_codes": ["annotation.view_project"],
            "reason": "角色A变更",
        },
    )
    role_a_id = services.authorization_save(
        admin,
        {
            "kind": "role",
            "name": "事件筛选角色A",
            "permission_codes": ["annotation.view_project"],
            "reason": "角色A变更",
            "preview_token": role_a_prev["preview_token"],
        },
    )["id"]
    role_b_prev = services.authorization_preview(
        admin,
        {
            "kind": "role",
            "name": "事件筛选角色B",
            "permission_codes": ["annotation.view_project"],
            "reason": "角色B变更",
        },
    )
    services.authorization_save(
        admin,
        {
            "kind": "role",
            "name": "事件筛选角色B",
            "permission_codes": ["annotation.view_project"],
            "reason": "角色B变更",
            "preview_token": role_b_prev["preview_token"],
        },
    )

    with CaptureQueriesContext(connection) as full_q:
        full_state = services.authorization_state(admin)
    with CaptureQueriesContext(connection) as light_q:
        light_state = services.authorization_state(
            admin, include_legacy=False, include_events=False
        )
    assert light_state["legacy"] == []
    assert light_state["events"] == []
    assert len(full_state["events"]) >= 2
    assert len(light_q) < len(full_q)

    role_a_events = services.authorization_events(admin, role_id=role_a_id)
    assert role_a_events["count"] == 1
    assert role_a_events["items"][0].reason == "角色A变更"
