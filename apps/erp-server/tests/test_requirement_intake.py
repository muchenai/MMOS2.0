import pytest
from django.test import Client

from modules.hr.models import Person
from modules.iam.models import FeishuIdentity
from modules.iam.services import provision_access

pytestmark = pytest.mark.django_db


def _actor(employee_no, *, admin=False, permissions=()):
    from django.contrib.auth.models import Permission

    grant = provision_access(
        tenant_key="intake-tenant",
        employee_no=employee_no,
        display_name=employee_no,
        administrator=admin,
    )
    for value in permissions:
        app, codename = value.split(".")
        grant.user.user_permissions.add(
            Permission.objects.get(content_type__app_label=app, codename=codename)
        )
    identity = FeishuIdentity.objects.create(
        user=grant.user,
        app_id="intake-test",
        tenant_key="intake-tenant",
        open_id=f"open-{employee_no}",
        employee_no=employee_no,
    )
    client = Client()
    client.force_login(grant.user)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = grant.user.auth_version
    session.save()
    return client


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "intake-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["intake-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def _claimed_application_for_access_test(employee_no):
    pmo = _actor(f"PMO-{employee_no}", admin=True)
    pm = _actor(employee_no, permissions=("annotation.view_project",))
    person = Person.objects.create(employee_no=employee_no, name=f"{employee_no} PM")
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {
            "customer_code": employee_no,
            "customer_name": f"{employee_no} 客户",
            "project_prefix": "ACCESS",
        },
        content_type="application/json",
    ).json()
    requirement = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": f"{employee_no} 需求",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "pricing_method": "按量",
        },
        content_type="application/json",
    ).json()
    submitted = pmo.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/submit",
        {"version": requirement["version"]},
        content_type="application/json",
    )
    assert submitted.status_code == 200, submitted.content
    linked = pmo.post(
        "/api/v1/iam/person-links",
        {"user_id": pm.session.get("_auth_user_id"), "person_id": person.pk},
        content_type="application/json",
    )
    assert linked.status_code == 200, linked.content
    claimed = pm.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/claim",
        {"version": submitted.json()["version"], "idempotency_key": f"{employee_no}-claim"},
        content_type="application/json",
    )
    assert claimed.status_code == 200, claimed.content
    return pmo, pm, person, claimed.json()


def test_submit_marks_complete_requirement_available_and_pm_can_read_it():
    pmo = _actor("PMO", admin=True)
    pm = _actor("PM", permissions=("annotation.view_project",))
    person = Person.objects.create(employee_no="PM", name="PM")
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {"customer_code": "C", "customer_name": "客户", "project_prefix": "C"},
        content_type="application/json",
    ).json()
    requirement = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "需求",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "pricing_method": "按人天",
        },
        content_type="application/json",
    ).json()
    link = pmo.post(
        "/api/v1/iam/person-links",
        {"user_id": pm.session.get("_auth_user_id"), "person_id": person.pk},
        content_type="application/json",
    )
    assert link.status_code == 200, link.content
    response = pmo.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/submit",
        {"version": requirement["version"]},
        content_type="application/json",
    )
    assert response.status_code == 200
    assert response.json()["status"] == "AVAILABLE"
    assert pm.get("/api/v1/annotation-projects/requirements/available").status_code == 200
    assert pmo.get("/api/v1/annotation-projects/requirements/available").status_code == 200


def test_submit_publishes_without_pricing_and_keeps_blank_business_type_incomplete():
    from modules.annotation.models import ProjectRequirement

    pmo = _actor("PMO-INCOMPLETE", admin=True)
    unlinked_pm = _actor("UNLINKED-PM", permissions=("annotation.view_project",))
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {"customer_code": "C2", "customer_name": "客户2", "project_prefix": "C2"},
        content_type="application/json",
    ).json()
    requirement = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "待补充需求",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "source_text": "客户原始需求",
        },
        content_type="application/json",
    ).json()
    assert requirement["source_text"] == "客户原始需求"
    assert requirement["customer_name"] == "客户2"
    response = pmo.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/submit",
        {"version": requirement["version"]},
        content_type="application/json",
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "AVAILABLE"
    assert body["customer_name"] == "客户2"
    assert body["created_at"]
    assert body["pricing_method"] == ""
    ProjectRequirement.objects.filter(pk=requirement["id"]).update(business_type="")
    incomplete = pmo.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/submit",
        {"version": body["version"]},
        content_type="application/json",
    )
    assert incomplete.status_code == 200
    assert incomplete.json()["status"] == "INCOMPLETE"
    listed = pmo.get("/api/v1/annotation-projects/requirements?status=AVAILABLE")
    assert listed.status_code == 200
    assert requirement["id"] not in [item["id"] for item in listed.json()["items"]]
    assert unlinked_pm.get("/api/v1/annotation-projects/requirements/available").status_code == 403


