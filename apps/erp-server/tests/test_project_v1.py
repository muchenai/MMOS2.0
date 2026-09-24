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
    from modules.annotation.models import Project

    pm, user = actor("PM1", permissions=("annotation.view_project", "annotation.change_project"))
    person = Person.objects.create(employee_no="PM1", name="项目经理")
    result = post(admin, "/api/v1/iam/person-links", {"user_id": user.pk, "person_id": person.pk})
    assert result.status_code == 200, result.content
    customer = post(
        admin,
        BASE + "customers",
        {
            "customer_code": "CLIENT",
            "customer_name": "客户",
            "project_prefix": "AC",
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
            "confidentiality_level": "内部",
        },
    )
    assert requirement.status_code == 200, requirement.content
    root = Project.objects.create(
        project_code="COMPAT-ROOT-0001",
        project_name="兼容根项目",
        requirement_id=requirement.json()["id"],
        customer_id=customer.json()["customer_id"],
        pm=person,
        purpose="兼容子项目父级",
        status="WAITING_TRIAL",
        is_legacy=False,
        business_type="文本",
        confidentiality_level="内部",
    )
    payload = {
        "project_name": "测试子项目",
        "requirement_id": requirement.json()["id"],
        "purpose": "首批试标",
        "pm_id": person.pk,
        "parent_id": root.pk,
        "idempotency_key": "first",
    }
    return pm, user, person, payload


def test_trial_lifecycle_list_is_scoped_to_trial_stages_and_owned_projects(admin, setup_project):
    from modules.annotation.models import Project

    pm, _user, person, payload = setup_project
    parent = Project.objects.get(pk=payload["parent_id"])
    quoting = Project.objects.create(
        project_code="QUOTE-1",
        project_name="报价项目",
        requirement_id=payload["requirement_id"],
        customer_id=parent.customer_id,
        pm=person,
        purpose="报价",
        status="QUOTING",
        is_legacy=False,
        business_type="文本",
        confidentiality_level="内部",
    )

    listed = admin.get(BASE + "projects?lifecycle=trial")
    assert listed.status_code == 200
    ids = {item["project_id"] for item in listed.json()["items"]}
    assert parent.pk in ids
    assert quoting.pk not in ids
    assert admin.get(BASE + "projects?lifecycle=billing").status_code == 422
    assert admin.get(BASE + "projects?status=NOT_A_STATUS").status_code == 422
    assert admin.get(BASE + "projects?lifecycle=trial&status=QUOTING").json()["items"] == []

    own = pm.get(BASE + "projects?lifecycle=trial&status=WAITING_TRIAL")
    assert own.status_code == 200
    assert {item["project_id"] for item in own.json()["items"]} == {parent.pk}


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

    data = {
        "customer_code": "ZERO-CUSTOMER",
        "customer_name": "零号客户",
        "project_prefix": "ZC",
        "status": "ACTIVE",
    }

    rejected = patch(admin, BASE + "customers/0", data)

    assert rejected.status_code == 404
    assert not Customer.objects.exists()

    created = post(admin, BASE + "customers", data)
    assert created.status_code == 200
    customer_id = created.json()["customer_id"]
    updated = patch(
        admin,
        BASE + f"customers/{customer_id}",
        {**data, "customer_name": "有效更新"},
    )
    assert updated.status_code == 200
    assert updated.json()["customer_name"] == "有效更新"
    assert Customer.objects.count() == 1


