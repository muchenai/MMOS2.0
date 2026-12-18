from datetime import UTC, datetime

import pytest
from django.contrib.auth.models import Permission
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from modules.annotation import services as annotation_services
from modules.annotation.models import (
    Customer,
    CustomerCompany,
    CustomerContact,
    Project,
    ProjectInitiationRequest,
    ProjectRequirement,
)
from modules.audit import services as audit_services
from modules.audit.models import AuditEvent
from modules.hr.models import Person
from modules.iam import services as iam_services
from modules.iam.finance_field_catalog import FINANCE_FIELDS
from modules.iam.models import FeishuIdentity, LoginGrant, User
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db


def _login_client(client, user):
    client.force_login(user)
    session = client.session
    identity = FeishuIdentity.objects.filter(user=user).first()
    if identity is not None:
        session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = user.auth_version
    session.save()


def _save_auth(admin, **data):
    data.setdefault("reason", "缺陷回归测试")
    preview = iam_services.authorization_preview(admin, data)
    return iam_services.authorization_save(
        admin, {**data, "preview_token": preview["preview_token"]}
    )


def test_bug_sys_001_authorization_state_filters_deleted_and_blocks_company_root():
    admin = User.objects.create(username="sys001_admin", is_superuser=True)
    company, _ = Organization.objects.get_or_create(
        organization_type="COMPANY",
        defaults={
            "organization_code": "COMP01",
            "organization_name": "总公司",
            "status": "ACTIVE",
        },
    )
    active_dept = Organization.objects.create(
        organization_code="DEPT01",
        organization_name="标注交付部",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
        status="ACTIVE",
    )
    deleted_dept = Organization.objects.create(
        organization_code="DEPT_DEL",
        organization_name="已删部门",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
        status="ACTIVE",
        deleted_at=timezone.now(),
    )
    # Position whose department is active_dept while organization points to company.
    active_pos = Position.objects.create(
        position_code="POS01",
        position_name="项目经理",
        company=company,
        organization=company,
        department=active_dept,
        status="ACTIVE",
    )
    fallback_pos = Position.objects.create(
        position_code="POS02",
        position_name="质检专员",
        company=company,
        organization=active_dept,
        department=None,
        status="ACTIVE",
    )
    deleted_pos = Position.objects.create(
        position_code="POS_DEL",
        position_name="已删职位",
        company=company,
        organization=active_dept,
        department=active_dept,
        status="ACTIVE",
        deleted_at=timezone.now(),
    )

    state = iam_services.authorization_state(admin)
    dept_map = {row["id"]: row for row in state["departments"]}
    pos_map = {row["id"]: row for row in state["positions"]}

    assert company.pk in dept_map
    assert dept_map[company.pk]["organization_type"] == "COMPANY"
    assert active_dept.pk in dept_map
    assert dept_map[active_dept.pk]["organization_type"] == "DEPARTMENT"
    assert deleted_dept.pk not in dept_map

    assert active_pos.pk in pos_map
    assert pos_map[active_pos.pk]["department_id"] == active_dept.pk
    assert fallback_pos.pk in pos_map
    assert pos_map[fallback_pos.pk]["department_id"] == active_dept.pk
    assert deleted_pos.pk not in pos_map

    role = _save_auth(
        admin,
        kind="role",
        name="SYS001测试角色",
        permission_codes=["annotation.view_project", "hr.view_people"],
    )
    # Reject company root as target department
    with pytest.raises(HttpError, match="公司根节点"):
        iam_services.authorization_preview(
            admin,
            {
                "kind": "binding",
                "role_id": role["id"],
                "target_type": "department",
                "department_id": company.pk,
                "reason": "禁止授权给公司根节点",
            },
        )
    # Reject soft-deleted department
    with pytest.raises(HttpError, match="已删除"):
        iam_services.authorization_preview(
            admin,
            {
                "kind": "binding",
                "role_id": role["id"],
                "target_type": "department",
                "department_id": deleted_dept.pk,
                "reason": "禁止授权给已删除部门",
            },
        )
    # Reject soft-deleted position
    with pytest.raises(HttpError, match="已删除"):
        iam_services.authorization_preview(
            admin,
            {
                "kind": "binding",
                "role_id": role["id"],
                "target_type": "department_position",
                "department_id": active_dept.pk,
                "position_id": deleted_pos.pk,
                "reason": "禁止授权给已删除职位",
            },
        )
    # Reject company root or soft-deleted department in scope department_ids
    for invalid_dept_id in (company.pk, deleted_dept.pk):
        with pytest.raises(HttpError, match="范围目标不合法"):
            iam_services.authorization_preview(
                admin,
                {
                    "kind": "binding",
                    "role_id": role["id"],
                    "target_type": "department_position",
                    "department_id": active_dept.pk,
                    "position_id": active_pos.pk,
                    "scopes": [
                        {
                            "permission_code": "hr.view_people",
                            "scope": "departments",
                            "department_ids": [invalid_dept_id],
                        }
                    ],
                    "reason": "禁止范围选择公司根节点或已删除部门",
                },
            )
    # Valid department + position preview with active department scope succeeds
    valid_preview = iam_services.authorization_preview(
        admin,
        {
            "kind": "binding",
            "role_id": role["id"],
            "target_type": "department_position",
            "department_id": active_dept.pk,
            "position_id": active_pos.pk,
            "scopes": [
                {
                    "permission_code": "hr.view_people",
                    "scope": "departments",
                    "department_ids": [active_dept.pk],
                }
            ],
            "reason": "有效部门职位授权",
        },
    )
    assert valid_preview["preview_token"]


