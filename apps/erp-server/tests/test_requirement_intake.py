import pytest
from django.test import Client

from modules.annotation.models import Customer, ProjectInitiationRequest, ProjectRequirement
from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.iam.models import FeishuIdentity
from modules.iam.services import provision_access

pytestmark = pytest.mark.django_db

CANDIDATES = "/api/v1/annotation-projects/applications/candidates"


def test_requirement_list_returns_customer_business_identity():
    pmo = _actor("CUSTOMER-DISPLAY", admin=True)
    customer = Customer.objects.create(customer_code="KH-REAL", customer_name="真实客户")
    ProjectRequirement.objects.create(name="客户展示需求", customer=customer, is_legacy=False)
    response = pmo.get("/api/v1/annotation-projects/requirements")
    assert response.status_code == 200, response.content
    row = response.json()["items"][0]
    assert row["customer_name"] == "真实客户"
    assert row["customer_code"] == "KH-REAL"
    assert row["customer_id"] == customer.pk


@pytest.fixture
def pricing_context():
    pmo = _actor("PMO-PRICING", admin=True)
    customer = Customer.objects.create(
        customer_code="PRICE", customer_name="计价客户", project_prefix="PRICE"
    )
    return pmo, {
        "name": "计价需求",
        "customer_id": customer.pk,
        "business_type": "标注",
    }


@pytest.mark.parametrize("pricing_method", ["", "包时", "包天", "包月", "计件"])
def test_pricing_supports_empty_or_four_standard_choices(pricing_context, pricing_method):
    pmo, body = pricing_context
    created = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {**body, "pricing_method": pricing_method},
        content_type="application/json",
    )
    assert created.status_code == 200, created.content
    row = created.json()
    assert row["pricing_method"] == pricing_method
    submitted = pmo.post(
        f"/api/v1/annotation-projects/requirements/{row['id']}/submit",
        {"version": row["version"]},
        content_type="application/json",
    )
    assert submitted.status_code == 200, submitted.content
    assert submitted.json()["status"] == "AVAILABLE"


@pytest.mark.parametrize("pricing_method", ["按量", "按人天", "包周", "计件或包天"])
def test_pricing_rejects_nonstandard_creation_without_writes(pricing_context, pricing_method):
    pmo, body = pricing_context
    audit_count = BusinessOperation.objects.count()
    result = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {**body, "pricing_method": pricing_method},
        content_type="application/json",
    )
    assert result.status_code == 422, result.content
    assert not ProjectRequirement.objects.exists()
    assert BusinessOperation.objects.count() == audit_count


@pytest.mark.parametrize("pricing_method", ["按量", "包周", None])
def test_pricing_rejects_nonstandard_updates_without_writes(pricing_context, pricing_method):
    pmo, body = pricing_context
    row = ProjectRequirement.objects.create(**body, pricing_method="计件", is_legacy=False)
    audit_count = BusinessOperation.objects.count()
    result = pmo.patch(
        f"/api/v1/annotation-projects/requirements/{row.pk}",
        {**body, "pricing_method": pricing_method, "version": row.version},
        content_type="application/json",
    )
    assert result.status_code == 422, result.content
    row.refresh_from_db()
    assert row.pricing_method == "计件"
    assert row.version == 1
    assert BusinessOperation.objects.count() == audit_count


def test_pricing_historical_values_are_readable_but_need_correction_for_submit(pricing_context):
    pmo, body = pricing_context
    row = ProjectRequirement.objects.create(**body, pricing_method="按量", is_legacy=False)
    path = f"/api/v1/annotation-projects/requirements/{row.pk}"
    detail = pmo.get(path)
    assert detail.status_code == 200, detail.content
    assert detail.json()["pricing_method"] == "按量"
    submitted = pmo.post(
        f"{path}/submit", {"version": row.version}, content_type="application/json"
    )
    assert submitted.status_code == 200, submitted.content
    assert submitted.json()["status"] == "INCOMPLETE"
    row.refresh_from_db()
    assert row.pricing_method == "按量"
    changed = pmo.patch(
        path,
        {**body, "pricing_method": "包天", "version": row.version},
        content_type="application/json",
    )
    assert changed.status_code == 200, changed.content
    corrected = pmo.post(
        f"{path}/submit", {"version": changed.json()["version"]}, content_type="application/json"
    )
    assert corrected.status_code == 200, corrected.content
    assert corrected.json()["status"] == "AVAILABLE"
    assert corrected.json()["pricing_method"] == "包天"