def test_customer_create_issues_code_and_prefix(admin):
    from modules.annotation.models import Customer

    rejected = post(
        admin,
        BASE + "customers",
        {"customer_name": "坏前缀", "project_prefix": "e2e"},
    )
    assert rejected.status_code == 422
    assert not Customer.objects.exists()

    first = post(admin, BASE + "customers", {"customer_name": "甲"})
    assert first.status_code == 200, first.content
    assert first.json()["customer_code"] == "KH000001"
    assert first.json()["project_prefix"] == "C0001"
    assert first.json()["status"] == "ACTIVE"

    Customer.objects.create(customer_code="KH000002", customer_name="占号", project_prefix="C0003")
    manual_code = post(
        admin,
        BASE + "customers",
        {"customer_name": "乙", "customer_code": "MANUAL"},
    )
    assert manual_code.status_code == 200, manual_code.content
    assert manual_code.json()["customer_code"] == "MANUAL"
    assert manual_code.json()["project_prefix"] == "C0002"

    manual_prefix = post(
        admin,
        BASE + "customers",
        {"customer_name": "丙", "project_prefix": "HAND", "status": "INACTIVE"},
    )
    assert manual_prefix.json()["customer_code"] == "KH000003"
    assert manual_prefix.json()["project_prefix"] == "HAND"
    assert manual_prefix.json()["status"] == "INACTIVE"

    fourth = post(admin, BASE + "customers", {"customer_name": "丁"})
    assert fourth.json()["customer_code"] == "KH000004"
    assert fourth.json()["project_prefix"] == "C0004"

    missing = patch(
        admin,
        BASE + f"customers/{first.json()['customer_id']}",
        {"customer_name": "只改名称"},
    )
    assert missing.status_code == 422
    assert Customer.objects.get(pk=first.json()["customer_id"]).customer_name == "甲"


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
    from modules.annotation.models import Project, ProjectInitiationRequest, ProjectStatusHistory

    pm, _, _, payload = setup_project
    result = post(admin, BASE + "projects", payload)
    assert result.status_code == 200, result.content
    project = result.json()
    assert project["status"] == "WAITING_TRIAL"
    assert project["version"] == 1
    assert project["project_code"].startswith("AC")
    assert ProjectInitiationRequest.objects.filter(project_id=project["project_id"]).count() == 1
    assert ProjectStatusHistory.objects.filter(project_id=project["project_id"]).count() == 1
    assert post(admin, BASE + "projects", payload).json()["project_id"] == project["project_id"]
    assert Project.objects.count() == 2
    assert post(admin, BASE + "projects", {**payload, "purpose": "不同"}).status_code == 409
    assert pm.get(BASE + f"projects/{project['project_id']}").status_code == 200


@pytest.mark.parametrize("omit_parent", [False, True])
def test_compat_create_requires_parent_and_rejects_root_idempotent_replay(
    admin, setup_project, omit_parent
):
    from modules.annotation.models import Project, ProjectInitiationRequest

    _, _, _, payload = setup_project
    baseline_projects = Project.objects.count()
    root_payload = {**payload, "parent_id": None, "idempotency_key": "root-bypass"}
    if omit_parent:
        root_payload.pop("parent_id")

    first = post(admin, BASE + "projects", root_payload)
    second = post(admin, BASE + "projects", root_payload)

    assert first.status_code == second.status_code == 409
    assert "根项目必须通过承接和审核流程创建" in first.json()["detail"]
    assert Project.objects.count() == baseline_projects
    assert not ProjectInitiationRequest.objects.filter(idempotency_key="root-bypass").exists()


def test_compat_create_rejects_preexisting_successful_root_replay(admin, setup_project):
    import hashlib
    import json

    from modules.annotation.models import Project, ProjectInitiationRequest
    from modules.annotation.schemas import ProjectCreate
    from modules.iam.models import User

    _, _, _, payload = setup_project
    root_payload = {**payload, "parent_id": None, "idempotency_key": "historical-root"}
    # Seed a successful historical request using the persisted canonical format.
    canonical = json.dumps(
        ProjectCreate(**root_payload).model_dump(), sort_keys=True, separators=(",", ":")
    )
    previous = ProjectInitiationRequest.objects.create(
        project_id=payload["parent_id"],
        actor=User.objects.get(is_superuser=True),
        idempotency_key="historical-root",
        request_hash=hashlib.sha256(canonical.encode()).hexdigest(),
        snapshot=json.loads(canonical),
        status="CREATED",
    )
    baseline_projects = Project.objects.count()

    replay = post(admin, BASE + "projects", root_payload)

    assert replay.status_code == 409, replay.content
    assert "根项目必须通过承接和审核流程创建" in replay.json()["detail"]
    assert Project.objects.count() == baseline_projects
    assert ProjectInitiationRequest.objects.count() == 1
    previous.refresh_from_db()
    assert previous.status == "CREATED"
    assert previous.project_id == payload["parent_id"]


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
    assert Project.objects.count() == 2
    assert ProjectInitiationRequest.objects.count() == 1


