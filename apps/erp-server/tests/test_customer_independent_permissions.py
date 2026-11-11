"""Customer read, create, edit, disable and delete are independently enforced."""

import pytest
from django.test import Client

from finance_test_helpers import grant_finance
from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation.models import Customer
from modules.iam.models import FeishuIdentity

pytestmark = pytest.mark.django_db
BASE = "/api/v1/annotation-projects/customers"


@pytest.fixture
def context(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="customer-split")
    grant_finance(person, "customer")
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    customer = Customer.objects.create(
        customer_code="READ-ONLY",
        customer_name="独立权限客户",
        customer_full_name="独立权限客户有限公司",
        taxpayer_id="CUSTOMER-TAX",
        project_prefix="SPLIT",
    )
    return client, person, customer


def grant(person, *operations):
    for operation in operations:
        grant_operation(person, f"annotation.{operation}")


def patch(client, row, **values):
    return client.patch(
        f"{BASE}/{row.pk}", {"version": row.version, **values}, content_type="application/json"
    )


def test_read_only_cannot_create_edit_disable_delete_or_retry(context):
    client, person, row = context
    grant(person, "view_customers")
    assert client.get(BASE).json()["count"] == 1
    assert client.get(f"{BASE}/{row.pk}").json()["taxpayer_id"] == "CUSTOMER-TAX"
    assert patch(client, row, customer_name="禁止修改").status_code == 403
    assert patch(client, row, status="INACTIVE").status_code == 403
    assert client.delete(f"{BASE}/{row.pk}").status_code == 403
    assert client.post(f"{BASE}/{row.pk}/sync/retry").status_code == 403
    assert (
        client.post(
            BASE,
            {"customer_name": "新客户", "customer_full_name": "新客户全称", "taxpayer_id": "NEW"},
            content_type="application/json",
        ).status_code
        == 403
    )
    row.refresh_from_db()
    assert (row.version, row.status, row.customer_name) == (1, "ACTIVE", "独立权限客户")
    assert Customer.objects.count() == 1


def test_create_only_can_create_active_without_reading_existing_customers(context):
    client, person, row = context
    grant(person, "create_customer")
    payload = {
        "customer_name": "新增客户",
        "customer_full_name": "新增客户全称",
        "taxpayer_id": "NEW",
    }
    assert client.get(BASE).status_code == 403
    assert client.get(f"{BASE}/{row.pk}").status_code == 403
    response = client.post(BASE, payload, content_type="application/json")
    assert response.status_code == 200, response.content
    created = response.json()
    assert created["status"] == "ACTIVE"
    assert client.get(f"{BASE}/{created['customer_id']}").status_code == 403
    assert (
        client.post(
            BASE,
            {**payload, "customer_name": "禁止停用新客户", "status": "INACTIVE"},
            content_type="application/json",
        ).status_code
        == 403
    )
    assert Customer.objects.count() == 2


def test_edit_does_not_imply_status_or_delete_and_omission_preserves_status(context):
    client, person, row = context
    grant(person, "view_customers", "edit_customer")
    response = patch(client, row, customer_name="新名称")
    assert response.status_code == 200, response.content
    row.refresh_from_db()
    assert (row.customer_name, row.status) == ("新名称", "ACTIVE")
    assert patch(client, row, customer_name="越权混合", status="INACTIVE").status_code == 403
    assert client.delete(f"{BASE}/{row.pk}").status_code == 403
    row.refresh_from_db()
    assert (row.customer_name, row.status, row.version) == ("新名称", "ACTIVE", 2)


def test_create_only_replay_does_not_reveal_later_profile_edits(context):
    client, person, _ = context
    grant(person, "create_customer")
    payload = {
        "customer_name": "创建时名称",
        "customer_full_name": "创建时全称",
        "taxpayer_id": "ORIGINAL",
        "idempotency_key": "create-only-retry",
    }
    original = client.post(BASE, payload, content_type="application/json").json()
    Customer.objects.filter(pk=original["customer_id"]).update(
        customer_name="后续名称", taxpayer_id="PRIVATE-NEW", version=2
    )
    replay = client.post(BASE, payload, content_type="application/json")
    assert replay.status_code == 200, replay.content
    assert replay.json()["customer_name"] == "创建时名称"
    assert replay.json()["taxpayer_id"] == "ORIGINAL"
    assert Customer.objects.get(pk=original["customer_id"]).taxpayer_id == "PRIVATE-NEW"


def test_status_only_patch_does_not_require_or_modify_profile_fields(context):
    client, person, row = context
    grant(person, "view_customers", "set_customer_status")
    assert patch(client, row, status=None).status_code == 422
    # Disabling legacy incomplete records must not force an unauthorized profile edit.
    Customer.objects.filter(pk=row.pk).update(customer_full_name="", taxpayer_id="")
    assert patch(client, row, customer_name="不能改名").status_code == 403
    response = patch(client, row, status="INACTIVE")
    assert response.status_code == 200, response.content
    row.refresh_from_db()
    assert (row.customer_name, row.customer_full_name, row.taxpayer_id) == ("独立权限客户", "", "")
    assert (row.status, row.version) == ("INACTIVE", 2)
    assert patch(client, row, status="ACTIVE").status_code == 409


def test_delete_only_cannot_edit_and_explicit_read_deny_blocks_delete(context):
    client, person, row = context
    grant(person, "view_customers", "delete_customer")
    assert patch(client, row, customer_name="不能改名").status_code == 403
    deny = grant_operation(person, "annotation.view_customers", effect="deny")
    assert client.delete(f"{BASE}/{row.pk}").status_code == 403
    assert Customer.objects.filter(pk=row.pk).exists()
    deny.delete()
    assert client.delete(f"{BASE}/{row.pk}").status_code == 200
    assert not Customer.objects.filter(pk=row.pk).exists()


def test_coarse_granular_customer_grant_is_not_a_write_fallback(context):
    client, person, row = context
    grant(person, "manage_customers")
    assert client.get(BASE).status_code == 403
    assert patch(client, row, customer_name="不能改名").status_code == 403