@pytest.mark.parametrize("status", ["AVAILABLE", "CLAIMING", "CLAIMED"])
@pytest.mark.parametrize("pricing_fields", [{}, {"pricing_method": ""}])
def test_optional_pricing_can_be_cleared_after_submission(pricing_context, status, pricing_fields):
    pmo, body = pricing_context
    row = ProjectRequirement.objects.create(
        **body, pricing_method="计件", status=status, is_legacy=False
    )
    audit_count = BusinessOperation.objects.count()
    result = pmo.patch(
        f"/api/v1/annotation-projects/requirements/{row.pk}",
        {**body, **pricing_fields, "version": row.version},
        content_type="application/json",
    )
    assert result.status_code == 200, result.content
    row.refresh_from_db()
    assert row.pricing_method == ""
    assert row.version == 2
    assert row.status == status
    assert BusinessOperation.objects.count() == audit_count + 1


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


def test_requirement_code_can_be_supplied_or_generated_and_is_unique():
    pmo = _actor("PMO-REQUIREMENT-CODE", admin=True)
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "需求编号客户",
            "project_prefix": "RICODE",
        },
        content_type="application/json",
    ).json()
    body = {
        "name": "可识别编号的需求",
        "customer_id": customer["customer_id"],
        "business_type": "标注",
    }

    supplied = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {**body, "requirement_code": "REQ-2026-001"},
        content_type="application/json",
    )
    assert supplied.status_code == 200, supplied.content
    assert supplied.json()["requirement_code"] == "REQ-2026-001"

    generated = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {**body, "name": "自动编号需求"},
        content_type="application/json",
    )
    assert generated.status_code == 200, generated.content
    assert generated.json()["requirement_code"].startswith("REQ")
    assert generated.json()["requirement_code"] != "REQ-2026-001"

    listing = pmo.get("/api/v1/annotation-projects/requirements")
    assert {row["requirement_code"] for row in listing.json()["items"]} == {
        "REQ-2026-001",
        generated.json()["requirement_code"],
    }
    assert (
        pmo.get("/api/v1/annotation-projects/requirements", {"search": "REQ-2026-001"}).json()[
            "count"
        ]
        == 1
    )

    duplicate = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {**body, "requirement_code": "REQ-2026-001"},
        content_type="application/json",
    )
    assert duplicate.status_code == 409

    blank = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {**body, "name": "空编号需求", "requirement_code": "  "},
        content_type="application/json",
    )
    assert blank.status_code == 200, blank.content
    assert blank.json()["requirement_code"].startswith("REQ")

    renamed = pmo.patch(
        f"/api/v1/annotation-projects/requirements/{supplied.json()['id']}",
        {**body, "version": supplied.json()["version"], "requirement_code": "OTHER"},
        content_type="application/json",
    )
    assert renamed.status_code == 422


def test_requirement_source_text_is_preserved_without_leaking_to_lists_or_audit():
    pmo = _actor("PMO-SOURCE", admin=True)
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "原文客户",
            "project_prefix": "RISOURCE",
        },
        content_type="application/json",
    ).json()
    source_text = "项目名称：语音标注\n客户：原文客户\n人员画像：需有语音经验"
    created = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "语音标注",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "source_text": source_text,
        },
        content_type="application/json",
    )
    assert created.status_code == 200, created.content
    requirement_id = created.json()["id"]
    assert created.json()["source_text"] == source_text
    assert ProjectRequirement.objects.get(pk=requirement_id).source_text == source_text

    detail = pmo.get(f"/api/v1/annotation-projects/requirements/{requirement_id}")
    assert detail.status_code == 200
    assert detail.json()["source_text"] == source_text
    listing = pmo.get("/api/v1/annotation-projects/requirements")
    assert listing.status_code == 200
    assert "source_text" not in listing.json()["items"][0]
    audit = BusinessOperation.objects.get(action="requirement.created", object_id=requirement_id)
    assert "source_text" not in audit.after