def test_old_create_rejects_available_claimed_and_submitted_intake_states(admin, setup_project):
    """All staged intake states must use the application/review path."""
    from modules.annotation.models import Project, ProjectInitiationRequest

    pm, _, person, payload = setup_project
    baseline_projects = Project.objects.count()
    customer = post(
        admin,
        BASE + "customers",
        {
            "customer_code": "STAGED-STATES",
            "customer_name": "分阶段客户",
            "project_prefix": "SS",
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
            "pricing_method": "按量",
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
        "parent_id": payload["parent_id"],
        "idempotency_key": "staged-available",
    }
    available = post(admin, BASE + "projects", legacy_payload)
    assert available.status_code == 409, available.content
    assert available.json()["detail"] == "需求必须通过承接和审核流程"
    assert Project.objects.count() == baseline_projects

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
    assert claimed_response.json()["detail"] == "需求必须通过承接和审核流程"
    assert Project.objects.count() == baseline_projects

    saved = pm.patch(
        BASE + f"applications/{claimed.json()['id']}",
        {
            "version": claimed.json()["version"],
            "project_name": "申请项目",
            "purpose": "申请用途",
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
    assert submitted_response.json()["detail"] == "需求必须通过承接和审核流程"
    assert Project.objects.count() == baseline_projects
    assert ProjectInitiationRequest.objects.count() == 1


def test_scope_limited_fields_and_version_conflict(admin, setup_project):
    pm, _, _, payload = setup_project
    project = post(admin, BASE + "projects", payload).json()
    path = BASE + f"projects/{project['project_id']}"
    outsider, _ = actor("OUT", permissions=("annotation.view_project",))
    assert outsider.get(BASE + "projects").json()["count"] == 0
    assert outsider.get(path).status_code == 404
    assert outsider.get(path + "/history").status_code == 404
    assert patch(pm, path, {"version": 1, "project_name": "越权"}).status_code == 403
    assert patch(pm, path, {"version": 1, "remarks": "进展"}).status_code == 200
    assert patch(pm, path, {"version": 1, "remarks": "过期"}).status_code == 409
    assert patch(admin, path, {"version": 2, "customer_id": 1}).status_code == 422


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


def test_children_do_not_inherit_scope_and_parent_cannot_be_voided(admin, setup_project):
    from modules.annotation.models import Project

    pm, _, _, payload = setup_project
    other = Person.objects.create(employee_no="OTHER", name="其他经理")
    parent = Project.objects.get(pk=payload["parent_id"])
    parent.pm = other
    parent.save(update_fields=["pm"])
    child = post(
        admin,
        BASE + "projects",
        {
            **payload,
            "idempotency_key": "child",
            "parent_id": parent.pk,
        },
    ).json()
    assert pm.get(BASE + f"projects/{parent.pk}").status_code == 404
    visible = pm.get(BASE + f"projects/{child['project_id']}").json()
    assert set(visible["parent"]) == {"project_code", "project_name"}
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
        post(
            admin,
            BASE + f"projects/{parent.pk}/void",
            {
                "version": 1,
                "reason": "终止",
            },
        ).status_code
        == 409
    )


def test_void_keeps_code_history_and_blocks_future_edit(admin, setup_project):
    _, _, _, payload = setup_project
    project = post(admin, BASE + "projects", payload).json()
    path = BASE + f"projects/{project['project_id']}"
    result = post(admin, path + "/void", {"version": 1, "reason": "需求取消"})
    assert result.status_code == 200, result.content
    assert result.json()["status"] == "VOIDED"
    assert result.json()["project_code"] == project["project_code"]
    assert patch(admin, path, {"version": 2, "remarks": "后补"}).status_code == 409


def test_unresolved_legacy_downstream_blocks_void(admin, setup_project):
    from modules.annotation.models import ProjectTrial

    _, _, _, payload = setup_project
    project = post(admin, BASE + "projects", payload).json()
    ProjectTrial.objects.create(details={"unmapped": "private"})
    response = post(
        admin,
        BASE + f"projects/{project['project_id']}/void",
        {
            "version": 1,
            "reason": "取消",
        },
    )
    assert response.status_code == 409
    assert "private" not in response.content.decode()


@pytest.mark.parametrize("belongs_to_target", [False, True])
def test_structured_trial_only_blocks_its_own_project_void(admin, setup_project, belongs_to_target):
    from modules.annotation.models import ProjectTrial

    _, _, _, payload = setup_project
    created = post(admin, BASE + "projects", payload)
    assert created.status_code == 200
    project = created.json()
    ProjectTrial.objects.create(
        project_id=project["project_id"] if belongs_to_target else payload["parent_id"],
        status="IN_PROGRESS",
    )

    response = post(
        admin,
        BASE + f"projects/{project['project_id']}/void",
        {"version": project["version"], "reason": "仅校验当前项目下游"},
    )

    assert response.status_code == (409 if belongs_to_target else 200), response.content
    if not belongs_to_target:
        assert response.json()["status"] == "VOIDED"


def test_unstructured_other_downstream_still_blocks_void(admin, setup_project):
    from modules.annotation.models import ProjectQuote

    _, _, _, payload = setup_project
    project = post(admin, BASE + "projects", payload).json()
    ProjectQuote.objects.create(details={"unmapped": "private"})

    response = post(
        admin,
        BASE + f"projects/{project['project_id']}/void",
        {"version": project["version"], "reason": "仍须回填历史关联"},
    )

    assert response.status_code == 409


def test_preflight_reports_only_unlinked_trials(admin, setup_project):
    from modules.annotation.models import ProjectTrial
    from modules.annotation.services import project_v1_preflight

    _, _, _, payload = setup_project
    linked = ProjectTrial.objects.create(project_id=payload["parent_id"], status="IN_PROGRESS")
    unresolved = ProjectTrial.objects.create(details={"private": "never-print"})

    issues = [
        issue for issue in project_v1_preflight()["issues"] if issue["table"] == "project_trial"
    ]

    assert len(issues) == 1
    assert issues[0]["issue"] == "unresolved_json_project_link"
    assert issues[0]["ids"] == [unresolved.pk]
    assert linked.pk not in issues[0]["ids"]
    assert "never-print" not in str(issues)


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
    assert post(pmo, BASE + "projects", {**payload, "idempotency_key": "pmo"}).status_code == 200
    assert (
        post(pmo, "/api/v1/hr/people", {"employee_no": "DENY", "name": "员工"}).status_code == 403
    )


def test_child_pm_history_masks_parent_id(admin, setup_project):
    pm, _, _, payload = setup_project
    child = post(
        admin,
        BASE + "projects",
        {**payload, "idempotency_key": "child-history"},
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
    assert pm.get(BASE + f"projects/{project['project_id']}").status_code == 404
    assert pm.get(BASE + "projects").json()["count"] == 0
    assert pm.get("/api/v1/iam/session").json()["authenticated"] is True


def test_options_and_catalogs_deny_pm_and_requirements_keep_snapshot(admin, setup_project):
    pm, _, _, payload = setup_project
    for endpoint in (
        "options/people",
        "options/customers",
        "options/parents",
        "requirements",
        "customers",
    ):
        assert pm.get(BASE + endpoint).status_code == 403
    assert pm.get("/api/v1/iam/user-options").status_code == 403
    assert pm.get("/api/v1/hr/people").status_code == 403
    project = post(admin, BASE + "projects", payload).json()
    path = BASE + f"requirements/{payload['requirement_id']}"
    original = admin.get(path).json()
    update = {k: v for k, v in original.items() if k not in {"id", "status"}}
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
    baseline_projects = Project.objects.count()
    assert post(admin, BASE + "projects", {**payload, **changes}).status_code == 422
    assert Project.objects.count() == baseline_projects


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
    baseline_projects = Project.objects.count()
    baseline_requests = ProjectInitiationRequest.objects.count()
    baseline_history = ProjectStatusHistory.objects.count()
    # Inject a failure at the audit storage boundary after all three domain writes.
    mocker.patch(
        "modules.annotation.use_cases.creation.record_business_operation",
        side_effect=RuntimeError("audit unavailable"),
    )
    with pytest.raises(RuntimeError, match="audit unavailable"):
        create_project(User.objects.get(is_superuser=True), payload)
    assert Project.objects.count() == baseline_projects
    assert ProjectInitiationRequest.objects.count() == baseline_requests
    assert ProjectStatusHistory.objects.count() == baseline_history
    assert not ProjectCodeSequence.objects.exists()


def test_number_uses_shanghai_date_and_overflow_is_not_truncated(admin, setup_project, mocker):
    from datetime import datetime

    from modules.annotation.models import ProjectCodeSequence

    _, _, _, payload = setup_project
    instant = datetime(2026, 12, 31, 17, 0, tzinfo=UTC)
    from types import SimpleNamespace

    mocker.patch(
        "modules.annotation.use_cases.creation.timezone", new=SimpleNamespace(now=lambda: instant)
    )
    ProjectCodeSequence.objects.create(prefix="AC", business_date="2027-01-01", value=9999)
    response = post(admin, BASE + "projects", payload)
    assert response.json()["project_code"] == "AC2027010110000"


def test_prefix_change_does_not_renumber_and_legacy_collision_is_skipped(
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
    Project.objects.create(project_code="AC202701010001", project_name="历史", customer=customer)
    project = post(admin, BASE + "projects", payload).json()
    assert project["project_code"] == "AC202701010002"
    assert (
        patch(
            admin,
            BASE + f"customers/{customer.pk}",
            {"customer_code": "CLIENT", "customer_name": "客户", "project_prefix": "BC"},
        ).status_code
        == 200
    )
    next_project = post(admin, BASE + "projects", {**payload, "idempotency_key": "next"}).json()
    assert next_project["project_code"] == "BC202701010001"
    assert (
        admin.get(BASE + f"projects/{project['project_id']}").json()["project_code"]
        == "AC202701010002"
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
