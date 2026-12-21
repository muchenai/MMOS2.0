"""V1 public API behavior: SSO, explicit identity, ownership and transactions."""

from datetime import UTC

import pytest
from django.contrib.auth.models import Permission
from django.test import Client

from modules.hr.models import Person
from modules.iam.models import FeishuIdentity
from modules.iam.services import provision_access

BASE = "/api/v1/annotation-projects/"
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def sso(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "v1-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["v1-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def actor(number, *, admin=False, permissions=()):
    grant = provision_access(
        tenant_key="v1-tenant", employee_no=number, display_name=number, administrator=admin
    )
    for permission in permissions:
        app, codename = permission.split(".")
        grant.user.user_permissions.add(
            Permission.objects.get(content_type__app_label=app, codename=codename)
        )
    identity = FeishuIdentity.objects.create(
        user=grant.user,
        app_id="v1-test",
        tenant_key="v1-tenant",
        open_id=f"open-{number}",
        employee_no=number,
    )
    client = Client()
    client.force_login(grant.user)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = grant.user.auth_version
    session.save()
    return client, grant.user


def post(client, path, data):
    return client.post(path, data, content_type="application/json")


def patch(client, path, data):
    return client.patch(path, data, content_type="application/json")


@pytest.fixture
def admin():
    return actor("ADMIN", admin=True)[0]


@pytest.fixture
def setup_project(admin):
    # Legacy creation still requires a real current PMO assignment; superuser
    # status alone deliberately does not bypass the direct-initiation rule.
    from django.contrib.auth.models import Group
    from django.utils import timezone

    from modules.annotation.models import ProjectRequirement
    from modules.hr.models import EmploymentAssignment
    from modules.iam.models import RoleProfile, User
    from modules.iam.services import initialize_pmo_policy, link_person

    administrator = User.objects.get(pk=admin.session["_auth_user_id"])
    administrator_person = Person.objects.create(employee_no="ADMIN", name="PMO管理员")
    link_person(administrator, user_id=administrator.pk, person_id=administrator_person.pk)
    from modules.organization.models import Organization, Position

    company = Organization.objects.create(
        organization_code="C", organization_name="公司", organization_type="COMPANY"
    )
    department = Organization.objects.create(
        organization_code="D", organization_name="测试PMO", company=company, parent=company
    )
    position = Position.objects.create(position_code="P", position_name="治理", company=company)
    # 旧项目流程回归使用明确的历史 fixture；不重新启用无版本任职接口。
    administrator_person.organization, administrator_person.position = department, position
    administrator_person.company = company
    administrator_person.save()
    EmploymentAssignment.objects.create(
        person=administrator_person,
        company=company,
        organization=department,
        position=position,
        effective_from=timezone.localdate(),
        changed_by=administrator,
        change_reason="测试任职",
    )
    role = RoleProfile.objects.create(group=Group.objects.create(name="测试PMO角色"))
    initialize_pmo_policy(department_id=department.pk, role_id=role.pk, actor=administrator)
    pm, user = actor("PM1", permissions=("annotation.view_project", "annotation.change_project"))
    person = Person.objects.create(employee_no="PM1", name="项目经理")
    result = post(admin, "/api/v1/iam/person-links", {"user_id": user.pk, "person_id": person.pk})
    assert result.status_code == 200, result.content
    customer = post(
        admin,
        BASE + "customers",
        {
            "customer_name": "客户",
            "project_prefix": "SYN",
        },
    )
    assert customer.status_code == 200, customer.content
    requirement = post(
        admin,
        BASE + "requirements",
        {
            "name": "语料需求",
            "customer_id": customer.json()["customer_id"],
            "business_type": "文本",
            "confidentiality_level": "L2",
        },
    )
    assert requirement.status_code == 200, requirement.content
    # New requirements start in intake (AVAILABLE); the legacy direct-create path only
    # accepts the pre-intake ACTIVE compatibility state, which the API no longer produces.
    ProjectRequirement.objects.filter(pk=requirement.json()["id"]).update(status="ACTIVE")
    payload = {
        "project_name": "测试项目",
        "requirement_id": requirement.json()["id"],
        "purpose": "首批试标",
        "pm_id": person.pk,
        "idempotency_key": "first",
    }
    return pm, user, person, payload


def test_project_reads_include_source_business_id_without_replacing_relation_id(
    admin, setup_project
):
    from modules.annotation.models import ProjectRequirement

    pm, _, _, payload = setup_project
    code = "REQ-7687542852665999370"
    ProjectRequirement.objects.filter(pk=payload["requirement_id"]).update(requirement_code=code)
    created = post(admin, BASE + "projects", payload)
    assert created.status_code == 200, created.content
    project_id = created.json()["project_id"]
    detail = pm.get(BASE + f"projects/{project_id}")
    assert detail.status_code == 200, detail.content
    assert detail.json()["requirement_id"] == payload["requirement_id"]
    assert detail.json()["requirement_code"] == code
    row = next(
        p for p in pm.get(BASE + "projects").json()["items"] if p["project_id"] == project_id
    )
    assert row["requirement_code"] == code


def test_project_list_returns_only_visible_page_stage_evidence(admin, setup_project):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.annotation.models import Project, ProjectStatusHistory

    pm, _, _, payload = setup_project
    project_id = post(admin, BASE + "projects", payload).json()["project_id"]
    Project.objects.filter(pk=project_id).update(status="OPERATING")
    for old, new in [
        ("TRIAL", "QUOTING"),
        ("QUOTING", "ESTABLISHED"),
        ("ESTABLISHED", "OPERATING"),
    ]:
        ProjectStatusHistory.objects.create(project_id=project_id, from_status=old, to_status=new)
    second_id = post(
        admin,
        BASE + "projects",
        {**payload, "idempotency_key": "second", "project_name": "测试项目-second"},
    ).json()["project_id"]
    with CaptureQueriesContext(connection) as queries:
        response = pm.get(BASE + "projects")
    assert response.status_code == 200
    items = {row["project_id"]: row for row in response.json()["items"]}
    history = items[project_id]["stage_history"]
    assert [(row["from_status"], row["to_status"]) for row in history][-3:] == [
        ("TRIAL", "QUOTING"),
        ("QUOTING", "ESTABLISHED"),
        ("ESTABLISHED", "OPERATING"),
    ]
    assert all(set(row) == {"history_id", "from_status", "to_status"} for row in history)
    assert len(items[second_id]["stage_history"]) == 1
    assert sum('FROM "project_status_history"' in q["sql"] for q in queries) == 1
    page = pm.get(BASE + "projects?limit=1").json()
    assert [row["project_id"] for row in page["items"]] == [second_id]
    outsider, _ = actor("STAGE-OUTSIDER", permissions=("annotation.view_project",))
    assert outsider.get(BASE + "projects").json()["items"] == []


def test_capabilities_require_real_sso_and_show_explicit_roles(admin):
    assert Client().get(BASE + "capabilities").status_code == 401
    response = admin.get(BASE + "capabilities")
    assert response.status_code == 200
    assert response.json()["manage_all_projects"] is True
    assert response.json()["manage_people"] is True


def test_person_maintenance_requires_admin_and_unique_number(admin):
    ordinary, _ = actor("EMP")
    data = {"employee_no": "NEW", "name": "新人", "status": "ACTIVE"}
    assert post(ordinary, "/api/v1/hr/people", data).status_code == 403
    created = post(admin, "/api/v1/hr/people", data)
    assert created.status_code == 200
    assert post(admin, "/api/v1/hr/people", data).status_code == 409
    assert post(admin, "/api/v1/hr/people", {**data, "name": "  "}).status_code == 422


def test_employment_status_is_read_only_in_person_api(admin):
    data = {"employee_no": "STATUS-1", "name": "测试人员", "status": "ACTIVE"}
    created = post(admin, "/api/v1/hr/people", data)
    assert created.status_code == 200
    assert created.json()["employment_status"] is None
    person_id = created.json()["person_id"]
    person = Person.objects.get(pk=person_id)
    person.employment_status = "LEAVING"
    person.save(update_fields=["employment_status"])
    assert admin.get("/api/v1/hr/people").json()["items"][0]["employment_status"] == "LEAVING"
    updated = patch(admin, f"/api/v1/hr/people/{person_id}", {**data, "name": "新姓名"})
    assert updated.json()["employment_status"] == "LEAVING"
    rejected = patch(admin, f"/api/v1/hr/people/{person_id}", {**data, "employment_status": "LEFT"})
    assert rejected.status_code == 422
    person.refresh_from_db()
    assert person.employment_status == "LEAVING"


def test_person_zero_patch_never_creates_and_valid_create_update_still_work(admin):
    data = {"employee_no": "ZERO-PERSON", "name": "零号人员", "status": "ACTIVE"}

    rejected = patch(admin, "/api/v1/hr/people/0", data)

    assert rejected.status_code == 404
    assert not Person.objects.exists()

    created = post(admin, "/api/v1/hr/people", data)
    assert created.status_code == 200
    person_id = created.json()["person_id"]
    updated = patch(
        admin,
        f"/api/v1/hr/people/{person_id}",
        {**data, "name": "有效更新"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "有效更新"
    assert Person.objects.count() == 1


def test_customer_zero_patch_never_creates_and_valid_create_update_still_work(admin):
    from modules.annotation.models import Customer

    # Customer status is maintained on company subjects and is no longer a customer field.
    data = {
        "customer_name": "零号客户",
        "project_prefix": "ZERO",
    }

    rejected = patch(
        admin,
        BASE + "customers/0",
        {"customer_name": data["customer_name"], "version": 1},
    )

    assert rejected.status_code == 404
    assert not Customer.objects.exists()

    created = post(admin, BASE + "customers", data)
    assert created.status_code == 200
    customer_id = created.json()["customer_id"]
    updated = patch(
        admin,
        BASE + f"customers/{customer_id}",
        {"customer_name": "有效更新", "version": created.json()["version"]},
    )
    assert updated.status_code == 200
    assert updated.json()["customer_name"] == "有效更新"
    assert Customer.objects.count() == 1


def test_customer_code_and_project_prefix_cannot_be_changed_after_creation(admin):
    from modules.annotation.models import Customer

    created = post(
        admin,
        BASE + "customers",
        {
            "customer_name": "原客户",
            "project_prefix": "ORIG",
        },
    )
    assert created.status_code == 200, created.content
    customer_id = created.json()["customer_id"]
    path = BASE + f"customers/{customer_id}"

    # Customer status is maintained on company subjects, so only the name changes here.
    for field, value in (("customer_code", "CHANGED"), ("project_prefix", "CHANGED")):
        rejected = patch(
            admin,
            path,
            {
                "customer_name": "误改客户",
                "version": created.json()["version"],
                field: value,
            },
        )
        assert rejected.status_code == 422, rejected.content

    updated = patch(
        admin,
        path,
        {"customer_name": "新名称", "version": created.json()["version"]},
    )
    assert updated.status_code == 200, updated.content
    customer = Customer.objects.get(pk=customer_id)
    assert customer.customer_code == created.json()["customer_code"]
    assert customer.project_prefix == created.json()["project_prefix"]
    assert customer.customer_name == "新名称"


def test_new_customer_allocates_code_and_keeps_manual_prefix(admin):
    from modules.annotation.models import Customer

    # Customer codes are still allocated; project prefixes are entered manually.
    Customer.objects.create(
        customer_code="KH000001", customer_name="占用编码", project_prefix="OLD"
    )

    first = post(
        admin,
        BASE + "customers",
        {
            "customer_name": "自动客户一",
            "project_prefix": "AUTO1",
        },
    )
    assert first.status_code == 200, first.content
    assert first.json()["customer_code"] == "KH000002"
    assert first.json()["project_prefix"] == "AUTO1"

    second = post(
        admin,
        BASE + "customers",
        {
            "customer_name": "自动客户二",
            "project_prefix": "AUTO2",
        },
    )
    assert second.status_code == 200, second.content
    assert second.json()["customer_code"] == "KH000003"
    assert second.json()["project_prefix"] == "AUTO2"


def test_identity_link_checks_exact_employee_and_never_overwrites(admin):
    _, user = actor("ONE")
    wrong = Person.objects.create(employee_no="TWO", name="同名")
    assert (
        post(
            admin,
            "/api/v1/iam/person-links",
            {
                "user_id": user.pk,
                "person_id": wrong.pk,
            },
        ).status_code
        == 409
    )
    correct = Person.objects.create(employee_no="ONE", name="同名")
    data = {"user_id": user.pk, "person_id": correct.pk}
    assert post(admin, "/api/v1/iam/person-links", data).status_code == 200
    assert post(admin, "/api/v1/iam/person-links", data).status_code == 200


def test_create_is_immediate_atomic_and_idempotent(admin, setup_project):
    from modules.annotation.models import (
        Project,
        ProjectInitiationRequest,
        ProjectStatusHistory,
        ProjectTrial,
    )

    pm, _, _, payload = setup_project
    result = post(admin, BASE + "projects", payload)
    assert result.status_code == 200, result.content
    project = result.json()
    assert project["status"] == "TRIAL"
    assert project["version"] == 1
    assert project["project_code"].startswith(
        Project.objects.get(pk=project["project_id"]).customer.project_prefix
    )
    assert ProjectInitiationRequest.objects.filter(project_id=project["project_id"]).count() == 1
    assert ProjectStatusHistory.objects.filter(project_id=project["project_id"]).count() == 1
    assert (
        ProjectTrial.objects.filter(project_id=project["project_id"], status="IN_PROGRESS").count()
        == 1
    )
    assert post(admin, BASE + "projects", payload).json()["project_id"] == project["project_id"]
    assert Project.objects.count() == 1
    assert post(admin, BASE + "projects", {**payload, "purpose": "不同"}).status_code == 409
    assert pm.get(BASE + f"projects/{project['project_id']}").status_code == 200


def test_project_overview_counts_visible_stages_and_mine(admin, setup_project):
    from modules.annotation.models import Project

    pm, _, _, payload = setup_project
    created = post(admin, BASE + "projects", payload)
    assert created.status_code == 200, created.content
    project_id = created.json()["project_id"]

    overview = admin.get(BASE + "projects/overview-summary")
    assert overview.status_code == 200, overview.content
    assert overview.json() == {
        "projects": 1,
        "applications": 0,
        "trials": 1,
        "quotations": 0,
        "operating": 0,
        "accepting": 0,
    }
    assert admin.get(BASE + "projects/overview-summary?mine=true").json()["projects"] == 0
    assert pm.get(BASE + "projects/overview-summary").json()["projects"] == 1
    assert admin.get(BASE + "projects/overview-summary?search=不存在").json()["projects"] == 0
    assert admin.get(BASE + "projects?stage=TRIAL").json()["count"] == 1

    Project.objects.filter(pk=project_id).update(status="QUOTING")
    assert admin.get(BASE + "projects?stage=TRIAL").json()["count"] == 0
    assert admin.get(BASE + "projects?stage=QUOTING").json()["count"] == 1
    assert pm.get(BASE + "projects/overview-summary").json()["quotations"] == 1


def test_overview_unifies_projects_and_pending_with_global_pagination(admin, setup_project):
    from datetime import timedelta

    from django.utils import timezone

    from modules.annotation.models import Project, ProjectInitiationRequest

    pm, user, person, payload = setup_project
    project = post(admin, BASE + "projects", payload).json()
    project_id = project["project_id"]
    pending = ProjectInitiationRequest.objects.create(
        requirement_id=payload["requirement_id"],
        responsible_pm=person,
        actor=user,
        status="SUBMITTED",
        snapshot={
            "project_name": "待审项目",
            "customer_name": "客户",
            "pm_name": "项目经理",
            "source_text": "不可泄露的原文",
        },
    )
    Project.objects.filter(pk=project_id).update(updated_at=timezone.now() - timedelta(days=1))
    ProjectInitiationRequest.objects.create(
        requirement_id=payload["requirement_id"],
        responsible_pm=person,
        actor=user,
        status="EDITING",
        snapshot={"project_name": "草稿不展示"},
    )
    page = pm.get(BASE + "projects/overview", {"limit": 1})
    assert page.status_code == 200, page.content
    assert page.json()["count"] == 2
    assert page.json()["items"][0]["application_id"] == pending.pk
    assert page.json()["items"][0]["kind"] == "APPLICATION"
    assert page.json()["items"][0]["project_code"] is None
    assert "不可泄露" not in page.content.decode()
    second = pm.get(BASE + "projects/overview", {"offset": 1, "limit": 1}).json()
    assert second["count"] == 2
    assert second["items"][0]["project_id"] == project_id
    assert second["items"][0]["kind"] == "PROJECT"
    assert pm.get(BASE + "projects/overview", {"offset": 2, "limit": 1}).json()["items"] == []
    assert pm.get(BASE + "projects/overview", {"stage": "applications"}).json()["count"] == 1
    assert pm.get(BASE + "projects/overview", {"stage": "TRIAL"}).json()["count"] == 1
    assert pm.get(BASE + "projects/overview", {"search": "  待审项目  "}).json()["count"] == 1
    summary = pm.get(BASE + "projects/overview-summary", {"search": "  待审项目  "}).json()
    assert summary["projects"] + summary["applications"] == 1
    assert admin.get(BASE + "projects/overview", {"mine": "true"}).json()["count"] == 0
    other, _ = actor("OTHER-OVERVIEW", permissions=("annotation.view_project",))
    assert other.get(BASE + "projects/overview").json()["count"] == 0
    denied, _ = actor("NO-OVERVIEW")
    assert denied.get(BASE + "projects/overview").status_code == 403
    assert Client().get(BASE + "projects/overview").status_code == 401
    assert pm.get(BASE + "projects/overview", {"offset": -1}).status_code == 422

    # An application associated with a project must never add a second row,
    # even if an old imported record retains the submitted state.
    ProjectInitiationRequest.objects.filter(project_id=project_id).update(status="SUBMITTED")
    assert pm.get(BASE + "projects/overview").json()["count"] == 2
    assert pm.get(BASE + "projects/overview-summary").json()["applications"] == 1
    pending.status = "WITHDRAWN"
    pending.save(update_fields=["status"])
    assert pm.get(BASE + "projects/overview").json()["count"] == 1


def test_overview_status_filters_preserve_scope_counts_and_pagination(admin, setup_project):
    from modules.annotation.models import Project, ProjectInitiationRequest

    pm, user, person, payload = setup_project
    created = post(admin, BASE + "projects", payload).json()
    # New projects now start in TRIAL; keep this PM's own project out of the TRIAL
    # filter so it isolates the other PM's trial project.
    Project.objects.filter(pk=created["project_id"]).update(status="WAITING_QUOTE")
    other, other_user = actor("OVERVIEW-PM2", permissions=("annotation.view_project",))
    other_person = Person.objects.create(employee_no="OVERVIEW-PM2", name="其他经理")
    assert (
        post(
            admin,
            "/api/v1/iam/person-links",
            {
                "user_id": other_user.pk,
                "person_id": other_person.pk,
            },
        ).status_code
        == 200
    )
    owned = Project.objects.get(pk=created["project_id"])
    owned.pk = None
    owned.project_code = "OVERVIEW-OTHER"
    owned.project_name = "其他项目"
    owned.pm = other_person
    owned.status = "TRIAL"
    owned.save()
    pending = ProjectInitiationRequest.objects.create(
        requirement_id=payload["requirement_id"],
        responsible_pm=person,
        actor=user,
        status="SUBMITTED",
        snapshot={"project_name": "待审筛选项目"},
    )
    assert pm.get(BASE + "projects/overview", {"status": "TRIAL"}).json()["count"] == 0
    legacy_status = other.get(BASE + "projects/overview", {"status": "WAITING_TRIAL"})
    assert legacy_status.status_code == 422
    response = admin.get(
        BASE + "projects/overview", {"stage": "TRIAL", "status": "TRIAL", "limit": 1}
    )
    assert response.status_code == 200, response.content
    assert response.json()["count"] == 1
    assert response.json()["items"][0]["project_id"] == owned.pk
    assert (
        admin.get(BASE + "projects/overview", {"status": "TRIAL", "offset": 1}).json()["items"]
        == []
    )
    summary = admin.get(BASE + "projects/overview-summary", {"status": "TRIAL"}).json()
    assert summary["projects"] == summary["trials"] == 1
    assert summary["applications"] == 0
    result = pm.get(BASE + "projects/overview", {"status": "SUBMITTED"}).json()
    assert result["count"] == 1 and result["items"][0]["application_id"] == pending.pk
    assert (
        pm.get(BASE + "projects/overview-summary", {"status": "SUBMITTED"}).json()["projects"] == 0
    )
    assert (
        pm.get(BASE + "projects/overview", {"stage": "TRIAL", "status": "SUBMITTED"}).json()[
            "count"
        ]
        == 0
    )
    Project.objects.filter(pk=created["project_id"]).update(status="SETTLING")
    assert pm.get(BASE + "projects/overview", {"stage": "SETTLING"}).json()["count"] == 1
    assert pm.get(BASE + "projects/overview", {"status": "INVALID"}).status_code == 422
    assert pm.get(BASE + "projects/overview-summary", {"status": "INVALID"}).status_code == 422


def test_old_create_rejects_staged_requirement_on_idempotent_replay(admin, setup_project):
    """An idempotent replay must still respect the current requirement state."""
    from django.db.models import F

    from modules.annotation.models import Project, ProjectInitiationRequest, ProjectRequirement

    _, _, _, payload = setup_project
    created = post(admin, BASE + "projects", payload)
    assert created.status_code == 200, created.content
    requirement = ProjectRequirement.objects.get(pk=payload["requirement_id"])
    requirement.status = "AVAILABLE"
    requirement.version = F("version") + 1
    requirement.save(update_fields=["status", "version", "updated_at"])

    replay = post(admin, BASE + "projects", payload)
    assert replay.status_code == 409, replay.content
    assert Project.objects.count() == 1
    assert ProjectInitiationRequest.objects.count() == 1


def test_old_create_rejects_available_claimed_and_submitted_intake_states(admin, setup_project):
    """All staged intake states must use the application/review path."""
    from modules.annotation.models import Project, ProjectInitiationRequest

    pm, _, person, _ = setup_project
    customer = post(
        admin,
        BASE + "customers",
        {
            "customer_name": "分阶段客户",
            "project_prefix": "STAGE",
        },
    )
    assert customer.status_code == 200, customer.content
    requirement = post(
        admin,
        BASE + "requirements",
        {
            "name": "分阶段需求",
            "customer_id": customer.json()["customer_id"],
            "business_type": "文本",
            "pricing_method": "计件",
        },
    )
    assert requirement.status_code == 200, requirement.content
    requirement_id = requirement.json()["id"]
    submitted = post(
        admin,
        BASE + f"requirements/{requirement_id}/submit",
        {"version": requirement.json()["version"]},
    )
    assert submitted.status_code == 200, submitted.content
    assert submitted.json()["status"] == "AVAILABLE"

    legacy_payload = {
        "project_name": "不得直接创建",
        "requirement_id": requirement_id,
        "purpose": "旁路检查",
        "pm_id": person.pk,
        "idempotency_key": "staged-available",
    }
    available = post(admin, BASE + "projects", legacy_payload)
    assert available.status_code == 409, available.content

    claimed = pm.post(
        BASE + f"requirements/{requirement_id}/claim",
        {"version": submitted.json()["version"], "idempotency_key": "staged-claim"},
        content_type="application/json",
    )
    assert claimed.status_code == 200, claimed.content
    assert claimed.json()["status"] == "EDITING"
    claimed_payload = {**legacy_payload, "idempotency_key": "staged-claimed"}
    claimed_response = post(admin, BASE + "projects", claimed_payload)
    assert claimed_response.status_code == 409, claimed_response.content

    saved = pm.patch(
        BASE + f"applications/{claimed.json()['id']}",
        {
            "version": claimed.json()["version"],
            "project_name": "申请项目",
            "start_date": "2026-10-01",
            "security_level": "L2",
        },
        content_type="application/json",
    )
    assert saved.status_code == 200, saved.content
    submitted_application = pm.post(
        BASE + f"applications/{claimed.json()['id']}/submit",
        {"version": saved.json()["version"]},
        content_type="application/json",
    )
    assert submitted_application.status_code == 200, submitted_application.content
    submitted_response = post(
        admin,
        BASE + "projects",
        {**legacy_payload, "idempotency_key": "staged-submitted"},
    )
    assert submitted_response.status_code == 409, submitted_response.content
    assert Project.objects.count() == 0
    assert ProjectInitiationRequest.objects.count() == 1


def test_scope_limited_fields_and_version_conflict(admin, setup_project):
    pm, _, _, payload = setup_project
    project = post(admin, BASE + "projects", payload).json()
    path = BASE + f"projects/{project['project_id']}"
    outsider, _ = actor("OUT", permissions=("annotation.view_project",))
    assert outsider.get(BASE + "projects").json()["count"] == 0
    assert outsider.get(path).status_code == 404
    assert outsider.get(path + "/history").status_code == 404
    assert (
        patch(pm, path, {"version": 1, "project_name": "更新名称", "remarks": "进展"}).status_code
        == 403
    )
    assert patch(pm, path, {"version": 1, "remarks": "进展"}).status_code == 200
    assert patch(pm, path, {"version": 1, "remarks": "过期"}).status_code == 409
    assert patch(admin, path, {"version": 2, "customer_id": 1}).status_code == 422


def test_project_basics_roles_are_current_data_and_do_not_rewrite_application(admin, setup_project):
    from modules.annotation.models import ProjectInitiationRequest

    pm, _, _, payload = setup_project
    project = post(admin, BASE + "projects", payload).json()
    path = BASE + f"projects/{project['project_id']}"
    application = ProjectInitiationRequest.objects.get(project_id=project["project_id"])
    original = application.snapshot.copy()
    person = Person.objects.create(
        employee_no="ROLE-01", name="负责人", employment_status="EMPLOYED"
    )
    assert (
        patch(pm, path, {"version": project["version"], "customer_manager": "旧字段"}).status_code
        == 422
    )
    assert "customer_manager" not in project
    values = {
        "version": project["version"],
        "project_name": "新名称",
        "terminal": "平台A",
        "project_tag": "新标记",
        "risk_level": "LOW",
        "pa_ids": [person.pk],
        "qa_lead_ids": [person.pk],
        "deputy_pm_id": person.pk,
        "mentor_pm_id": person.pk,
    }
    assert patch(pm, path, values).status_code == 403
    response = patch(admin, path, values)
    assert response.status_code == 200, response.content
    row = response.json()
    assert row["pa_name"] == "负责人"
    assert row["terminal"] == "平台A"
    assert row["project_code"] == project["project_code"]
    application.refresh_from_db()
    assert application.snapshot == original
    options = pm.get(path + "/people-options", {"search": "ROLE-01"})
    assert options.status_code == 200
    assert options.json()["items"] == [{"id": person.pk, "label": "负责人 · ROLE-01"}]
    cleared = patch(pm, path, {"version": row["version"], "pa_ids": []})
    assert cleared.status_code == 200
    assert cleared.json()["pa_ids"] == []
    assert cleared.json()["qa_lead_ids"] == [person.pk]
    outsider, _ = actor(
        "OTHER-ROLE", permissions=("annotation.view_project", "annotation.change_project")
    )
    assert outsider.get(path + "/people-options").status_code == 404
    assert (
        patch(
            outsider, path, {"version": cleared.json()["version"], "pa_ids": [person.pk]}
        ).status_code
        == 404
    )
    person.employment_status = "LEFT"
    person.save(update_fields=["employment_status"])
    assert (
        patch(pm, path, {"version": cleared.json()["version"], "pa_ids": [person.pk]}).status_code
        == 422
    )
    for field, value in {
        "purpose": "用途",
        "pm_id": person.pk,
        "parent_id": 1,
        "requirement_id": 1,
        "project_code": "NEW",
    }.items():
        assert (
            patch(pm, path, {"version": cleared.json()["version"], field: value}).status_code == 422
        )


def test_project_master_filters_before_count_and_pagination(admin, setup_project):
    from datetime import date

    from modules.annotation.models import Project

    pm, _, person, payload = setup_project
    first = post(admin, BASE + "projects", payload).json()
    other_person = Person.objects.create(employee_no="PM-OTHER", name="另一位经理")
    second = post(
        admin,
        BASE + "projects",
        {
            **payload,
            "pm_id": other_person.pk,
            "idempotency_key": "filter-second",
            "project_name": "测试项目-filter-second",
        },
    ).json()
    Project.objects.filter(pk=first["project_id"]).update(
        project_name="甲项目",
        status="TRIAL",
        risk_level="高",
        confidentiality_level="L4",
        started_on=date(2026, 9, 1),
        ended_on=None,
    )
    Project.objects.filter(pk=second["project_id"]).update(
        project_name="乙项目",
        status="QUOTING",
        risk_level="低",
        confidentiality_level="L2",
        started_on=date(2026, 8, 1),
        ended_on=date(2026, 8, 31),
    )

    query = (
        f"?status=TRIAL&pm_id={person.pk}&customer_id={first['customer_id']}"
        "&risk_level=高&confidentiality_level=L4"
        "&date_from=2026-09-10&date_to=2026-09-20&limit=1"
    )
    result = admin.get(BASE + "projects" + query)
    assert result.status_code == 200, result.content
    assert result.json()["count"] == 1
    assert [row["project_id"] for row in result.json()["items"]] == [first["project_id"]]
    assert admin.get(BASE + "projects?date_from=2026-09-10&date_to=2026-08-01").status_code == 422
    assert admin.get(BASE + "projects?status=NOT_A_STATUS").status_code == 422
    assert pm.get(BASE + "projects?risk_level=低").json() == {"count": 0, "items": []}
    assert pm.get(BASE + "projects?limit=1&offset=1").json() == {"count": 1, "items": []}
    searched = admin.get(BASE + "projects?search=另一位经理").json()["items"]
    assert [row["project_id"] for row in searched] == [second["project_id"]]
    assert admin.get(BASE + f"projects?search={'9' * 50}").json()["count"] == 0


def test_project_master_filter_options_only_include_visible_projects(admin, setup_project):
    from modules.annotation.models import Project, ProjectRequirement

    pm, _, _, payload = setup_project
    first = post(admin, BASE + "projects", payload).json()
    other_person = Person.objects.create(employee_no="PM-OTHER", name="另一位经理")
    other_customer = post(
        admin,
        BASE + "customers",
        {
            "customer_name": "隔离客户",
            "project_prefix": "ISO",
        },
    ).json()
    other_requirement = post(
        admin,
        BASE + "requirements",
        {
            "name": "隔离需求",
            "customer_id": other_customer["customer_id"],
            "business_type": "文本",
            "confidentiality_level": "L2",
        },
    ).json()
    # Same legacy ACTIVE compatibility state as setup_project.
    ProjectRequirement.objects.filter(pk=other_requirement["id"]).update(status="ACTIVE")
    second = post(
        admin,
        BASE + "projects",
        {
            **payload,
            "requirement_id": other_requirement["id"],
            "pm_id": other_person.pk,
            "idempotency_key": "options-second",
            "project_name": "测试项目-options-second",
        },
    ).json()
    Project.objects.filter(pk=first["project_id"]).update(risk_level="高")
    Project.objects.filter(pk=second["project_id"]).update(risk_level="低")

    own = pm.get(BASE + "projects/filter-options/risk")
    assert own.status_code == 200, own.content
    assert own.json() == {"count": 1, "items": [{"value": "高", "label": "高"}]}
    assert admin.get(BASE + "projects/filter-options/risk?search=低").json() == {
        "count": 1,
        "items": [{"value": "低", "label": "低"}],
    }
    pm_choices = pm.get(BASE + "projects/filter-options/pm").json()
    assert pm_choices["count"] == 1
    assert all(item["value"] != str(other_person.pk) for item in pm_choices["items"])
    customers = pm.get(BASE + "projects/filter-options/customer").json()
    assert customers["count"] == 1
    assert customers["items"][0]["value"] == str(first["customer_id"])
    assert admin.get(BASE + "projects/filter-options/customer").json()["count"] == 2
    assert pm.get(BASE + "projects/filter-options/unknown").status_code == 422


def test_reassignment_immediately_revokes_old_pm_and_preserves_history(admin, setup_project):
    pm, _, _, payload = setup_project
    new_pm, new_user = actor(
        "PM2", permissions=("annotation.view_project", "annotation.change_project")
    )
    new_person = Person.objects.create(employee_no="PM2", name="新PM")
    post(admin, "/api/v1/iam/person-links", {"user_id": new_user.pk, "person_id": new_person.pk})
    project = post(admin, BASE + "projects", payload).json()
    path = BASE + f"projects/{project['project_id']}"
    assert (
        post(
            admin,
            path + "/reassign",
            {
                "version": 1,
                "pm_id": new_person.pk,
                "reason": "交接",
            },
        ).status_code
        == 200
    )
    assert pm.get(path).status_code == 404
    assert pm.get(path + "/history").status_code == 404
    history = new_pm.get(path + "/history")
    assert history.status_code == 200
    assert any(event["action"] == "project.reassigned" for event in history.json()["operations"])


def test_children_do_not_inherit_scope_and_project_void_is_retired(admin, setup_project):
    pm, _, _, payload = setup_project
    other = Person.objects.create(employee_no="OTHER", name="其他经理")
    parent = post(admin, BASE + "projects", {**payload, "pm_id": other.pk}).json()
    child = post(
        admin,
        BASE + "projects",
        {
            **payload,
            "idempotency_key": "child",
            "project_name": "测试项目-child",
            "parent_id": parent["project_id"],
        },
    ).json()
    assert pm.get(BASE + f"projects/{parent['project_id']}").status_code == 404
    visible = pm.get(BASE + f"projects/{child['project_id']}").json()
    assert set(visible["parent"]) == {"project_id", "project_code", "project_name"}
    assert visible["parent"]["project_id"] is None
    assert (
        post(
            admin,
            BASE + "projects",
            {
                **payload,
                "idempotency_key": "grandchild",
                "parent_id": child["project_id"],
            },
        ).status_code
        == 422
    )
    assert (
        post(admin, BASE + f"projects/{parent['project_id']}/void", {"version": 1}).status_code
        == 404
    )


def test_project_void_endpoint_is_retired(admin, setup_project):
    _, _, _, payload = setup_project
    project = post(admin, BASE + "projects", payload).json()
    path = BASE + f"projects/{project['project_id']}"
    assert post(admin, path + "/void", {"version": 1, "reason": "需求取消"}).status_code == 404
    assert admin.get(path).json()["can_void"] is False


def test_unresolved_legacy_downstream_does_not_reintroduce_void(admin, setup_project):
    from modules.annotation.models import ProjectTrial

    _, _, _, payload = setup_project
    project = post(admin, BASE + "projects", payload).json()
    ProjectTrial.objects.create(details={"unmapped": "private"})
    response = post(admin, BASE + f"projects/{project['project_id']}/void", {"version": 1})
    assert response.status_code == 404


def test_api_rejects_extra_fields_and_empty_purpose(admin, setup_project):
    _, _, _, payload = setup_project
    assert post(admin, BASE + "projects", {**payload, "purpose": "  "}).status_code == 422
    assert post(admin, BASE + "projects", {**payload, "status": "ACTIVE"}).status_code == 422


def test_history_exposes_immutable_application_projection(admin, setup_project):
    _, _, _, payload = setup_project
    project = post(admin, BASE + "projects", payload).json()
    history = admin.get(BASE + f"projects/{project['project_id']}/history").json()
    application = history["application"]
    assert application["source"] == "ERP_WEB"
    assert application["snapshot"]["purpose"] == "首批试标"
    assert "idempotency_key" not in application["snapshot"]
    assert "actor_id" in application and "created_at" in application


def test_audit_rejects_database_update(admin, setup_project):
    from django.db import DatabaseError, connection, transaction

    from modules.audit.models import BusinessOperation

    _, _, _, payload = setup_project
    post(admin, BASE + "projects", payload)
    entry = BusinessOperation.objects.filter(action="project.created").get()
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE audit_businessoperation SET reason = 'tamper' WHERE id = %s", [entry.pk]
        )


def test_role_initialization_and_non_superuser_pmo(admin, setup_project):
    from django.contrib.auth.models import Group
    from django.core.management import call_command

    _, _, _, payload = setup_project
    call_command("initialize_project_roles")
    call_command("initialize_project_roles")
    pmo, user = actor("PMO")
    user.groups.add(Group.objects.get(name="ERP Project PMO"))
    assert pmo.get(BASE + "capabilities").json()["manage_all_projects"] is True
    assert pmo.get(BASE + "capabilities").json()["manage_people"] is False
    # A legacy PMO group grants project access, but cannot bypass department qualification.
    assert post(pmo, BASE + "projects", {**payload, "idempotency_key": "pmo"}).status_code == 403
    assert (
        post(pmo, "/api/v1/hr/people", {"employee_no": "DENY", "name": "员工"}).status_code == 403
    )


def test_other_projects_typed_trial_does_not_reintroduce_void(admin, setup_project):
    _, _, _, payload = setup_project
    first = post(admin, BASE + "projects", payload).json()
    post(
        admin,
        BASE + "projects",
        {**payload, "idempotency_key": "other-trial", "project_name": "测试项目-other-trial"},
    ).json()
    response = post(
        admin,
        BASE + f"projects/{first['project_id']}/void",
        {"version": first["version"]},
    )
    assert response.status_code == 404


def test_child_pm_history_masks_parent_id(admin, setup_project):
    pm, _, _, payload = setup_project
    parent = post(admin, BASE + "projects", payload).json()
    child = post(
        admin,
        BASE + "projects",
        {
            **payload,
            "idempotency_key": "child-history",
            "project_name": "测试项目-child-history",
            "parent_id": parent["project_id"],
        },
    ).json()
    history = pm.get(BASE + f"projects/{child['project_id']}/history").json()
    assert history["application"]["snapshot"]["parent_id"] is None
    assert all("parent_id" not in entry["after"] for entry in history["operations"])


def test_inactive_person_loses_scope_without_breaking_sso(admin, setup_project):
    pm, _, person, payload = setup_project
    project = post(admin, BASE + "projects", payload).json()
    response = patch(
        admin,
        f"/api/v1/hr/people/{person.pk}",
        {"employee_no": "PM1", "name": "项目经理", "status": "INACTIVE"},
    )
    assert response.status_code == 200
    assert pm.get(BASE + f"projects/{project['project_id']}").status_code == 401
    assert pm.get(BASE + "projects").status_code == 401
    assert pm.get("/api/v1/iam/session").json()["authenticated"] is False


def test_options_and_catalogs_deny_pm_and_requirements_keep_snapshot(admin, setup_project):
    pm, _, _, payload = setup_project
    for endpoint in (
        "options/people",
        "options/parents",
        "customers",
    ):
        assert pm.get(BASE + endpoint).status_code == 403
    assert pm.get(BASE + "options/customers").status_code == 200
    assert pm.get(BASE + "requirements").status_code == 200
    assert pm.get("/api/v1/iam/user-options").status_code == 403
    assert pm.get("/api/v1/hr/people").status_code == 403
    project = post(admin, BASE + "projects", payload).json()
    path = BASE + f"requirements/{payload['requirement_id']}"
    original = admin.get(path).json()
    update = {
        k: v
        for k, v in original.items()
        if k
        not in {
            "id",
            "status",
            "can_edit",
            "can_submit",
            "can_claim",
            "claim",
            "can_unpublish",
            "can_relist",
            "attachments",
            "attachment_count",
            "flow_revision",
            "unpublished_at",
            "unpublish_reason",
            "unpublish_source",
            "customer_name",
            "customer_code",
        }
    }
    for field, value in (("flow_revision", 7), ("can_relist", True)):
        assert patch(admin, path, {**update, field: value}).status_code == 422
    assert patch(admin, path, {**update, "name": "新名称", "headcount": 3}).status_code == 200
    assert patch(admin, path, update).status_code == 409
    assert (
        admin.get(BASE + f"projects/{project['project_id']}/history").json()["application"][
            "snapshot"
        ]["requirement"]["name"]
        == "语料需求"
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"management_document_url": "javascript:alert(1)"},
        {"started_on": "2026-10-02", "ended_on": "2026-10-01"},
        {"pm_id": -1},
        {"project_name": " "},
        {"purpose": "x" * 1001},
    ],
)
def test_project_invalid_parameters_never_create(admin, setup_project, changes):
    from modules.annotation.models import Project

    _, _, _, payload = setup_project
    assert post(admin, BASE + "projects", {**payload, **changes}).status_code == 422
    assert Project.objects.count() == 0