def test_requirement_source_text_cannot_be_replaced_when_editing_fields():
    pmo = _actor("PMO-SOURCE-EDIT", admin=True)
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "编辑客户",
            "project_prefix": "RIEDIT",
        },
        content_type="application/json",
    ).json()
    created = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "原需求",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "source_text": "客户原始说明",
        },
        content_type="application/json",
    ).json()
    path = f"/api/v1/annotation-projects/requirements/{created['id']}"
    changed = pmo.patch(
        path,
        {
            "version": created["version"],
            "name": "修订后的需求",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
        },
        content_type="application/json",
    )
    assert changed.status_code == 200, changed.content
    assert changed.json()["source_text"] == "客户原始说明"
    rejected = pmo.patch(
        path,
        {
            "version": changed.json()["version"],
            "name": "恶意改写",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "source_text": "改写原文",
        },
        content_type="application/json",
    )
    assert rejected.status_code == 422
    cleared = pmo.patch(
        path,
        {
            "version": changed.json()["version"],
            "name": "恶意清空",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "source_text": "",
        },
        content_type="application/json",
    )
    assert cleared.status_code == 422
    assert pmo.get(path).json()["name"] == "修订后的需求"
    assert pmo.get(path).json()["source_text"] == "客户原始说明"


def test_submit_marks_complete_requirement_available_and_pm_can_read_it():
    pmo = _actor("PMO", admin=True)
    pm = _actor("PM", permissions=("annotation.view_project",))
    unlinked_pm = _actor("PM-UNLINKED-DETAIL", permissions=("annotation.view_project",))
    unprivileged = _actor("PM-NO-VIEW")
    person = Person.objects.create(employee_no="PM", name="PM")
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "客户",
            "project_prefix": "RISUBMIT",
        },
        content_type="application/json",
    ).json()
    requirement = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "需求",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "pricing_method": "包天",
            "source_text": "只给 PMO 的客户原文",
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
    draft = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "仅管理端草稿",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
        },
        content_type="application/json",
    ).json()
    listing = pm.get("/api/v1/annotation-projects/requirements")
    assert listing.status_code == 200
    assert listing.json()["count"] == 1
    assert listing.json()["items"][0]["status"] == "AVAILABLE"
    detail = pm.get(f"/api/v1/annotation-projects/requirements/{requirement['id']}")
    assert detail.status_code == 200, detail.content
    assert detail.json()["name"] == "需求"
    assert detail.json()["source_text"] == ""
    assert pm.get(f"/api/v1/annotation-projects/requirements/{draft['id']}").status_code == 404
    assert (
        pmo.get(f"/api/v1/annotation-projects/requirements/{requirement['id']}").json()[
            "source_text"
        ]
        == "只给 PMO 的客户原文"
    )
    assert ProjectRequirement.objects.get(pk=requirement["id"]).source_text == "只给 PMO 的客户原文"

    detail_path = f"/api/v1/annotation-projects/requirements/{requirement['id']}"
    detail = pm.get(detail_path)
    assert detail.status_code == 200, detail.content
    assert detail.json()["name"] == "需求"
    assert detail.json()["source_text"] == ""
    assert pmo.get(detail_path).json()["source_text"] == "只给 PMO 的客户原文"
    assert ProjectRequirement.objects.get(pk=requirement["id"]).source_text == "只给 PMO 的客户原文"
    assert pm.get(f"/api/v1/annotation-projects/requirements/{draft['id']}").status_code == 404
    assert unlinked_pm.get(detail_path).status_code == 403
    assert unprivileged.get(detail_path).status_code == 403

    Customer.objects.filter(pk=customer["customer_id"]).update(status="INACTIVE")
    assert pm.get(detail_path).status_code == 200
    Customer.objects.filter(pk=customer["customer_id"]).update(status="ACTIVE")

    ProjectRequirement.objects.filter(pk=requirement["id"]).update(status="CLAIMED")
    assert pm.get(detail_path).status_code == 404


