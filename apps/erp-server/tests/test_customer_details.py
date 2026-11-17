import pytest
from django.contrib.auth.models import Permission
from django.test import Client

from finance_test_helpers import grant_finance
from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation import services
from modules.annotation.models import Customer
from modules.audit.models import BusinessOperation
from modules.iam.models import FeishuIdentity

pytestmark = pytest.mark.django_db
BASE = "/api/v1/annotation-projects/customers"


@pytest.fixture(params=[False, True], ids=["legacy", "granular"])
def client(settings, request):
    user, person = create_ready_actor(settings)
    if request.param:
        activate_granular_permissions()
        grant_finance(person, "customer")
        for operation in (
            "view_customers",
            "create_customer",
            "edit_customer",
            "set_customer_status",
            "delete_customer",
        ):
            grant_operation(person, f"annotation.{operation}")
    else:
        user.user_permissions.add(Permission.objects.get(codename="manage_customers"))
    client = Client()
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    client.actor = user
    return client


def create_customer(actor, data):
    output = services.save_customer(
        actor, {"customer_full_name": "测试客户有限公司", "taxpayer_id": "TEST-TAX", **data}
    )
    return Customer.objects.get(pk=output["customer_id"])


def test_detail_roundtrip_and_legacy_update_preserves_financial_fields(client):
    created = client.post(
        BASE,
        {
            "customer_name": "简称",
            "customer_full_name": "  客户全称有限公司  ",
            "taxpayer_id": "  TAX001  ",
            "payment_terms_days": 30,
        },
        content_type="application/json",
    )
    assert created.status_code == 200, created.content
    row = created.json()
    path = f"{BASE}/{row['customer_id']}"
    detail = client.get(path)
    assert detail.status_code == 200
    assert detail.json()["customer_full_name"] == "客户全称有限公司"
    assert detail.json()["taxpayer_id"] == "TAX001"
    assert detail.json()["payment_terms_days"] == 30
    changed = client.patch(
        path,
        {"customer_name": "新简称", "status": "INACTIVE", "version": row["version"]},
        content_type="application/json",
    )
    assert changed.status_code == 200, changed.content
    assert changed.json()["payment_terms_days"] == 30
    assert changed.json()["customer_full_name"] == "客户全称有限公司"
    assert changed.json()["taxpayer_id"] == "TAX001"
    assert changed.json()["customer_code"] == row["customer_code"]
    assert changed.json()["project_prefix"] == row["project_prefix"]
    for query in ("客户全称", "TAX001"):
        assert client.get(BASE, {"search": query}).json()["count"] == 1
    version = changed.json()["version"]
    for days in (0, None):
        updated = client.patch(
            path,
            {
                "customer_name": "新简称",
                "customer_full_name": "客户全称有限公司",
                "taxpayer_id": "TAX001",
                "payment_terms_days": days,
                "version": version,
            },
            content_type="application/json",
        )
        assert updated.status_code == 200, updated.content
        assert updated.json()["payment_terms_days"] == days
        version = updated.json()["version"]
    audit = BusinessOperation.objects.filter(action="customer.updated").order_by("pk").last()
    assert audit.before["payment_terms_days"] == 0
    assert audit.after["payment_terms_days"] is None


@pytest.mark.parametrize("days", [-1, 1.5, True, "30", 2147483648])
def test_rejects_invalid_terms_without_writing(client, days):
    row = create_customer(client.actor, {"customer_name": "原客户"})
    response = client.patch(
        f"{BASE}/{row.pk}",
        {"customer_name": "不应修改", "payment_terms_days": days, "version": row.version},
        content_type="application/json",
    )
    assert response.status_code == 422
    row.refresh_from_db()
    assert row.customer_name == "原客户"
    assert not BusinessOperation.objects.filter(action="customer.updated").exists()


def test_existing_customer_defaults_and_read_access(client):
    row = Customer.objects.create(customer_code="OLD", customer_name="原有简称")
    response = client.get(f"{BASE}/{row.pk}")
    assert response.status_code == 200
    assert response.json()["customer_full_name"] == ""
    assert response.json()["taxpayer_id"] == ""
    assert response.json()["payment_terms_days"] is None
    assert client.get(f"{BASE}/999999").status_code == 404
    client.actor.is_active = False
    client.actor.save(update_fields=["is_active"])
    assert client.get(f"{BASE}/{row.pk}").status_code in {401, 403}
    assert client.patch(
        f"{BASE}/{row.pk}",
        {"customer_name": "禁止修改", "version": row.version},
        content_type="application/json",
    ).status_code in {401, 403}