def test_create_audit_failure_rolls_back_everything(admin, setup_project, mocker):
    from modules.annotation.models import (
        Project,
        ProjectCodeSequence,
        ProjectInitiationRequest,
        ProjectStatusHistory,
    )
    from modules.annotation.services import create_project
    from modules.iam.models import User

    _, _, _, payload = setup_project
    # Inject a failure at the audit storage boundary after all three domain writes.
    mocker.patch(
        "modules.annotation.use_cases.creation.record_business_operation",
        side_effect=RuntimeError("audit unavailable"),
    )
    with pytest.raises(RuntimeError, match="audit unavailable"):
        create_project(User.objects.get(is_superuser=True), payload)
    assert not Project.objects.exists()
    assert not ProjectInitiationRequest.objects.exists()
    assert not ProjectStatusHistory.objects.exists()
    assert not ProjectCodeSequence.objects.exists()


def test_number_uses_shanghai_date_and_overflow_is_not_truncated(admin, setup_project, mocker):
    from datetime import datetime

    from modules.annotation.models import Customer, ProjectCodeSequence

    _, _, _, payload = setup_project
    prefix = Customer.objects.get().project_prefix
    instant = datetime(2026, 12, 31, 17, 0, tzinfo=UTC)
    from types import SimpleNamespace

    mocker.patch(
        "modules.annotation.use_cases.creation.timezone", new=SimpleNamespace(now=lambda: instant)
    )
    ProjectCodeSequence.objects.create(prefix=prefix, business_date="2027-01-01", value=9999)
    response = post(admin, BASE + "projects", payload)
    assert response.json()["project_code"] == f"{prefix}2027010110000"