def test_sys_s2_readonly_authorization_state_minimizes_people_legacy_and_events():
    admin = User.objects.create(username="syss2_admin", is_superuser=True)
    dept = Organization.objects.create(
        organization_code="S2DEPT",
        organization_name="测试部门",
        organization_type="DEPARTMENT",
        status="ACTIVE",
    )
    pos = Position.objects.create(
        position_code="S2POS",
        position_name="测试岗位",
        organization=dept,
        department=dept,
        status="ACTIVE",
    )
    bound_person = Person.objects.create(
        employee_no="E-BOUND", name="已授权人员", organization=dept, position=pos
    )
    unreferenced_person = Person.objects.create(
        employee_no="E-SECRET", name="未引用员工", organization=dept, position=pos
    )
    attach_company_fixture(bound_person)
    attach_company_fixture(unreferenced_person)

    role = _save_auth(
        admin,
        kind="role",
        name="S2角色",
        permission_codes=["annotation.view_project"],
    )
    _save_auth(
        admin,
        kind="binding",
        role_id=role["id"],
        target_type="person",
        person_id=bound_person.pk,
        scopes=[{"permission_code": "annotation.view_project", "scope": "self"}],
    )

    readonly_user = User.objects.create(username="syss2_readonly")
    readonly_user.user_permissions.add(
        Permission.objects.get(codename="view_permission_management")
    )
    readonly_user = User.objects.get(pk=readonly_user.pk)

    readonly_state = iam_services.authorization_state(readonly_user)
    people_by_id = {row["id"]: row for row in readonly_state["people"]}
    assert bound_person.pk in people_by_id
    assert unreferenced_person.pk not in people_by_id
    assert people_by_id[bound_person.pk]["name"] == "已授权人员"
    assert people_by_id[bound_person.pk]["employee_no"] is None
    assert people_by_id[bound_person.pk]["department_id"] is None
    assert readonly_state["legacy"] == []
    assert readonly_state["events"] == []

    # Granting hr.view_people + audit.view_all_audit_events restores scoped fields/events
    readonly_user.user_permissions.add(
        Permission.objects.get(content_type__app_label="hr", codename="view_people"),
        Permission.objects.get(content_type__app_label="audit", codename="view_all_audit_events"),
    )
    readonly_user = User.objects.get(pk=readonly_user.pk)
    enriched_state = iam_services.authorization_state(readonly_user)
    enriched_by_id = {row["id"]: row for row in enriched_state["people"]}
    assert enriched_by_id[bound_person.pk]["employee_no"] == "E-BOUND"
    assert enriched_by_id[bound_person.pk]["department_id"] == dept.pk
    assert enriched_state["legacy"] == []
    assert len(enriched_state["events"]) >= 2

    # Superuser still gets full data including unreferenced people, legacy users, and events
    admin_state = iam_services.authorization_state(admin)
    admin_people_ids = {row["id"] for row in admin_state["people"]}
    assert {bound_person.pk, unreferenced_person.pk}.issubset(admin_people_ids)
    assert len(admin_state["legacy"]) >= 1
    assert len(admin_state["events"]) >= 2