def test_submit_without_pricing_is_available_and_unlinked_user_still_cannot_read():
    pmo = _actor("PMO-INCOMPLETE", admin=True)
    unlinked_pm = _actor("UNLINKED-PM", permissions=("annotation.view_project",))
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "客户2",
            "project_prefix": "RINOPRICE",
        },
        content_type="application/json",
    ).json()
    requirement = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "待补充需求",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
        },
        content_type="application/json",
    ).json()
    response = pmo.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/submit",
        {"version": requirement["version"]},
        content_type="application/json",
    )
    assert response.status_code == 200
    assert response.json()["status"] == "AVAILABLE"
    assert response.json()["pricing_method"] == ""
    assert unlinked_pm.get("/api/v1/annotation-projects/requirements").status_code == 403


def test_requirement_status_filter_counts_matches_before_pagination():
    pmo = _actor("PMO-FILTER", admin=True)
    for name, status in (
        ("旧草稿", "ACTIVE"),
        ("新草稿", "DRAFT"),
        ("待补充", "INCOMPLETE"),
        ("可承接", "AVAILABLE"),
        ("已承接", "CLAIMED"),
    ):
        ProjectRequirement.objects.create(name=name, status=status, is_legacy=False)

    draft = pmo.get(
        "/api/v1/annotation-projects/requirements",
        {"status": "DRAFT", "offset": 1, "limit": 1},
    )
    assert draft.status_code == 200, draft.content
    assert draft.json()["count"] == 2
    assert [row["name"] for row in draft.json()["items"]] == ["旧草稿"]

    available = pmo.get("/api/v1/annotation-projects/requirements", {"status": "AVAILABLE"})
    assert available.status_code == 200, available.content
    assert available.json()["count"] == 1
    assert [row["name"] for row in available.json()["items"]] == ["可承接"]


def test_superuser_can_claim_after_linking_an_active_internal_person():
    admin = _actor("ADMIN-CLAIM", admin=True)
    customer = admin.post(
        "/api/v1/annotation-projects/customers",
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "管理员客户",
            "project_prefix": "RIADMIN",
            "status": "ACTIVE",
        },
        content_type="application/json",
    ).json()
    requirement = admin.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "管理员可承接需求",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "pricing_method": "计件",
        },
        content_type="application/json",
    ).json()
    submitted = admin.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/submit",
        {"version": requirement["version"]},
        content_type="application/json",
    )
    assert submitted.status_code == 200, submitted.content
    assert submitted.json()["status"] == "AVAILABLE"

    claim_path = f"/api/v1/annotation-projects/requirements/{requirement['id']}/claim"
    unlinked = admin.post(
        claim_path,
        {"version": submitted.json()["version"], "idempotency_key": "admin-unlinked"},
        content_type="application/json",
    )
    assert unlinked.status_code == 403

    person = Person.objects.create(employee_no="ADMIN-CLAIM", name="管理员")
    linked = admin.post(
        "/api/v1/iam/person-links",
        {"user_id": admin.session.get("_auth_user_id"), "person_id": person.pk},
        content_type="application/json",
    )
    assert linked.status_code == 200, linked.content
    claimed = admin.post(
        claim_path,
        {"version": submitted.json()["version"], "idempotency_key": "admin-linked"},
        content_type="application/json",
    )
    assert claimed.status_code == 200, claimed.content
    assert claimed.json()["status"] == "EDITING"
    assert claimed.json()["responsible_pm_id"] == person.pk