def test_signed_in_user_without_customer_permission_cannot_read_or_update(settings):
    user, _ = create_ready_actor(settings, suffix="denied")
    row = Customer.objects.create(customer_code="DENY", customer_name="客户")
    client = Client()
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    assert client.get(f"{BASE}/{row.pk}").status_code == 403
    assert (
        client.patch(
            f"{BASE}/{row.pk}",
            {"customer_name": "越权", "version": row.version},
            content_type="application/json",
        ).status_code
        == 403
    )


@pytest.mark.parametrize("name", ["Acme客户", "acme客户", "  ACME客户  ", "\u3000Acme客户\t"])
def test_duplicate_customer_name_rejected_including_inactive(client, name):
    create_customer(client.actor, {"customer_name": "Acme客户", "status": "INACTIVE"})
    before = Customer.objects.count()
    response = client.post(
        BASE,
        {"customer_name": name, "customer_full_name": "客户全名", "taxpayer_id": "TAX001"},
        content_type="application/json",
    )
    assert response.status_code == 409, response.content
    assert response.json()["detail"] == "客户名称已存在，请使用其他名称"
    assert Customer.objects.count() == before


def test_customer_rename_rejects_duplicates_but_allows_own_name(client):
    original = create_customer(client.actor, {"customer_name": "Acme客户"})
    other = create_customer(client.actor, {"customer_name": "另一客户"})
    rejected = client.patch(
        f"{BASE}/{other.pk}",
        {"customer_name": "acme客户", "version": other.version},
        content_type="application/json",
    )
    assert rejected.status_code == 409
    other.refresh_from_db()
    assert other.customer_name == "另一客户"
    accepted = client.patch(
        f"{BASE}/{original.pk}",
        {"customer_name": "  ACME客户  ", "version": original.version},
        content_type="application/json",
    )
    assert accepted.status_code == 200, accepted.content
    assert accepted.json()["customer_name"] == "ACME客户"


def test_customer_update_requires_version_and_rejects_stale_write(client):
    customer = create_customer(client.actor, {"customer_name": "并发客户"})
    path = f"{BASE}/{customer.pk}"
    missing = client.patch(path, {"customer_name": "无版本"}, content_type="application/json")
    assert missing.status_code == 422
    saved = client.patch(
        path,
        {"customer_name": "已更新", "version": customer.version},
        content_type="application/json",
    )
    assert saved.status_code == 200
    stale = client.patch(
        path,
        {"customer_name": "旧数据", "version": customer.version},
        content_type="application/json",
    )
    assert stale.status_code == 409
    customer.refresh_from_db()
    assert customer.customer_name == "已更新"


@pytest.mark.parametrize("granular", [False, True], ids=["legacy", "granular"])
def test_customer_summary_applies_project_scope_before_search_and_pagination(settings, granular):
    from django.core.exceptions import PermissionDenied

    from modules.annotation.models import Project, ProjectRequirement

    actor, person = create_ready_actor(settings, suffix="summary-scope")
    _, other = create_ready_actor(settings, suffix="summary-other")
    if granular:
        activate_granular_permissions()
        grant_finance(person, "customer")
        grant_operation(person, "annotation.view_project", scope="self")
    else:
        actor.user_permissions.add(Permission.objects.get(codename="view_project"))
    own = Customer.objects.create(customer_code="SC-OWN", customer_name="本人客户")
    hidden = Customer.objects.create(customer_code="SC-OTHER", customer_name="他人客户")
    own_requirement = ProjectRequirement.objects.create(name="本人需求", customer=own)
    other_requirement = ProjectRequirement.objects.create(name="他人需求", customer=hidden)
    Project.objects.create(
        project_code="SC-P1",
        project_name="本人项目",
        customer=own,
        pm=person,
        requirement=own_requirement,
        is_legacy=False,
    )
    Project.objects.create(
        project_code="SC-P2",
        project_name="他人项目",
        customer=hidden,
        pm=other,
        requirement=other_requirement,
        is_legacy=False,
    )
    result = services.customer_summary(actor, limit=1)
    assert result["count"] == 1
    assert [row["customer_id"] for row in result["items"]] == [own.pk]
    assert set(result["items"][0]) == {
        "customer_id",
        "customer_code",
        "customer_name",
        "customer_full_name",
    }
    assert services.customer_summary(actor, search="他人客户")["count"] == 0
    assert services.customer_summary(actor, offset=1)["items"] == []
    unrelated, _ = create_ready_actor(settings, suffix="summary-denied")
    with pytest.raises(PermissionDenied):
        services.customer_summary(unrelated)


