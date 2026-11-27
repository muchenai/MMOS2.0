"""Customer read, create, edit, disable and delete are independently enforced.

Since 8c15158d (11-10) status and financial details belong to company subjects, so
disabling is checked on the company endpoint, and deletes carry the current version.
"""

import pytest
from django.test import Client

from finance_test_helpers import grant_finance
from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation.models import Customer, CustomerCompany
from modules.iam.models import FeishuIdentity

pytestmark = pytest.mark.django_db
BASE = "/api/v1/annotation-projects/customers"
COMPANY_BASE = "/api/v1/annotation-projects/customer-companies"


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
        project_prefix="SPLIT",
    )
    CustomerCompany.objects.create(
        company_code="READ-ONLY-CO",
        customer=customer,
        short_name="独立权限公司",
        full_name="独立权限客户有限公司",
        taxpayer_id="CUSTOMER-TAX",
    )
    return client, person, customer


def grant(person, *operations):
    for operation in operations:
        grant_operation(person, f"annotation.{operation}")


def patch(client, row, **values):
    return client.patch(
        f"{BASE}/{row.pk}", {"version": row.version, **values}, content_type="application/json"
    )


def delete(client, row):
    return client.delete(
        f"{BASE}/{row.pk}", {"version": row.version}, content_type="application/json"
    )


def company_of(customer):
    return CustomerCompany.objects.get(customer=customer)


def patch_company(client, company, **values):
    return client.patch(
        f"{COMPANY_BASE}/{company.pk}",
        {"version": company.version, **values},
        content_type="application/json",
    )


def delete_company(client, company):
    return client.delete(
        f"{COMPANY_BASE}/{company.pk}",
        {"version": company.version},
        content_type="application/json",
    )


def test_read_only_cannot_create_edit_disable_delete_or_retry(context):
    client, person, row = context
    grant(person, "view_customers")
    company = company_of(row)
    assert client.get(BASE).json()["count"] == 1
    assert client.get(f"{COMPANY_BASE}/{company.pk}").json()["taxpayer_id"] == "CUSTOMER-TAX"
    assert patch(client, row, customer_name="禁止修改").status_code == 403
    assert patch_company(client, company, status="INACTIVE").status_code == 403
    assert delete(client, row).status_code == 403
    assert delete_company(client, company).status_code == 403
    assert client.post(f"{BASE}/{row.pk}/sync/retry").status_code == 403
    assert (
        client.post(
            BASE,
            {"customer_name": "新客户", "project_prefix": "NEW"},
            content_type="application/json",
        ).status_code
        == 403
    )
    row.refresh_from_db()
    company.refresh_from_db()
    assert (row.version, row.customer_name) == (1, "独立权限客户")
    assert (company.version, company.status) == (1, "ACTIVE")
    assert Customer.objects.count() == 1


def test_create_only_can_create_active_without_reading_existing_customers(context):
    client, person, row = context
    grant(person, "create_customer")
    payload = {"customer_name": "新增客户", "project_prefix": "NEWADD"}
    assert client.get(BASE).status_code == 403
    assert client.get(f"{BASE}/{row.pk}").status_code == 403
    response = client.post(BASE, payload, content_type="application/json")
    assert response.status_code == 200, response.content
    created = response.json()
    assert created["status"] == "ACTIVE"
    assert client.get(f"{BASE}/{created['customer_id']}").status_code == 403
    # Customer status is not maintainable at all since 8c15158d, so even an inactive
    # create is rejected before any status permission applies.
    inactive = client.post(
        BASE,
        {"customer_name": "禁止停用新客户", "project_prefix": "NOSTOP", "status": "INACTIVE"},
        content_type="application/json",
    )
    assert inactive.status_code == 422
    assert Customer.objects.count() == 2


def test_edit_does_not_imply_status_or_delete_and_omission_preserves_status(context):
    client, person, row = context
    grant(person, "view_customers", "edit_customer")
    company = company_of(row)
    response = patch(client, row, customer_name="新名称")
    assert response.status_code == 200, response.content
    row.refresh_from_db()
    assert (row.customer_name, row.status) == ("新名称", "ACTIVE")
    assert (
        patch_company(client, company, short_name="越权混合", status="INACTIVE").status_code == 403
    )
    assert delete(client, row).status_code == 403
    assert delete_company(client, company).status_code == 403
    row.refresh_from_db()
    company.refresh_from_db()
    assert (row.customer_name, row.status, row.version) == ("新名称", "ACTIVE", 2)
    assert (company.short_name, company.status, company.version) == ("独立权限公司", "ACTIVE", 1)


def test_create_only_replay_does_not_reveal_later_profile_edits(context):
    client, person, _ = context
    grant(person, "create_customer")
    payload = {
        "customer_name": "创建时名称",
        "project_prefix": "REPLAY",
        "idempotency_key": "create-only-retry",
    }
    original = client.post(BASE, payload, content_type="application/json")
    assert original.status_code == 200, original.content
    created = original.json()
    # Only the name can still be edited on a customer; financial details moved to companies.
    Customer.objects.filter(pk=created["customer_id"]).update(customer_name="后续名称", version=2)
    replay = client.post(BASE, payload, content_type="application/json")
    assert replay.status_code == 200, replay.content
    assert replay.json()["customer_name"] == "创建时名称"
    assert replay.json()["version"] == 1
    assert Customer.objects.get(pk=created["customer_id"]).customer_name == "后续名称"


def test_status_only_patch_does_not_require_or_modify_profile_fields(context):
    client, person, row = context
    grant(person, "view_customers", "set_customer_status")
    company = company_of(row)
    assert patch_company(client, company, status=None).status_code == 422
    # Disabling legacy incomplete records must not force an unauthorized profile edit.
    # The database requires a tax ID, so only the full name can be missing.
    CustomerCompany.objects.filter(pk=company.pk).update(full_name="")
    assert patch_company(client, company, short_name="不能改名").status_code == 403
    response = patch_company(client, company, status="INACTIVE")
    assert response.status_code == 200, response.content
    company.refresh_from_db()
    assert (company.short_name, company.full_name, company.taxpayer_id) == (
        "独立权限公司",
        "",
        "CUSTOMER-TAX",
    )
    assert (company.status, company.version) == ("INACTIVE", 2)
    assert patch_company(client, company, status="ACTIVE").status_code == 409


def test_delete_only_cannot_edit_and_explicit_read_deny_blocks_delete(context):
    client, person, row = context
    grant(person, "view_customers", "delete_customer")
    company = company_of(row)
    assert patch(client, row, customer_name="不能改名").status_code == 403
    assert patch_company(client, company, short_name="不能改名").status_code == 403
    deny = grant_operation(person, "annotation.view_customers", effect="deny")
    assert delete_company(client, company).status_code == 403
    assert delete(client, row).status_code == 403
    assert CustomerCompany.objects.filter(pk=company.pk).exists()
    assert Customer.objects.filter(pk=row.pk).exists()
    deny.delete()
    # The company subject blocks deleting its customer, so it is deleted first.
    assert delete_company(client, company).status_code == 200
    assert not CustomerCompany.objects.filter(pk=company.pk).exists()
    assert delete(client, row).status_code == 200
    assert not Customer.objects.filter(pk=row.pk).exists()


def test_coarse_granular_customer_grant_is_not_a_write_fallback(context):
    client, person, row = context
    grant(person, "manage_customers")
    assert client.get(BASE).status_code == 403
    assert patch(client, row, customer_name="不能改名").status_code == 403