def test_pm_claims_available_requirement_into_private_application_without_mutating_source():
    pmo = _actor("PMO-CLAIM", admin=True)
    pm = _actor("PM-CLAIM", permissions=("annotation.view_project",))
    person = Person.objects.create(employee_no="PM-CLAIM", name="承接PM")
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {"customer_code": "C3", "customer_name": "客户3", "project_prefix": "C3"},
        content_type="application/json",
    ).json()
    requirement = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "可承接需求",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "pricing_method": "按量",
        },
        content_type="application/json",
    ).json()
    pmo.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/submit",
        {"version": requirement["version"]},
        content_type="application/json",
    )
    link = pmo.post(
        "/api/v1/iam/person-links",
        {"user_id": pm.session.get("_auth_user_id"), "person_id": person.pk},
        content_type="application/json",
    )
    assert link.status_code == 200
    claimed = pm.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/claim",
        {"version": 2, "idempotency_key": "claim-1"},
        content_type="application/json",
    )
    assert claimed.status_code == 200, claimed.content
    body = claimed.json()
    assert body["status"] == "EDITING"
    assert body["requirement_id"] == requirement["id"]
    assert body["responsible_pm_id"] == person.pk
    assert body["snapshot"]["name"] == "可承接需求"

    source = pmo.get(f"/api/v1/annotation-projects/requirements/{requirement['id']}").json()
    assert source["name"] == "可承接需求"
    assert source["status"] == "CLAIMED"

    saved = pm.patch(
        f"/api/v1/annotation-projects/applications/{body['id']}",
        {"version": body["version"], "project_name": "申请项目名", "purpose": "试标用途"},
        content_type="application/json",
    )
    assert saved.status_code == 200, saved.content
    assert saved.json()["snapshot"]["project_name"] == "申请项目名"
    submitted = pm.post(
        f"/api/v1/annotation-projects/applications/{body['id']}/submit",
        {"version": saved.json()["version"]},
        content_type="application/json",
    )
    assert submitted.status_code == 200
    withdrawn = pm.post(
        f"/api/v1/annotation-projects/applications/{body['id']}/withdraw",
        {"version": submitted.json()["version"], "reason": "暂缓"},
        content_type="application/json",
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json()["status"] == "WITHDRAWN"
    source = pmo.get(f"/api/v1/annotation-projects/requirements/{requirement['id']}").json()
    assert source["status"] == "AVAILABLE"


def test_application_list_is_scoped_to_pm_and_pmo_can_see_all():
    pmo = _actor("PMO-LIST", admin=True)
    pm_one = _actor("PM-LIST-1", permissions=("annotation.view_project",))
    pm_two = _actor("PM-LIST-2", permissions=("annotation.view_project",))
    person_one = Person.objects.create(employee_no="PM-LIST-1", name="一号PM")
    person_two = Person.objects.create(employee_no="PM-LIST-2", name="二号PM")
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {"customer_code": "CL", "customer_name": "列表客户", "project_prefix": "CL"},
        content_type="application/json",
    ).json()
    for index, client in enumerate((pm_one, pm_two), start=1):
        requirement = pmo.post(
            "/api/v1/annotation-projects/requirements",
            {
                "name": f"列表需求{index}",
                "customer_id": customer["customer_id"],
                "business_type": "标注",
                "pricing_method": "按量",
            },
            content_type="application/json",
        ).json()
        pmo.post(
            f"/api/v1/annotation-projects/requirements/{requirement['id']}/submit",
            {"version": requirement["version"]},
            content_type="application/json",
        )
        person = person_one if index == 1 else person_two
        linked = pmo.post(
            "/api/v1/iam/person-links",
            {"user_id": client.session.get("_auth_user_id"), "person_id": person.pk},
            content_type="application/json",
        )
        assert linked.status_code == 200
        claimed = client.post(
            f"/api/v1/annotation-projects/requirements/{requirement['id']}/claim",
            {"version": 2, "idempotency_key": f"list-{index}"},
            content_type="application/json",
        )
        assert claimed.status_code == 200

    one = pm_one.get("/api/v1/annotation-projects/applications").json()
    assert one["count"] == 1
    assert one["items"][0]["responsible_pm_id"] == person_one.pk
    all_rows = pmo.get("/api/v1/annotation-projects/applications").json()
    assert all_rows["count"] == 2

    searched = pm_one.get(
        "/api/v1/annotation-projects/applications",
        {"search": "列表需求2"},
    )
    assert searched.status_code == 200
    assert searched.json() == {"count": 0, "items": []}

    unlinked = _actor("PM-LIST-UNLINKED", permissions=("annotation.view_project",))
    assert unlinked.get("/api/v1/annotation-projects/applications").status_code == 403


def test_application_detail_requires_current_project_view_permission():
    from django.contrib.auth.models import Permission

    pmo, pm, _, application = _claimed_application_for_access_test("PM-DETAIL-ACCESS")
    identity = FeishuIdentity.objects.get(pk=pm.session["iam_identity_id"])
    identity.user.user_permissions.remove(
        Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    )

    response = pm.get(f"/api/v1/annotation-projects/applications/{application['id']}")

    assert response.status_code == 403
    pmo_response = pmo.get(f"/api/v1/annotation-projects/applications/{application['id']}")
    assert pmo_response.status_code == 200