def test_linked_pmo_can_claim_without_separate_view_project_permission():
    pmo = _actor("PMO-CLAIM-LINKED", permissions=("annotation.manage_all_projects",))
    admin = _actor("ADMIN-LINK-PMO", admin=True)
    person = Person.objects.create(employee_no="PMO-CLAIM-LINKED", name="PMO")
    linked = admin.post(
        "/api/v1/iam/person-links",
        {"user_id": pmo.session.get("_auth_user_id"), "person_id": person.pk},
        content_type="application/json",
    )
    assert linked.status_code == 200, linked.content
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "PMO客户",
            "project_prefix": "RIPMO",
            "status": "ACTIVE",
        },
        content_type="application/json",
    )
    assert customer.status_code == 403
    customer = admin.post(
        "/api/v1/annotation-projects/customers",
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "PMO客户",
            "project_prefix": "RIPMO",
            "status": "ACTIVE",
        },
        content_type="application/json",
    ).json()
    requirement = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "PMO需求",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "pricing_method": "计件",
        },
        content_type="application/json",
    ).json()
    submitted = pmo.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/submit",
        {"version": requirement["version"]},
        content_type="application/json",
    ).json()
    claimed = pmo.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/claim",
        {"version": submitted["version"], "idempotency_key": "pmo-linked"},
        content_type="application/json",
    )
    assert claimed.status_code == 200, claimed.content
    assert claimed.json()["responsible_pm_id"] == person.pk