def test_customer_update_keeps_prefix_and_legacy_project_collision_is_skipped(
    admin, setup_project, mocker
):
    from datetime import datetime

    from modules.annotation.models import Customer, Project

    _, _, _, payload = setup_project
    from types import SimpleNamespace

    instant = datetime(2027, 1, 1, tzinfo=UTC)
    mocker.patch(
        "modules.annotation.use_cases.creation.timezone", new=SimpleNamespace(now=lambda: instant)
    )
    customer = Customer.objects.get()
    prefix = customer.project_prefix
    Project.objects.create(
        project_code=f"{prefix}202701010001", project_name="历史", customer=customer
    )
    project = post(admin, BASE + "projects", payload).json()
    assert project["project_code"] == f"{prefix}202701010002"
    assert (
        patch(
            admin,
            BASE + f"customers/{customer.pk}",
            {"customer_name": "客户新名称", "version": customer.version},
        ).status_code
        == 200
    )
    next_project = post(
        admin,
        BASE + "projects",
        {**payload, "idempotency_key": "next", "project_name": "测试项目-next"},
    ).json()
    assert next_project["project_code"] == f"{prefix}202701010003"
    assert (
        admin.get(BASE + f"projects/{project['project_id']}").json()["project_code"]
        == f"{prefix}202701010002"
    )


@pytest.mark.parametrize(
    "problem",
    ["inactive_grant", "bad_tenant", "bad_identity", "inactive_person", "external_person"],
)
def test_identity_link_rejects_inconsistent_context(admin, problem):
    from modules.iam.models import LoginGrant

    _, user = actor("LINK")
    person = Person.objects.create(employee_no="LINK", name="待关联")
    if problem == "inactive_grant":
        LoginGrant.objects.filter(user=user).update(is_active=False)
    elif problem == "bad_tenant":
        LoginGrant.objects.filter(user=user).update(tenant_key="denied")
    elif problem == "bad_identity":
        FeishuIdentity.objects.filter(user=user).update(employee_no="WRONG")
    elif problem == "inactive_person":
        Person.objects.filter(pk=person.pk).update(status="INACTIVE")
    else:
        Person.objects.filter(pk=person.pk).update(person_type="EXTERNAL")
    assert (
        post(
            admin, "/api/v1/iam/person-links", {"user_id": user.pk, "person_id": person.pk}
        ).status_code
        == 409
    )
