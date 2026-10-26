import pytest
from django.contrib.auth.models import Permission
from django.test import Client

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
        grant_operation(person, "annotation.manage_customers")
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
        path, {"customer_name": "新简称", "status": "INACTIVE"}, content_type="application/json"
    )
    assert changed.status_code == 200, changed.content
    assert changed.json()["payment_terms_days"] == 30
    assert changed.json()["customer_full_name"] == "客户全称有限公司"
    assert changed.json()["taxpayer_id"] == "TAX001"
    assert changed.json()["customer_code"] == row["customer_code"]
    assert changed.json()["project_prefix"] == row["project_prefix"]
    for query in ("客户全称", "TAX001"):
        assert client.get(BASE, {"search": query}).json()["count"] == 1
    for days in (0, None):
        updated = client.patch(
            path,
            {
                "customer_name": "新简称",
                "customer_full_name": "",
                "taxpayer_id": "",
                "payment_terms_days": days,
            },
            content_type="application/json",
        )
        assert updated.status_code == 200, updated.content
        assert updated.json()["payment_terms_days"] == days
    audit = BusinessOperation.objects.filter(action="customer.updated").order_by("pk").last()
    assert audit.before["payment_terms_days"] == 0
    assert audit.after["payment_terms_days"] is None


@pytest.mark.parametrize("days", [-1, 1.5, True, "30", 2147483648])
def test_rejects_invalid_terms_without_writing(client, days):
    row = services.save_customer(client.actor, {"customer_name": "原客户"})
    response = client.patch(
        f"{BASE}/{row.pk}",
        {"customer_name": "不应修改", "payment_terms_days": days},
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
        f"{BASE}/{row.pk}", {"customer_name": "禁止修改"}, content_type="application/json"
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
            f"{BASE}/{row.pk}", {"customer_name": "越权"}, content_type="application/json"
        ).status_code
        == 403
    )