def test_bug_cust_006_customer_search_matches_company_full_name_and_taxpayer_with_field_gates(
    settings,
):
    actor, person = create_ready_actor(settings)
    activate_granular_permissions()
    for code in (
        "annotation.view_customers",
        "iam.access_finance",
    ):
        grant_operation(person, code)
    for field in FINANCE_FIELDS["customer"].values():
        for action in field.actions:
            grant_operation(person, field.code(action))

    target = Customer.objects.create(customer_code="KH001", customer_name="星海客户")
    other = Customer.objects.create(customer_code="KH002", customer_name="其他客户")
    CustomerCompany.objects.create(
        customer=target,
        company_code="ZT000101",
        short_name="星海主体简称",
        full_name="星海智能数据科技有限公司",
        taxpayer_id="91310000MA1FL8888X",
    )
    CustomerCompany.objects.create(
        customer=other,
        company_code="ZT000102",
        short_name="其他主体",
        full_name="其他科技有限公司",
        taxpayer_id="91310000MA1FL9999Y",
    )

    # Full finance access: matches company full_name, short_name, company_code, and taxpayer_id
    for term in ("星海智能数据科技有限公司", "星海主体简称", "ZT000101", "MA1FL8888X"):
        res = annotation_services.customers(actor, search=term)
        assert [row["customer_id"] for row in res["items"]] == [target.pk], term

    # Summary endpoint matches company full_name/short_name/code, NEVER taxpayer_id
    assert [
        row["customer_id"]
        for row in annotation_services.customer_summary(actor, search="星海智能数据科技有限公司")[
            "items"
        ]
    ] == [target.pk]
    assert annotation_services.customer_summary(actor, search="MA1FL8888X")["count"] == 0

    # Deny taxpayer_id & customer_full_name read -> search must NOT leak matches via those fields
    grant_operation(person, "iam.fin_customer_taxpayer_id_view", effect="deny")
    grant_operation(person, "iam.fin_customer_taxpayer_id_mask", effect="deny")
    grant_operation(person, "iam.fin_customer_customer_full_name_view", effect="deny")

    assert annotation_services.customers(actor, search="MA1FL8888X")["count"] == 0
    assert annotation_services.customers(actor, search="星海智能数据科技有限公司")["count"] == 0
    found = annotation_services.customers(actor, search="星海客户")["items"]
    assert [row["customer_id"] for row in found] == [target.pk]