def test_pm_claims_available_requirement_into_private_application_without_mutating_source():
    pmo = _actor("PMO-CLAIM", admin=True)
    pm = _actor("PM-CLAIM", permissions=("annotation.view_project",))
    person = Person.objects.create(employee_no="PM-CLAIM", name="承接PM")
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "客户3",
            "project_prefix": "RICLAIM",
        },
        content_type="application/json",
    ).json()
    requirement = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "可承接需求",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "pricing_method": "计件",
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
    assert body["snapshot"]["project_name"] == "可承接需求"
    assert body["snapshot"]["customer_id"] == customer["customer_id"]
    assert body["snapshot"]["task_type"] == "标注"
    assert body["snapshot"]["pm_name"] == "承接PM"

    cleared = pm.patch(
        f"/api/v1/annotation-projects/applications/{body['id']}",
        {"version": body["version"], "start_date": None},
        content_type="application/json",
    )
    assert cleared.status_code == 200, cleared.content
    body = cleared.json()
    incomplete = pm.post(
        f"/api/v1/annotation-projects/applications/{body['id']}/submit",
        {"version": body["version"]},
        content_type="application/json",
    )
    assert incomplete.status_code == 422
    assert "起始日期" in incomplete.json()["detail"]
    assert "风险等级" not in incomplete.json()["detail"]
    assert "创建用途" not in incomplete.json()["detail"]
    assert "密级" not in incomplete.json()["detail"]

    source = pmo.get(f"/api/v1/annotation-projects/requirements/{requirement['id']}").json()
    assert source["name"] == "可承接需求"
    assert source["status"] == "CLAIMING"
    assert (
        pm.get(f"/api/v1/annotation-projects/requirements/{requirement['id']}").status_code == 200
    )

    saved = pm.patch(
        f"/api/v1/annotation-projects/applications/{body['id']}",
        {
            "version": body["version"],
            "project_name": "申请项目名",
            "start_date": "2026-10-01",
            "security_level": "L2",
        },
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
    overview = pm.get("/api/v1/annotation-projects/projects/overview-summary")
    assert overview.status_code == 200, overview.content
    assert overview.json()["applications"] == 1
    assert (
        pm.get("/api/v1/annotation-projects/projects/overview-summary", {"mine": "true"}).json()[
            "applications"
        ]
        == 1
    )
    assert (
        pmo.get("/api/v1/annotation-projects/projects/overview-summary").json()["applications"] == 1
    )
    assert (
        pm.get(
            "/api/v1/annotation-projects/projects/overview-summary", {"search": "不存在"}
        ).json()["applications"]
        == 0
    )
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
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "列表客户",
            "project_prefix": "RILIST",
        },
        content_type="application/json",
    ).json()
    application_ids = []
    for index, client in enumerate((pm_one, pm_two), start=1):
        requirement = pmo.post(
            "/api/v1/annotation-projects/requirements",
            {
                "name": f"列表需求{index}",
                "customer_id": customer["customer_id"],
                "business_type": "标注",
                "pricing_method": "计件",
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
        application_ids.append(claimed.json()["id"])

    one = pm_one.get("/api/v1/annotation-projects/applications").json()
    assert one["count"] == 1
    assert one["items"][0]["responsible_pm_id"] == person_one.pk
    all_rows = pmo.get("/api/v1/annotation-projects/applications").json()
    assert all_rows["count"] == 2

    own_drafts = pm_one.get(
        "/api/v1/annotation-projects/applications", {"stage": "ACTIONABLE"}
    ).json()
    assert [item["id"] for item in own_drafts["items"]] == [application_ids[0]]
    assert (
        pmo.get("/api/v1/annotation-projects/applications", {"stage": "ACTIONABLE"}).json()["count"]
        == 0
    )

    ProjectInitiationRequest.objects.filter(pk=application_ids[0]).update(status="SUBMITTED")
    ProjectInitiationRequest.objects.filter(pk=application_ids[1]).update(status="APPROVED")
    pending = pmo.get("/api/v1/annotation-projects/applications", {"stage": "PENDING"}).json()
    assert [item["id"] for item in pending["items"]] == [application_ids[0]]
    assert (
        pm_two.get("/api/v1/annotation-projects/applications", {"stage": "PENDING"}).json()["count"]
        == 0
    )
    approved = pmo.get("/api/v1/annotation-projects/applications", {"stage": "APPROVED"}).json()
    assert [item["id"] for item in approved["items"]] == [application_ids[1]]
    assert (
        pmo.get(
            "/api/v1/annotation-projects/applications",
            {"stage": "PENDING", "search": "列表需求2"},
        ).json()["count"]
        == 0
    )


def test_linked_pmo_can_list_claimable_requirements_without_separate_view_permission():
    admin = _actor("ADMIN-AVAILABLE", admin=True)
    pmo = _actor("PMO-AVAILABLE", permissions=("annotation.manage_all_projects",))
    person = Person.objects.create(employee_no="PMO-AVAILABLE", name="统筹人员")
    customer = admin.post(
        "/api/v1/annotation-projects/customers",
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "可申请客户",
            "project_prefix": "RICLAIMABLE",
        },
        content_type="application/json",
    ).json()
    requirement = admin.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "可申请项目",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "pricing_method": "计件",
        },
        content_type="application/json",
    ).json()
    admin.post(
        f"/api/v1/annotation-projects/requirements/{requirement['id']}/submit",
        {"version": requirement["version"]},
        content_type="application/json",
    )
    assert (
        admin.post(
            "/api/v1/iam/person-links",
            {"user_id": pmo.session.get("_auth_user_id"), "person_id": person.pk},
            content_type="application/json",
        ).status_code
        == 200
    )

    available = pmo.get("/api/v1/annotation-projects/requirements/available")

    assert available.status_code == 200
    assert [item["id"] for item in available.json()["items"]] == [requirement["id"]]
    by_customer = pmo.get(
        "/api/v1/annotation-projects/requirements/available", {"search": "可申请客户"}
    )
    assert [item["id"] for item in by_customer.json()["items"]] == [requirement["id"]]


