import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from ninja.errors import HttpError

from granular_helpers import create_ready_actor
from modules.annotation import services
from modules.annotation.models import Customer

pytestmark = pytest.mark.django_db


@pytest.fixture
def actor(settings):
    user, _ = create_ready_actor(settings)
    user.user_permissions.add(Permission.objects.get(codename="manage_customers"))
    return user


def company_payload(customer, **changes):
    return {
        "customer_id": customer.pk,
        "short_name": "公司简称",
        "full_name": "公司全称",
        "taxpayer_id": "  AbC001  ",
        **changes,
    }


def test_customer_requires_name_and_manual_prefix(actor):
    row = services.save_customer(actor, {"customer_name": "统一客户", "project_prefix": "MC"})
    assert row["customer_name"] == "统一客户"
    assert row["taxpayer_id"] == ""


def test_minimal_company_http_create_does_not_require_optional_field_edit_grants(settings, client):
    from granular_helpers import activate_granular_permissions, grant_operation
    from modules.iam.models import FeishuIdentity

    actor, person = create_ready_actor(settings)
    activate_granular_permissions()
    for code in ("annotation.create_customer", "iam.access_finance"):
        grant_operation(person, code)
    for field in ("customer_name", "customer_full_name", "taxpayer_id"):
        for action in ("view", "edit"):
            grant_operation(person, f"iam.fin_customer_{field}_{action}")
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    customer = Customer.objects.create(customer_code="MINIMAL", customer_name="最小权限客户")
    response = client.post(
        "/api/v1/annotation-projects/customer-companies",
        company_payload(customer),
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["invoice_project_name"] is None


def test_customer_delete_checks_current_version_and_replays_completed_delete(actor, client):
    from modules.iam.models import FeishuIdentity

    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    customer = Customer.objects.create(customer_code="DEL", customer_name="版本删除", version=2)
    url = f"/api/v1/annotation-projects/customers/{customer.pk}"
    response = client.delete(url, {"version": 1}, content_type="application/json")
    assert response.status_code == 409, response.content
    assert Customer.objects.filter(pk=customer.pk).exists()
    assert client.delete(url).status_code == 422
    for _ in range(2):
        response = client.delete(url, {"version": 2}, content_type="application/json")
        assert response.status_code == 200, response.content


def test_company_list_query_count_does_not_grow_per_company(actor):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.annotation.models import CustomerCompany

    customer = Customer.objects.create(customer_code="PAGE", customer_name="公司分页")
    for i in range(5):
        CustomerCompany.objects.create(
            customer=customer,
            company_code=f"PAGE-{i}",
            short_name=f"公司{i}",
            full_name=f"公司{i}全称",
            taxpayer_id=f"PAGE-TAX-{i}",
        )
    with CaptureQueriesContext(connection) as first:
        assert services.customer_companies(actor, customer_id=customer.pk)["count"] == 5
    for i in range(5, 10):
        CustomerCompany.objects.create(
            customer=customer,
            company_code=f"PAGE-{i}",
            short_name=f"公司{i}",
            full_name=f"公司{i}全称",
            taxpayer_id=f"PAGE-TAX-{i}",
        )
    with CaptureQueriesContext(connection) as second:
        assert services.customer_companies(actor, customer_id=customer.pk)["count"] == 10
    assert len(second) <= len(first) + 2


def test_customer_rejects_legacy_finance_maintenance(actor):
    with pytest.raises(HttpError, match="公司主体"):
        services.save_customer(actor, {"customer_name": "客户", "taxpayer_id": "ABC"})


def test_two_companies_share_customer_and_preserve_tax_text(actor):
    customer = Customer.objects.create(customer_code="TEST", customer_name="客户")
    first = services.save_customer_company(actor, company_payload(customer))
    second = services.save_customer_company(actor, company_payload(customer, taxpayer_id="DEF"))
    assert first["customer_id"] == second["customer_id"] == customer.pk
    assert first["company_id"] != second["company_id"]
    assert first["taxpayer_id"] == "  AbC001  "
    assert second["warnings"]


@pytest.mark.parametrize("duplicate_tax", ["abc001", "\tabc001\n", "\u00a0abc001\u00a0"])
def test_tax_unique_across_inactive_companies_and_at_database(actor, duplicate_tax):
    from modules.annotation.models import CustomerCompany

    customer = Customer.objects.create(customer_code="TEST", customer_name="客户")
    first = services.save_customer_company(actor, company_payload(customer))
    services.save_customer_company(
        actor, {"version": first["version"], "status": "INACTIVE"}, company_id=first["company_id"]
    )
    with pytest.raises(HttpError, match="纳税人"):
        services.save_customer_company(actor, company_payload(customer, taxpayer_id=duplicate_tax))
    with pytest.raises(IntegrityError), transaction.atomic():
        CustomerCompany.objects.create(
            company_code="DIRECT",
            customer=customer,
            short_name="另",
            full_name="另",
            taxpayer_id=duplicate_tax,
        )


def test_company_idempotency_versions_and_terminal_inactive(actor):
    customer = Customer.objects.create(customer_code="TEST", customer_name="客户")
    payload = company_payload(customer, idempotency_key="request-1")
    first = services.save_customer_company(actor, payload)
    repeated = services.save_customer_company(actor, payload)
    assert repeated["company_id"] == first["company_id"]
    changed = services.save_customer_company(
        actor, {"version": 1, "short_name": "新名"}, company_id=first["company_id"]
    )
    with pytest.raises(HttpError, match="更新"):
        services.save_customer_company(
            actor, {"version": 1, "short_name": "新名"}, company_id=first["company_id"]
        )
    disabled = services.save_customer_company(
        actor, {"version": changed["version"], "status": "INACTIVE"}, company_id=first["company_id"]
    )
    with pytest.raises(HttpError, match="停用"):
        services.save_customer_company(
            actor,
            {"version": disabled["version"], "status": "ACTIVE"},
            company_id=first["company_id"],
        )


def test_basic_options_hide_finance_and_parent_delete_protected(actor):
    customer = Customer.objects.create(customer_code="TEST", customer_name="客户")
    first = services.save_customer_company(actor, company_payload(customer))
    options = services.customer_company_options(actor, customer_id=customer.pk)
    assert options["items"][0]["company_id"] == first["company_id"]
    assert set(options["items"][0]) == {
        "company_id",
        "company_code",
        "customer_id",
        "customer_code",
        "customer_name",
        "short_name",
        "full_name",
        "status",
    }
    with pytest.raises(HttpError):
        services.delete_customer(actor, customer.pk, version=customer.version)


def test_deleted_company_code_never_reused(actor):
    customer = Customer.objects.create(customer_code="TEST", customer_name="客户")
    first = services.save_customer_company(actor, company_payload(customer))
    services.delete_customer_company(actor, first["company_id"], {"version": first["version"]})
    second = services.save_customer_company(actor, company_payload(customer))
    assert first["company_code"] != second["company_code"]


@pytest.mark.parametrize("field", ["snapshot", "inheritance_snapshot", "details"])
@pytest.mark.parametrize("string_id", [False, True])
def test_application_current_and_frozen_references_block_delete_and_reparent(
    actor, field, string_id
):
    from modules.annotation.models import ProjectInitiationRequest

    customer = Customer.objects.create(customer_code="A", customer_name="客户甲")
    target = Customer.objects.create(customer_code="B", customer_name="客户乙")
    first = services.save_customer_company(actor, company_payload(customer))
    identity = str(first["company_id"]) if string_id else first["company_id"]
    ProjectInitiationRequest.objects.create(
        **{field: {"company_snapshot": {"company_id": identity}}}
    )
    with pytest.raises(HttpError, match="引用"):
        services.delete_customer_company(actor, first["company_id"], {"version": 1})
    with pytest.raises(HttpError, match="引用"):
        services.save_customer_company(
            actor, {"version": 1, "customer_id": target.pk}, company_id=first["company_id"]
        )


def test_customer_status_is_historical_and_cannot_be_disabled(actor):
    customer = services.save_customer(actor, {"customer_name": "客户", "project_prefix": "MC"})
    with pytest.raises(HttpError, match="公司主体"):
        services.save_customer(
            actor, {"version": 1, "status": "INACTIVE"}, customer_id=customer["customer_id"]
        )


def test_company_helper_allows_inactive_and_rejects_foreign_customer(actor):
    customer = Customer.objects.create(customer_code="A", customer_name="甲")
    other = Customer.objects.create(customer_code="B", customer_name="乙")
    company = services.save_customer_company(actor, company_payload(customer))
    services.save_customer_company(
        actor, {"version": 1, "status": "INACTIVE"}, company_id=company["company_id"]
    )
    assert services.company_for_customer(customer.pk, company["company_id"]).status == "INACTIVE"
    with pytest.raises(HttpError, match="一致"):
        services.company_for_customer(other.pk, company["company_id"])


def test_company_api_roundtrip_and_strict_payloads(actor, client):
    from modules.iam.models import FeishuIdentity

    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    customer = client.post(
        "/api/v1/annotation-projects/customers",
        {"customer_name": "客户", "project_prefix": "MC"},
        content_type="application/json",
    )
    assert customer.status_code == 200, customer.content
    base = "/api/v1/annotation-projects/customer-companies"
    payload = {
        "customer_id": customer.json()["customer_id"],
        "short_name": "简称",
        "full_name": "全称",
        "taxpayer_id": "  aBc  ",
    }
    response = client.post(base, payload, content_type="application/json")
    assert response.status_code == 200, response.content
    company = response.json()
    assert company["taxpayer_id"] == "  aBc  "
    assert (
        client.get(base + f"/{company['company_id']}").json()["company_id"] == company["company_id"]
    )
    assert (
        client.patch(
            base + f"/{company['company_id']}",
            {"version": 1, "full_name": "新全称"},
            content_type="application/json",
        ).status_code
        == 200
    )
    assert (
        client.post(
            base, payload | {"company_code": "forged"}, content_type="application/json"
        ).status_code
        == 422
    )


def test_company_field_permissions_and_search_do_not_leak(settings):
    from granular_helpers import activate_granular_permissions, grant_operation
    from modules.iam.finance_field_catalog import FINANCE_FIELDS

    actor, person = create_ready_actor(settings)
    activate_granular_permissions()
    for operation in ("view_customers", "edit_customer", "create_customer"):
        grant_operation(person, "annotation." + operation)
    grant_operation(person, "iam.access_finance")
    for field in FINANCE_FIELDS["customer"].values():
        for action in field.actions:
            grant_operation(person, field.code(action))
    customer = Customer.objects.create(customer_code="A", customer_name="客户")
    company = services.save_customer_company(actor, company_payload(customer))
    grant_operation(person, "iam.fin_customer_taxpayer_id_view", effect="deny")
    grant_operation(person, "iam.fin_customer_taxpayer_id_mask", effect="deny")
    result = services.customer_company_detail(actor, company["company_id"])
    assert result["taxpayer_id"] is None
    assert result["field_access"]["taxpayer_id"]["read"] == "hidden"
    assert services.customer_companies(actor, search="AbC001")["count"] == 0
    with pytest.raises(PermissionDenied):
        services.save_customer_company(
            actor, {"version": 1, "taxpayer_id": "CHANGED"}, company_id=company["company_id"]
        )


def test_company_options_require_authorized_existing_context(settings):
    from django.core.exceptions import PermissionDenied

    actor, _ = create_ready_actor(settings)
    customer = Customer.objects.create(customer_code="A", customer_name="客户")
    with pytest.raises(PermissionDenied):
        services.customer_company_options(actor, customer_id=customer.pk)


def test_preexisting_company_code_is_reserved_after_delete(actor):
    from modules.annotation.models import CustomerCompany

    customer = Customer.objects.create(customer_code="A", customer_name="客户")
    old = CustomerCompany.objects.create(
        company_code="ZT000001",
        customer=customer,
        short_name="旧简称",
        full_name="旧全称",
        taxpayer_id="OLD",
    )
    services.delete_customer_company(actor, old.pk, {"version": 1})
    new = services.save_customer_company(actor, company_payload(customer))
    assert new["company_code"] != "ZT000001"


def test_company_reparent_without_references_changes_membership_atomically(actor):
    customer = Customer.objects.create(customer_code="A", customer_name="甲")
    target = Customer.objects.create(customer_code="B", customer_name="乙")
    company = services.save_customer_company(actor, company_payload(customer))
    changed = services.save_customer_company(
        actor, {"version": 1, "customer_id": target.pk}, company_id=company["company_id"]
    )
    assert changed["customer_id"] == target.pk
    assert changed["customer_name"] == "乙"
    assert changed["company_code"] == company["company_code"]
    assert services.customer_company_options(actor, customer_id=customer.pk)["count"] == 0


def test_company_basic_selector_is_scoped_to_existing_visible_projects(settings):
    from granular_helpers import activate_granular_permissions, grant_operation
    from modules.annotation.models import CustomerCompany, Project, ProjectRequirement

    actor, person = create_ready_actor(settings)
    activate_granular_permissions()
    grant_operation(person, "annotation.view_project", "self")
    own = Customer.objects.create(customer_code="A", customer_name="本人客户")
    other = Customer.objects.create(customer_code="B", customer_name="其他客户")
    Project.objects.create(
        project_code="P",
        project_name="本人项目",
        customer=own,
        pm=person,
        requirement=ProjectRequirement.objects.create(name="需求", customer=own),
        is_legacy=False,
    )
    CustomerCompany.objects.create(
        company_code="C", customer=own, short_name="公司", full_name="全称", taxpayer_id="SECRET"
    )
    assert services.customer_company_options(actor, customer_id=own.pk)["count"] == 1
    with pytest.raises(PermissionDenied):
        services.customer_company_options(actor, customer_id=other.pk)


def test_company_correction_selector_uses_dedicated_permission_without_project_read(settings):
    from granular_helpers import activate_granular_permissions, grant_operation
    from modules.annotation.models import CustomerCompany, Project, ProjectRequirement

    actor, person = create_ready_actor(settings)
    activate_granular_permissions()
    customer = Customer.objects.create(customer_code="A", customer_name="客户")
    project = Project.objects.create(
        project_code="P",
        project_name="项目",
        customer=customer,
        pm=person,
        requirement=ProjectRequirement.objects.create(name="需求", customer=customer),
        is_legacy=False,
    )
    CustomerCompany.objects.create(
        company_code="C",
        customer=customer,
        short_name="公司",
        full_name="全称",
        taxpayer_id="SECRET",
    )
    with pytest.raises(PermissionDenied):
        services.customer_company_options(actor, customer_id=customer.pk, project_id=project.pk)
    grant_operation(person, "annotation.change_project_company")
    options = services.customer_company_options(
        actor, customer_id=customer.pk, project_id=project.pk
    )
    assert options["count"] == 1
    assert "taxpayer_id" not in options["items"][0]


def test_company_options_recheck_actual_actor_status(actor):
    customer = Customer.objects.create(customer_code="A", customer_name="客户")
    type(actor).objects.filter(pk=actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        services.customer_company_options(actor, customer_id=customer.pk)


def test_company_create_only_retry_returns_original_receipt(settings):
    from granular_helpers import activate_granular_permissions, grant_operation
    from modules.annotation.models import CustomerCompany
    from modules.iam.finance_field_catalog import FINANCE_FIELDS

    actor, person = create_ready_actor(settings)
    activate_granular_permissions()
    grant_operation(person, "annotation.create_customer")
    grant_operation(person, "iam.access_finance")
    for field in FINANCE_FIELDS["customer"].values():
        for action in field.actions:
            grant_operation(person, field.code(action))
    customer = Customer.objects.create(customer_code="A", customer_name="客户")
    payload = company_payload(customer, idempotency_key="receipt")
    company = services.save_customer_company(actor, payload)
    CustomerCompany.objects.filter(pk=company["company_id"]).update(
        taxpayer_id="LATER-EDIT", version=2
    )
    replayed = services.save_customer_company(actor, payload)
    assert replayed["taxpayer_id"] == "  AbC001  "
    assert replayed["version"] == 1


def test_company_rejects_invalid_taxpayer_id_and_payment_terms_above_3650(actor):
    customer = Customer.objects.create(customer_code="VAL", customer_name="校验客户")
    with pytest.raises(HttpError) as tax_exc:
        services.save_customer_company(
            actor, company_payload(customer, taxpayer_id="INVALID-TAX!@#中文")
        )
    assert tax_exc.value.status_code == 422
    with pytest.raises(HttpError) as terms_exc:
        services.save_customer_company(
            actor, company_payload(customer, taxpayer_id="US-91-1234567", payment_terms_days=3651)
        )
    assert terms_exc.value.status_code == 422
    saved = services.save_customer_company(
        actor, company_payload(customer, taxpayer_id="US-91-1234567", payment_terms_days=3650)
    )
    assert saved["taxpayer_id"] == "US-91-1234567"
    assert saved["payment_terms_days"] == 3650
    with pytest.raises(HttpError) as update_tax_exc:
        services.save_customer_company(
            actor,
            {"version": saved["version"], "taxpayer_id": "BAD 中文"},
            company_id=saved["company_id"],
        )
    assert update_tax_exc.value.status_code == 422
