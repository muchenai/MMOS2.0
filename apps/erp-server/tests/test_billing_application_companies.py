"""Company subject boundaries at the PMO instruction and invoice cutover."""

import pytest
from tests.billing_application_helpers import INVOICE_URL
from tests.test_acceptance_v2 import post
from tests.test_billing_application_invoices import billing_scenario as billing_scenario
from tests.test_rev7_group_invoices import configure as configure

pytestmark = pytest.mark.django_db


def test_unresolved_historical_group_is_reported_without_inventing_company(monkeypatch):
    from tests.test_rev7_group_invoices import approved_group

    from modules.annotation.models import AcceptanceApprovalGroup, BillingApplication
    from modules.annotation.services import reconcile_billing_applications

    create = AcceptanceApprovalGroup.objects.create

    def historical_group(**values):
        return create(**(values | {"company": None, "company_snapshot": {}}))

    monkeypatch.setattr(AcceptanceApprovalGroup.objects, "create", historical_group)
    _, _, _, _, group, _, _ = approved_group()
    original_members = list(group.members.order_by("pk").values_list("batch_id", "snapshot"))
    report = reconcile_billing_applications(None)
    item = next(item for item in report["groups"] if item["legacy_group_id"] == group.pk)
    assert item["disposition"] == "REVIEW_REQUIRED"
    assert not BillingApplication.objects.exists()
    group.refresh_from_db()
    assert group.company_id is None and group.company_snapshot == {}
    assert (
        list(group.members.order_by("pk").values_list("batch_id", "snapshot")) == original_members
    )


def test_invoice_uses_frozen_company_tax_not_legacy_customer_fields(billing_scenario):
    from modules.annotation.models import (
        BillingApplication,
        Customer,
        CustomerCompany,
        SettlementInvoice,
    )

    _, finance, application, payload = billing_scenario
    app = BillingApplication.objects.get(pk=application["id"])
    company = CustomerCompany.objects.get(pk=app.company_id)
    original_tax = company.taxpayer_id
    Customer.objects.filter(pk=app.customer_id).update(
        customer_full_name="Wrong legacy buyer", taxpayer_id="WRONG-LEGACY-TAX", status="INACTIVE"
    )
    response = post(finance, INVOICE_URL, payload)
    assert response.status_code == 200, response.content
    invoice = SettlementInvoice.objects.get(pk=response.json()["id"])
    assert invoice.company_id == company.pk
    assert invoice.company_snapshot["taxpayer_id"] == original_tax
    assert set(invoice.allocations.values_list("taxpayer_id", flat=True)) == {original_tax}
    frozen_invoice = invoice.company_snapshot.copy()
    frozen_members = list(app.members.order_by("pk").values_list("snapshot", flat=True))
    CustomerCompany.objects.filter(pk=company.pk).update(taxpayer_id="LATER-COMPANY-TAX")
    invoice.refresh_from_db()
    assert invoice.company_snapshot == frozen_invoice
    assert list(app.members.order_by("pk").values_list("snapshot", flat=True)) == frozen_members


def test_disabled_company_blocks_submitted_application_invoice(billing_scenario):
    from modules.annotation.models import BillingApplication, CustomerCompany, SettlementInvoice

    _, finance, application, payload = billing_scenario
    app = BillingApplication.objects.get(pk=application["id"])
    CustomerCompany.objects.filter(pk=app.company_id).update(status="INACTIVE")
    response = post(finance, INVOICE_URL, payload)
    assert response.status_code == 409, response.content
    assert "主体" in response.json()["detail"]
    assert not SettlementInvoice.objects.exists()
    app.refresh_from_db()
    assert app.status == "SUBMITTED"


@pytest.mark.parametrize("billing_scenario", ["zero"], indirect=True)
@pytest.mark.parametrize(
    "source", ["settlementinvoice", "billingapplication", "billingapplicationmember"]
)
def test_company_preflight_requires_all_application_projects_including_zero_member(
    billing_scenario, settings, source
):
    from django.core.exceptions import PermissionDenied
    from tests.granular_helpers import grant_operation
    from tests.granular_settlement_helpers import create_settlement_context

    from modules.annotation import services
    from modules.annotation.models import BillingApplication, Project
    from modules.iam.models import PermissionScope

    _, finance, application, payload = billing_scenario
    response = post(finance, INVOICE_URL, payload)
    assert response.status_code == 200, response.content
    app = BillingApplication.objects.get(pk=application["id"])
    visible_member = app.members.filter(target_amount__gt=0).first()
    ctx = create_settlement_context(settings, suffix="company-preflight-" + source)
    PermissionScope.objects.filter(person=ctx.person, permission__codename="view_project").delete()
    grant_operation(ctx.person, "annotation.view_project", "self")
    grant_operation(ctx.person, "annotation.reconcile_customer_companies", "all")
    Project.objects.filter(
        pk__in=app.members.filter(target_amount__gt=0).values("batch__project_id")
    ).update(pm=ctx.person)
    source_id = {
        "settlementinvoice": response.json()["id"],
        "billingapplication": app.pk,
        "billingapplicationmember": visible_member.pk,
    }[source]
    with pytest.raises(PermissionDenied):
        services.customer_company_preflight(ctx.actor, sources=[{"model": source, "id": source_id}])
    grant_operation(ctx.person, "annotation.view_project", "all")
    report = services.customer_company_preflight(
        ctx.actor, sources=[{"model": source, "id": source_id}]
    )
    assert report["items"][0]["id"] == source_id