def test_claim_is_idempotent_for_same_pm_and_conflicts_for_different_requirement():
    pmo = _actor("PMO-IDEMP", admin=True)
    pm = _actor("PM-IDEMP", permissions=("annotation.view_project",))
    person = Person.objects.create(employee_no="PM-IDEMP", name="幂等PM")
    customer = pmo.post(
        "/api/v1/annotation-projects/customers",
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "幂等客户",
            "project_prefix": "RIIDEMPOTENT",
        },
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
                "pricing_method": "计件",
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
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "强撤回客户",
            "project_prefix": "RIFORCE",
        },
        content_type="application/json",
    ).json()
    requirement = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "强撤回需求",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "pricing_method": "计件",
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
        {
            "version": claimed["version"],
            "project_name": "强撤回项目",
            "start_date": "2026-10-01",
            "security_level": "L2",
        },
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
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "未关联客户",
            "project_prefix": "RIUNLINKED",
        },
        content_type="application/json",
    ).json()
    requirement = pmo.post(
        "/api/v1/annotation-projects/requirements",
        {
            "name": "未关联需求",
            "customer_id": customer["customer_id"],
            "business_type": "标注",
            "pricing_method": "计件",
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


@pytest.fixture
def candidate_setup():
    pmo = _actor("CANDIDATE-PMO", admin=True)
    pm = _actor("CANDIDATE-PM", permissions=("annotation.view_project",))
    person = Person.objects.create(employee_no="CANDIDATE-PM", name="候选PM")
    response = pmo.post(
        "/api/v1/iam/person-links",
        {"user_id": pm.session["_auth_user_id"], "person_id": person.pk},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    customer = Customer.objects.create(
        customer_code="CANDIDATE", customer_name="候选客户", project_prefix="CANDIDATE"
    )
    available = ProjectRequirement.objects.create(
        name="候选开放需求",
        requirement_code="REQ-CANDIDATE",
        customer=customer,
        business_type="文本标注",
        status="AVAILABLE",
        is_legacy=False,
        source_text="机密原始需求正文",
    )
    claimed = ProjectRequirement.objects.create(
        name="候选原需求",
        customer=customer,
        status="CLAIMED",
        is_legacy=False,
    )
    draft = ProjectInitiationRequest.objects.create(
        requirement=claimed,
        actor_id=pm.session["_auth_user_id"],
        responsible_pm=person,
        status="EDITING",
        snapshot={
            "project_name": "候选草稿项目",
            "customer_name": "候选客户",
            "pm_name": "候选PM",
            "task_type": "文本标注",
            "source_text": "机密申请快照",
        },
    )
    return pmo, pm, person, available, draft


def test_candidates_share_pagination_search_and_only_safe_list_fields(candidate_setup):
    from datetime import UTC, datetime

    _, pm, _, available, draft = candidate_setup
    same_time = datetime(2026, 9, 30, 0, 0, tzinfo=UTC)
    ProjectRequirement.objects.filter(pk=available.pk).update(updated_at=same_time)
    ProjectInitiationRequest.objects.filter(pk=draft.pk).update(updated_at=same_time)
    response = pm.get(CANDIDATES, {"search": " 候选 ", "limit": 1})
    assert response.status_code == 200, response.content
    first = response.json()
    second = pm.get(CANDIDATES, {"search": "候选", "limit": 1, "offset": 1}).json()
    assert first["count"] == second["count"] == 2
    assert first["can_claim"] is True
    items = first["items"] + second["items"]
    assert {row["row_key"] for row in items} == {
        f"REQUIREMENT:{available.pk}",
        f"APPLICATION:{draft.pk}",
    }
    assert {row["project_name"] for row in items} == {"候选开放需求", "候选草稿项目"}
    assert all(row["project_code"] is None for row in items)
    assert all("snapshot" not in row and "source_text" not in row for row in items)
    assert "机密" not in str(items)
    assert pm.get(CANDIDATES, {"search": "REQ-CANDIDATE"}).json()["count"] == 1
    assert pm.get(CANDIDATES, {"search": "草稿"}).json()["count"] == 1
    assert pm.get(CANDIDATES, {"search": "不存在"}).json()["count"] == 0
    assert pm.get(CANDIDATES, {"offset": -1}).status_code == 422
    assert pm.get(CANDIDATES, {"limit": 101}).status_code == 422


def test_candidates_never_expose_others_drafts_even_to_pmo(candidate_setup):
    pmo, pm, person, available, draft = candidate_setup
    outsider = _actor("CANDIDATE-OTHER", permissions=("annotation.view_project",))
    other_person = Person.objects.create(employee_no="CANDIDATE-OTHER", name="其他PM")
    pmo.post(
        "/api/v1/iam/person-links",
        {"user_id": outsider.session["_auth_user_id"], "person_id": other_person.pk},
        content_type="application/json",
    )
    for status in ("EDITING", "RETURNED", "SUBMITTED", "APPROVED", "WITHDRAWN"):
        ProjectInitiationRequest.objects.create(
            requirement=draft.requirement,
            actor_id=outsider.session["_auth_user_id"],
            responsible_pm=other_person,
            status=status,
            snapshot={"project_name": f"其他{status}"},
        )
    # Submitted/approved/withdrawn applications do not belong in the actionable tab.
    ProjectInitiationRequest.objects.create(
        requirement=draft.requirement,
        actor_id=pm.session["_auth_user_id"],
        responsible_pm=person,
        status="SUBMITTED",
        snapshot={"project_name": "本人已提交"},
    )
    mine = pm.get(CANDIDATES)
    assert mine.status_code == 200, mine.content
    assert {row["row_key"] for row in mine.json()["items"]} == {
        f"REQUIREMENT:{available.pk}",
        f"APPLICATION:{draft.pk}",
    }
    admin_page = pmo.get(CANDIDATES)
    assert admin_page.status_code == 200, admin_page.content
    assert admin_page.json() == {"can_claim": False, "count": 0, "items": []}
    draft.status = "RETURNED"
    draft.save(update_fields=["status"])
    assert "RETURNED" in {row["status"] for row in pm.get(CANDIDATES).json()["items"]}


def test_candidates_unlinked_admin_keeps_own_draft_without_claimable_requirements(candidate_setup):
    pmo, _, person, _, draft = candidate_setup
    draft.actor_id = pmo.session["_auth_user_id"]
    draft.responsible_pm = person
    draft.save(update_fields=["actor", "responsible_pm"])
    response = pmo.get(CANDIDATES)
    assert response.status_code == 200, response.content
    assert response.json()["can_claim"] is False
    assert [row["row_key"] for row in response.json()["items"]] == [f"APPLICATION:{draft.pk}"]
    denied = _actor("CANDIDATE-NO-PERMISSION")
    assert denied.get(CANDIDATES).status_code == 403
    assert Client().get(CANDIDATES).status_code == 401


def test_candidates_hide_invalid_requirements_and_replace_claimed_row(candidate_setup):
    _, pm, _, available, draft = candidate_setup
    for status in ("ACTIVE", "DRAFT", "INCOMPLETE", "CLAIMED"):
        ProjectRequirement.objects.create(
            name=f"不可承接{status}",
            customer=available.customer,
            status=status,
            is_legacy=False,
        )
    ProjectRequirement.objects.create(
        name="历史需求",
        customer=available.customer,
        status="AVAILABLE",
        is_legacy=True,
    )
    inactive_customer = Customer.objects.create(
        customer_code="INACTIVE",
        customer_name="停用客户",
        project_prefix="INACTIVE",
        status="INACTIVE",
    )
    inactive_requirement = ProjectRequirement.objects.create(
        name="客户停用需求",
        customer=inactive_customer,
        status="AVAILABLE",
        is_legacy=False,
    )
    assert pm.get(CANDIDATES).json()["count"] == 3
    claim = pm.post(
        f"/api/v1/annotation-projects/requirements/{available.pk}/claim",
        {"version": available.version, "idempotency_key": "candidate-claim"},
        content_type="application/json",
    )
    assert claim.status_code == 200, claim.content
    page = pm.get(CANDIDATES).json()
    assert page["count"] == 3
    assert {row["row_key"] for row in page["items"]} == {
        f"APPLICATION:{draft.pk}",
        f"REQUIREMENT:{inactive_requirement.pk}",
        f"APPLICATION:{claim.json()['id']}",
    }
    withdraw = pm.post(
        f"/api/v1/annotation-projects/applications/{claim.json()['id']}/withdraw",
        {"version": claim.json()["version"], "reason": "候选列表验收"},
        content_type="application/json",
    )
    assert withdraw.status_code == 200, withdraw.content
    page = pm.get(CANDIDATES).json()
    assert page["count"] == 3
    assert {row["row_key"] for row in page["items"]} == {
        f"APPLICATION:{draft.pk}",
        f"REQUIREMENT:{inactive_requirement.pk}",
        f"REQUIREMENT:{available.pk}",
    }