@pytest.mark.parametrize("field", ["customer_full_name", "taxpayer_id"])
def test_customer_requires_full_name_and_tax_number_on_create_and_edit(client, field):
    data = {
        "customer_name": "必填客户",
        "customer_full_name": "必填客户有限公司",
        "taxpayer_id": "TAX001",
    }
    missing = {**data, field: "  "}
    assert client.post(BASE, missing, content_type="application/json").status_code == 422
    assert not Customer.objects.filter(customer_name="必填客户").exists()
    row = create_customer(client.actor, data)
    response = client.patch(
        f"{BASE}/{row.pk}",
        {"customer_name": "不应更新", field: "", "version": row.version},
        content_type="application/json",
    )
    assert response.status_code == 422
    row.refresh_from_db()
    assert row.customer_name == "必填客户"
    assert getattr(row, field) == data[field]


def test_customer_edit_refreshes_pending_work_but_preserves_acceptance_snapshot(settings):
    from tests.test_customer_billing_and_confirmation import one_acceptance_project

    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    client, _, project, _, group, request, work, _ = one_acceptance_project()
    original_name = request.customer_name
    original_snapshot = group.members.get().snapshot.copy()
    response = client.patch(
        f"{BASE}/{project.customer_id}",
        {
            "customer_name": "客户改名",
            "customer_full_name": "新的购买方全名",
            "taxpayer_id": "NEW-TAX",
            "invoice_project_name": "真实开票项目",
            "tax_classification_code": "3040101",
            "version": project.customer.version,
        },
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    for job in project.customer.finance_syncs.exclude(status="COMPLETE"):
        services.process_customer_finance_sync(job.pk)
    request.refresh_from_db()
    work.refresh_from_db()
    assert request.customer_name == original_name
    assert group.members.get().snapshot == original_snapshot
    assert request.customer_full_name == "新的购买方全名"
    assert work.evidence["members"][0]["customer_full_name"] == "新的购买方全名"
    assert work.evidence["members"][0]["taxpayer_id"] == "NEW-TAX"
    assert work.evidence["members"][0]["invoice_project_name"] == "真实开票项目"

    request.status = "COMPLETED"
    request.save(update_fields=["status"])
    response = client.patch(
        f"{BASE}/{project.customer_id}",
        {
            "customer_name": "再次改名",
            "taxpayer_id": "LATER-TAX",
            "version": response.json()["version"],
        },
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    for job in project.customer.finance_syncs.exclude(status="COMPLETE"):
        services.process_customer_finance_sync(job.pk)
    request.refresh_from_db()
    work.refresh_from_db()
    assert request.taxpayer_id == "NEW-TAX"
    assert work.evidence["members"][0]["taxpayer_id"] == "NEW-TAX"


@pytest.mark.parametrize("name", ["客户ABC", "客户abc", "\t 客户ABC\u3000"])
def test_database_rejects_normalized_customer_name_without_service(name):
    from django.db import IntegrityError, transaction

    Customer.objects.create(customer_code="NAME-ONE", customer_name="客户ABC", status="INACTIVE")
    with pytest.raises(IntegrityError), transaction.atomic():
        Customer.objects.create(customer_code="NAME-TWO", customer_name=name)


def test_customer_database_collision_returns_name_error_and_rolls_back(client, monkeypatch):
    from django.db.models import QuerySet

    create_customer(client.actor, {"customer_name": "并发客户"})
    original = QuerySet.exists

    def stale_precheck(query):
        if query.model is Customer and "name_key" in query.query.annotations:
            return False
        return original(query)

    monkeypatch.setattr(QuerySet, "exists", stale_precheck)
    response = client.post(
        BASE,
        {"customer_name": "并发客户", "customer_full_name": "测试全名", "taxpayer_id": "TEST-TAX"},
        content_type="application/json",
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "客户名称已存在，请使用其他名称"
    assert Customer.objects.filter(customer_name="并发客户").count() == 1
    assert BusinessOperation.objects.filter(action="customer.created").count() == 1