def test_bug_cust_007_taxpayer_id_trim_length_and_chinese_reference_labels(settings):
    actor, person = create_ready_actor(settings)
    actor.user_permissions.add(Permission.objects.get(codename="manage_customers"))
    customer = Customer.objects.create(customer_code="KH007", customer_name="主体客户")
    other_customer = Customer.objects.create(customer_code="KH008", customer_name="目标客户")

    # Trims whitespace on create and enforces 6-32 chars
    with pytest.raises(HttpError) as short_exc:
        annotation_services.save_customer_company(
            actor,
            {
                "customer_id": customer.pk,
                "short_name": "短税号主体",
                "full_name": "短税号主体有限公司",
                "taxpayer_id": "  12345  ",
            },
        )
    assert short_exc.value.status_code == 422

    with pytest.raises(HttpError) as long_exc:
        annotation_services.save_customer_company(
            actor,
            {
                "customer_id": customer.pk,
                "short_name": "长税号主体",
                "full_name": "长税号主体有限公司",
                "taxpayer_id": "A" * 33,
            },
        )
    assert long_exc.value.status_code == 422

    created = annotation_services.save_customer_company(
        actor,
        {
            "customer_id": customer.pk,
            "short_name": "正常主体",
            "full_name": "正常主体有限公司",
            "taxpayer_id": "  ABC-12  ",
        },
    )
    assert created["taxpayer_id"] == "ABC-12"

    updated = annotation_services.save_customer_company(
        actor,
        {"version": created["version"], "taxpayer_id": f"  {'B' * 32}  "},
        company_id=created["company_id"],
    )
    assert updated["taxpayer_id"] == "B" * 32

    # Reference errors must use Chinese module labels and never expose Django model labels
    company_obj = CustomerCompany.objects.get(pk=created["company_id"])
    requirement = ProjectRequirement.objects.create(name="需求007", customer=customer)
    Project.objects.create(
        project_code="P007",
        project_name="关联项目007",
        customer=customer,
        company=company_obj,
        pm=person,
        requirement=requirement,
        is_legacy=False,
    )
    CustomerContact.objects.create(
        customer=customer,
        company=company_obj,
        name="张联系人",
    )
    ProjectInitiationRequest.objects.create(
        details={"company_snapshot": {"company_id": company_obj.pk}}
    )

    with pytest.raises(HttpError) as delete_exc:
        annotation_services.delete_customer_company(
            actor, company_obj.pk, {"version": updated["version"]}
        )
    assert delete_exc.value.status_code == 409
    message = str(delete_exc.value.message)
    assert "项目" in message
    assert "客户联系人" in message
    assert "立项申请" in message
    assert "annotation." not in message

    with pytest.raises(HttpError) as reparent_exc:
        annotation_services.save_customer_company(
            actor,
            {"version": updated["version"], "customer_id": other_customer.pk},
            company_id=company_obj.pk,
        )
    assert reparent_exc.value.status_code == 409
    assert "annotation." not in str(reparent_exc.value.message)


