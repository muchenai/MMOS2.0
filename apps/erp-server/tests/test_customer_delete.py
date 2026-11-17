import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from finance_test_helpers import grant_finance, saved_customer_model
from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation import services
from modules.annotation.models import (
    Customer,
    Project,
    ProjectInitiationRequest,
    ProjectRequirement,
)
from modules.audit.models import BusinessOperation

pytestmark = pytest.mark.django_db


@pytest.fixture
def actor(settings):
    actor, person = create_ready_actor(settings)
    actor.user_permissions.add(Permission.objects.get(codename="manage_customers"))
    return actor, person


@pytest.mark.parametrize("granular", [False, True])
def test_delete_unused_customer_audits_and_does_not_reuse_numbers(actor, granular):
    user, person = actor
    if granular:
        activate_granular_permissions()
        grant_finance(person, "customer")
        for operation in ("view_customers", "create_customer", "delete_customer"):
            grant_operation(person, f"annotation.{operation}")
    customer = saved_customer_model(
        user,
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "删除测试",
        },
    )
    pk, code, prefix = customer.pk, customer.customer_code, customer.project_prefix
    assert services.delete_customer(user, pk, version=customer.version) == {
        "customer_id": pk,
        "deleted": True,
    }
    assert not Customer.objects.filter(pk=pk).exists()
    audit = BusinessOperation.objects.get(action="customer.deleted")
    assert audit.before == {
        "customer_code": code,
        "customer_name": "删除测试",
        "project_prefix": prefix,
        "status": "ACTIVE",
        "requires_quotation_signing": False,
    }
    assert audit.after == {}
    assert services.delete_customer(user, pk, version=customer.version) == {
        "customer_id": pk,
        "deleted": True,
    }
    following = saved_customer_model(
        user,
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "后续客户",
        },
    )
    assert following.customer_code != code
    assert following.project_prefix != prefix


@pytest.mark.parametrize("granular", [False, True])
def test_delete_requires_customer_permission(actor, granular):
    user, _ = actor
    user.user_permissions.clear()
    if granular:
        activate_granular_permissions()
    customer = Customer.objects.create(customer_code="deny", customer_name="无权限")
    with pytest.raises(PermissionDenied):
        services.delete_customer(user, customer.pk, version=customer.version)
    assert Customer.objects.filter(pk=customer.pk).exists()


@pytest.mark.parametrize(
    "field,key",
    [
        ("snapshot", "customer_id"),
        ("details", "customer_id"),
        ("details", "quotation_customer_id"),
        ("inheritance_snapshot", "customer_id"),
        ("inheritance_snapshot", "snapshot"),
    ],
)
@pytest.mark.parametrize("as_string", [False, True])
@pytest.mark.parametrize("status", ["EDITING", "WITHDRAWN"])
def test_historical_application_reference_blocks_delete(actor, field, key, as_string, status):
    user, _ = actor
    customer = saved_customer_model(
        user,
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "历史引用",
        },
    )
    value = str(customer.pk) if as_string else customer.pk
    payload = {key: {"customer_id": value} if key == "snapshot" else value}
    application = ProjectInitiationRequest.objects.create(status=status, **{field: payload})
    with pytest.raises(HttpError) as error:
        services.delete_customer(user, customer.pk, version=customer.version)
    assert error.value.status_code == 409
    assert "不能删除" in str(error.value)
    assert Customer.objects.filter(pk=customer.pk).exists()
    assert ProjectInitiationRequest.objects.filter(pk=application.pk).exists()
    assert not BusinessOperation.objects.filter(action="customer.deleted").exists()


@pytest.mark.parametrize("kind", ["requirement", "project", "collection"])
def test_direct_references_block_delete(actor, kind):
    from modules.annotation.models import CollectionRecord

    user, _ = actor
    customer = saved_customer_model(
        user,
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "业务引用",
        },
    )
    if kind == "requirement":
        row = ProjectRequirement.objects.create(customer=customer, name="需求")
    elif kind == "project":
        row = Project.objects.create(customer=customer, project_code="P1", project_name="项目")
    else:
        row = CollectionRecord.objects.create(customer=customer, received_on="2026-10-20", amount=1)
    with pytest.raises(HttpError) as error:
        services.delete_customer(user, customer.pk, version=customer.version)
    assert error.value.status_code == 409
    assert type(row).objects.filter(pk=row.pk).exists()


def test_audit_failure_rolls_back_deletion(actor, monkeypatch):
    from modules.annotation.use_cases import catalog

    user, _ = actor
    customer = saved_customer_model(
        user,
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "事务回滚",
        },
    )

    def failed_audit(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(catalog, "record_business_operation", failed_audit)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        services.delete_customer(user, customer.pk, version=customer.version)
    assert Customer.objects.filter(pk=customer.pk).exists()


def test_unrelated_snapshot_does_not_block_delete(actor):
    user, _ = actor
    customer = saved_customer_model(
        user,
        {
            "customer_full_name": "合成客户有限公司",
            "taxpayer_id": "SYNTHETIC-TAX",
            "customer_name": "未使用客户",
        },
    )
    ProjectInitiationRequest.objects.create(snapshot={"customer_id": customer.pk + 1})
    assert services.delete_customer(user, customer.pk, version=customer.version)["deleted"] is True


@pytest.mark.parametrize("with_company", [False, True])
def test_contact_delete_message_identifies_contact_reference(actor, client, with_company):
    from modules.annotation.models import CustomerCompany, CustomerContact
    from modules.iam.models import FeishuIdentity

    user, _ = actor
    customer = Customer.objects.create(customer_code="CONTACT-DELETE", customer_name="联系人客户")
    company = (
        CustomerCompany.objects.create(
            customer=customer,
            company_code="CONTACT-CO",
            short_name="主体",
            full_name="测试主体",
            taxpayer_id="CONTACT-TAX",
        )
        if with_company
        else None
    )
    contact = CustomerContact.objects.create(customer=customer, company=company, name="保留联系人")
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()

    response = client.delete(
        f"/api/v1/annotation-projects/customers/{customer.pk}",
        {"version": customer.version},
        content_type="application/json",
    )

    assert response.status_code == 409
    assert "联系人" in response.json()["detail"]
    assert Customer.objects.filter(pk=customer.pk).exists()
    assert CustomerContact.objects.filter(pk=contact.pk).exists()
    assert not BusinessOperation.objects.filter(action="customer.deleted").exists()