def test_application_save_requires_current_active_internal_person():
    pmo, pm, person, application = _claimed_application_for_access_test("PM-SAVE-ACCESS")
    person.status = "INACTIVE"
    person.save(update_fields=["status", "updated_at"])

    response = pm.patch(
        f"/api/v1/annotation-projects/applications/{application['id']}",
        {
            "version": application["version"],
            "project_name": "不应保存",
            "purpose": "权限已失效",
        },
        content_type="application/json",
    )

    assert response.status_code == 403
    unchanged = pmo.get(f"/api/v1/annotation-projects/applications/{application['id']}").json()
    assert unchanged["version"] == application["version"]
    assert "project_name" not in unchanged["snapshot"]


def test_claim_is_idempotent_for_same_pm_and_conflicts_for_different_requirement():
    pmo = _actor("PMO-IDEMP", admin=True)
    pm = _actor("PM-IDEMP", permissions=("annotation.view_project",))
    person = Person.objects.create(employee_no="PM-IDEMP", name="幂等PM")
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {"customer_code": "CI", "customer_name": "幂等客户", "project_prefix": "CI"},
        content_type="application/json",
    ).json()
    requirements = []
    for index in range(2):
        row = pmo.post(
            "/api/v1/annotation-projects/requirements",
            {
                "name": f"幂等需求{index}",
                "customer_id": customer["customer_id"],
                "business_type": "标注",
                "pricing_method": "按量",
            },
            content_type="application/json",
        ).json()
        pmo.post(
            f"/api/v1/annotation-projects/requirements/{row['id']}/submit",
            {"version": row["version"]},
            content_type="application/json",
        )
        requirements.append(row)
    assert (
        pmo.post(
            "/api/v1/iam/person-links",
            {"user_id": pm.session.get("_auth_user_id"), "person_id": person.pk},
            content_type="application/json",
        ).status_code
        == 200
    )
    path = f"/api/v1/annotation-projects/requirements/{requirements[0]['id']}/claim"
    first = pm.post(
        path, {"version": 2, "idempotency_key": "same-key"}, content_type="application/json"
    )
    second = pm.post(
        path, {"version": 2, "idempotency_key": "same-key"}, content_type="application/json"
    )
    assert first.status_code == second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    conflict = pm.post(
        f"/api/v1/annotation-projects/requirements/{requirements[1]['id']}/claim",
        {"version": 2, "idempotency_key": "same-key"},
        content_type="application/json",
    )
    assert conflict.status_code == 409


def test_pmo_can_force_withdraw_submitted_application_and_release_requirement():
    pmo = _actor("PMO-FORCE", admin=True)
    pm = _actor("PM-FORCE", permissions=("annotation.view_project",))
    person = Person.objects.create(employee_no="PM-FORCE", name="强撤回PM")
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {"customer_code": "CF", "customer_name": "强撤回客户", "project_prefix": "CF"},
        content_type="application/json",
    ).json()
    requirement = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "强撤回需求",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "pricing_method": "按量",
        },
        content_type="application/json",
    ).json()
    pmo.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/submit",
        {"version": requirement["version"]},
        content_type="application/json",
    )
    assert (
        pmo.post(
            "/api/v1/iam/person-links",
            {"user_id": pm.session.get("_auth_user_id"), "person_id": person.pk},
            content_type="application/json",
        ).status_code
        == 200
    )
    claimed = pm.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/claim",
        {"version": 2, "idempotency_key": "force-1"},
        content_type="application/json",
    ).json()
    saved = pm.patch(
        f"/api/v1/annotation-projects/applications/{claimed['id']}",
        {"version": claimed["version"], "project_name": "强撤回项目", "purpose": "暂停验证"},
        content_type="application/json",
    ).json()
    submitted = pm.post(
        f"/api/v1/annotation-projects/applications/{claimed['id']}/submit",
        {"version": saved["version"]},
        content_type="application/json",
    ).json()
    response = pmo.post(
        f"/api/v1/annotation-projects/applications/{claimed['id']}/force-withdraw",
        {"version": submitted["version"], "reason": "项目暂停"},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "WITHDRAWN"
    assert (
        pmo.get(f"/api/v1/annotation-projects/requirements/{requirement['id']}").json()["status"]
        == "AVAILABLE"
    )


def test_unlinked_pm_cannot_claim_even_with_project_permission():
    pmo = _actor("PMO-UNLINKED", admin=True)
    pm = _actor("PM-UNLINKED", permissions=("annotation.view_project",))
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {"customer_code": "CU", "customer_name": "未关联客户", "project_prefix": "CU"},
        content_type="application/json",
    ).json()
    requirement = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "未关联需求",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "pricing_method": "按量",
        },
        content_type="application/json",
    ).json()
    pmo.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/submit",
        {"version": requirement["version"]},
        content_type="application/json",
    )
    response = pm.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/claim",
        {"version": 2, "idempotency_key": "unlinked"},
        content_type="application/json",
    )
    assert response.status_code == 403