def test_bug_sys_008_security_events_filters_timezone_validation_and_scope(settings, client):
    admin, _ = create_ready_actor(settings, suffix="audadm")
    admin.is_superuser = True
    admin.save(update_fields=["is_superuser"])

    alice, alice_person = create_ready_actor(settings, suffix="alice")
    bob, bob_person = create_ready_actor(settings, suffix="bob")
    alice_person.name = "爱丽丝"
    alice_person.employee_no = "E-ALICE"
    alice_person.save(update_fields=["name", "employee_no"])
    LoginGrant.objects.filter(user=alice).update(display_name="爱丽丝显示名", employee_no="E-ALICE")
    bob_person.name = "鲍勃"
    bob_person.save(update_fields=["name"])
    LoginGrant.objects.filter(user=bob).update(display_name="鲍勃")

    e1 = AuditEvent.objects.create(
        actor=alice,
        action="cli_consent",
        outcome="approved",
        request_id="11111111-1111-1111-1111-111111111111",
    )
    e2 = AuditEvent.objects.create(
        actor=alice,
        action="cli_plan_created",
        outcome="22222222-2222-2222-2222-222222222222",
        request_id="22222222-2222-2222-2222-222222222222",
    )
    e3 = AuditEvent.objects.create(
        actor=None,
        action="login_failed",
        outcome="invalid",
        request_id="33333333-3333-3333-3333-333333333333",
    )
    e4 = AuditEvent.objects.create(
        actor=bob,
        action="cli_consent",
        outcome="denied",
        request_id="44444444-4444-4444-4444-444444444444",
    )
    # 2026-10-08T16:30:00Z is 2026-10-09 00:30:00 Asia/Shanghai
    AuditEvent.objects.filter(pk=e1.pk).update(created_at=datetime(2026, 10, 8, 10, 0, tzinfo=UTC))
    AuditEvent.objects.filter(pk=e2.pk).update(created_at=datetime(2026, 10, 8, 16, 30, tzinfo=UTC))
    AuditEvent.objects.filter(pk=e3.pk).update(created_at=datetime(2026, 10, 9, 5, 0, tzinfo=UTC))
    AuditEvent.objects.filter(pk=e4.pk).update(created_at=datetime(2026, 10, 10, 1, 0, tzinfo=UTC))

    _login_client(client, admin)

    # Filter by actor (display_name / employee_no / system null-actor)
    by_name = client.get("/api/v1/audit/security-events", {"actor": "爱丽丝"})
    assert by_name.status_code == 200
    assert {row["id"] for row in by_name.json()["items"]} == {e1.pk, e2.pk}

    by_emp = client.get("/api/v1/audit/security-events", {"actor": "E-ALICE"})
    assert {row["id"] for row in by_emp.json()["items"]} == {e1.pk, e2.pk}

    by_system = client.get("/api/v1/audit/security-events", {"actor": "系统"})
    assert [row["id"] for row in by_system.json()["items"]] == [e3.pk]

    # Filter by action
    by_action = client.get("/api/v1/audit/security-events", {"action": "cli_consent"})
    assert {row["id"] for row in by_action.json()["items"]} == {e1.pk, e4.pk}

    # Filter by outcome: success vs failure
    by_success = client.get("/api/v1/audit/security-events", {"outcome": "success"})
    assert {row["id"] for row in by_success.json()["items"]} >= {e1.pk, e2.pk}
    assert e3.pk not in {row["id"] for row in by_success.json()["items"]}
    assert e4.pk not in {row["id"] for row in by_success.json()["items"]}

    by_failure = client.get("/api/v1/audit/security-events", {"outcome": "failure"})
    assert {row["id"] for row in by_failure.json()["items"]} == {e3.pk, e4.pk}

    # Beijing timezone date boundaries: e2 (2026-10-08T16:30Z) belongs to 2026-10-09 CST
    cst_oct9 = client.get(
        "/api/v1/audit/security-events",
        {"date_from": "2026-10-09", "date_to": "2026-10-09"},
    )
    assert {row["id"] for row in cst_oct9.json()["items"]} == {e2.pk, e3.pk}

    cst_oct8 = client.get(
        "/api/v1/audit/security-events",
        {"date_from": "2026-10-08", "date_to": "2026-10-08"},
    )
    assert [row["id"] for row in cst_oct8.json()["items"]] == [e1.pk]

    last_day = client.get(
        "/api/v1/audit/security-events",
        {"date_from": "2026-10-09", "date_to": "9999-12-31", "action": "cli_consent"},
    )
    assert last_day.status_code == 200
    assert [row["id"] for row in last_day.json()["items"]] == [e4.pk]

    # Reversed date range rejected with 422
    bad_range = client.get(
        "/api/v1/audit/security-events",
        {"date_from": "2026-10-10", "date_to": "2026-10-08"},
    )
    assert bad_range.status_code == 422

    # Scope enforcement BEFORE filtering: self-only user cannot query Bob's events via actor filter
    alice.user_permissions.add(Permission.objects.get(codename="view_auditevent"))
    alice = User.objects.get(pk=alice.pk)
    scoped = audit_services.security_event_page(alice, actor_search="鲍勃")
    assert scoped["total"] == 0
    assert scoped["items"] == []
