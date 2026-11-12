"""Finance owns the invoice subject independently of immutable PMO composition."""

import pytest
from tests.billing_application_helpers import INVOICE_URL
from tests.test_acceptance_v2 import BASE, action, post, setup_v2
from tests.test_billing_application_invoices import billing_scenario as billing_scenario
from tests.test_billing_applications import accepted_pair, application_payload

from modules.annotation.models import AcceptanceBatch, BillingApplication, CustomerCompany, Project

pytestmark = pytest.mark.django_db
APPS = "/api/v1/annotation-projects/billing-applications"
FINANCE = "/api/v1/annotation-projects/finance/billing-applications"


@pytest.fixture(autouse=True)
def configure(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def test_acceptance_create_submit_review_without_project_company():
    pmo, pm, project, _, payload = setup_v2()
    Project.objects.filter(pk=project.pk).update(company=None)
    created = post(pm, BASE, {**payload, "idempotency_key": "no-company"})
    assert created.status_code == 200, created.content
    submitted = action(pm, created.json(), "submit")
    assert submitted.status_code == 200, submitted.content
    reviewed = action(pmo, submitted.json(), "review", approve=True)
    assert reviewed.status_code == 200, reviewed.content
    batch = AcceptanceBatch.objects.get(pk=reviewed.json()["acceptance_id"])
    assert batch.company_id is None
    assert batch.billing_request.customer_id == project.customer_id


def test_pmo_combines_missing_and_different_company_for_same_customer():
    pmo, _, project, other, rows = accepted_pair()
    second = CustomerCompany.objects.create(
        customer_id=project.customer_id,
        short_name="第二主体",
        full_name="第二主体有限公司",
        taxpayer_id="SECOND-TAX",
        company_code="SECOND",
    )
    Project.objects.filter(pk=project.pk).update(company=None)
    Project.objects.filter(pk=other.pk).update(company=second)
    AcceptanceBatch.objects.filter(pk=rows[0]["acceptance_id"]).update(
        company=None, company_snapshot={}
    )
    candidates = pmo.get(APPS + "/candidates").json()
    assert candidates["count"] == 2
    created = post(pmo, APPS, application_payload(rows))
    assert created.status_code == 200, created.content
    assert created.json()["company_id"] is None
    assert created.json()["company_confirmed_at"] is None


def test_finance_confirmation_is_explicit_versioned_and_preserves_members():
    pmo, _, project, _, rows = accepted_pair()
    app = post(pmo, APPS, application_payload(rows)).json()
    detail = pmo.get(f"{FINANCE}/{app['id']}").json()
    assert detail["can_create_invoice"] is False
    assert detail["can_confirm_company"] is True
    before = list(
        BillingApplication.objects.get(pk=app["id"]).members.values_list("snapshot", flat=True)
    )
    payload = {
        "company_id": project.company_id,
        "version": app["version"],
        "idempotency_key": "confirm",
    }
    response = post(pmo, f"{FINANCE}/{app['id']}/confirm-company", payload)
    assert response.status_code == 200, response.content
    result = response.json()
    assert result["version"] == app["version"] + 1
    assert result["company_confirmed_at"]
    assert result["company_confirmed_by_id"] == int(pmo.session["_auth_user_id"])
    assert result["can_create_invoice"] is True
    assert (
        post(pmo, f"{FINANCE}/{app['id']}/confirm-company", payload).json()["version"]
        == result["version"]
    )
    assert (
        post(
            pmo, f"{FINANCE}/{app['id']}/confirm-company", {**payload, "idempotency_key": "stale"}
        ).status_code
        == 409
    )
    assert (
        list(
            BillingApplication.objects.get(pk=app["id"]).members.values_list("snapshot", flat=True)
        )
        == before
    )
    options = pmo.get(f"{FINANCE}/{app['id']}/companies")
    assert options.status_code == 200, options.content
    assert {item["company_id"] for item in options.json()["items"]} == {project.company_id}


@pytest.mark.parametrize("historical", [False, True])
def test_invoice_requires_explicit_confirmation_even_with_old_company_reference(
    billing_scenario, historical
):
    _, finance, app, payload = billing_scenario
    changes = {"company_confirmed_at": None, "company_confirmed_by": None}
    if not historical:
        changes.update(company=None, company_snapshot={})
    BillingApplication.objects.filter(pk=app["id"]).update(**changes)
    response = post(finance, INVOICE_URL, payload)
    assert response.status_code == 409, response.content
    assert not BillingApplication.objects.get(pk=app["id"]).invoices.exists()


def test_changed_finance_company_drives_invoice_and_terms_without_upstream_rewrite(
    billing_scenario,
):
    from datetime import date

    from modules.annotation.models import SettlementInvoice, SettlementReceivable

    _, finance, app, payload = billing_scenario
    application = BillingApplication.objects.get(pk=app["id"])
    before = list(application.members.values_list("snapshot", flat=True))
    upstream = list(
        application.members.values_list("batch__company_id", "billing_request__company_id")
    )
    company = CustomerCompany.objects.create(
        customer_id=application.customer_id,
        company_code="FINANCE-SECOND",
        short_name="财务二",
        full_name="财务第二公司",
        taxpayer_id="FINANCE-TAX",
        payment_terms_days=0,
        invoice_project_name="咨询",
        tax_classification_code="TAX-CODE",
    )
    confirmation = {
        "company_id": company.pk,
        "version": app["version"],
        "idempotency_key": "change-company",
    }
    changed = post(finance, f"{FINANCE}/{app['id']}/confirm-company", confirmation)
    assert changed.status_code == 200, changed.content
    assert changed.json()["customer_full_name"] == "财务第二公司"
    assert changed.json()["taxpayer_id"] == "FINANCE-TAX"
    CustomerCompany.objects.filter(pk=company.pk).update(
        full_name="后来名称", taxpayer_id="LATER", payment_terms_days=45
    )
    response = post(finance, INVOICE_URL, {**payload, "version": changed.json()["version"]})
    assert response.status_code == 200, response.content
    invoice = SettlementInvoice.objects.get(pk=response.json()["id"])
    assert invoice.company_id == company.pk
    assert invoice.company_snapshot["full_name"] == "财务第二公司"
    assert set(invoice.allocations.values_list("taxpayer_id", flat=True)) == {"FINANCE-TAX"}
    assert set(invoice.allocations.values_list("invoice_project_name", flat=True)) == {"咨询"}
    assert set(SettlementReceivable.objects.values_list("due_date", flat=True)) == {
        date(2026, 10, 20)
    }
    assert list(application.members.values_list("snapshot", flat=True)) == before
    assert (
        list(application.members.values_list("batch__company_id", "billing_request__company_id"))
        == upstream
    )
    assert (
        post(
            finance,
            f"{FINANCE}/{app['id']}/confirm-company",
            {
                **confirmation,
                "version": changed.json()["version"] + 1,
                "idempotency_key": "after-invoice",
            },
        ).status_code
        == 409
    )
    invoice.refresh_from_db()
    assert invoice.company_snapshot["taxpayer_id"] == "FINANCE-TAX"


@pytest.mark.parametrize("fault", ["customer", "inactive", "name"])
def test_confirmation_rejects_invalid_company_without_changing_application(billing_scenario, fault):
    from modules.annotation.models import Customer

    _, finance, app, _ = billing_scenario
    application = BillingApplication.objects.get(pk=app["id"])
    customer_id = application.customer_id
    if fault == "customer":
        customer_id = Customer.objects.create(customer_code="OUTSIDE", customer_name="其他客户").pk
    company = CustomerCompany.objects.create(
        customer_id=customer_id,
        company_code="INVALID",
        short_name="公司",
        full_name="" if fault == "name" else "公司全称",
        taxpayer_id="INVALID-TAX",
        status="INACTIVE" if fault == "inactive" else "ACTIVE",
    )
    before = application.company_snapshot.copy()
    response = post(
        finance,
        f"{FINANCE}/{app['id']}/confirm-company",
        {
            "company_id": company.pk,
            "version": app["version"],
            "idempotency_key": "invalid-company",
        },
    )
    assert response.status_code in {409, 422}, response.content
    application.refresh_from_db()
    assert application.version == app["version"]
    assert application.company_snapshot == before


def test_invoice_rejects_incomplete_confirmed_snapshot(billing_scenario):
    _, finance, app, payload = billing_scenario
    application = BillingApplication.objects.get(pk=app["id"])
    BillingApplication.objects.filter(pk=application.pk).update(
        company_snapshot={**application.company_snapshot, "taxpayer_id": ""}
    )
    response = post(finance, INVOICE_URL, payload)
    assert response.status_code == 409, response.content
    assert not application.invoices.exists()


def test_zero_application_completes_without_any_company():
    from tests.test_acceptance_groups import ready_group

    pmo, _, project, other, first, second, _ = ready_group(amount="0.00", second_amount="0.00")
    Project.objects.filter(pk__in=[project.pk, other.pk]).update(company=None)
    AcceptanceBatch.objects.filter(pk__in=[first["acceptance_id"], second["acceptance_id"]]).update(
        company=None, company_snapshot={}
    )
    rows = []
    for row in (first, second):
        reviewed = action(pmo, row, "review", approve=True)
        assert reviewed.status_code == 200, reviewed.content
        rows.append(reviewed.json())
    response = post(pmo, APPS, application_payload(rows))
    assert response.status_code == 200, response.content
    app = response.json()
    detail = pmo.get(f"{FINANCE}/{app['id']}").json()
    assert detail["can_complete_zero"] is True
    assert detail["can_confirm_company"] is False
    completed = post(
        pmo,
        f"{FINANCE}/{app['id']}/complete-zero",
        {
            "version": app["version"],
            "idempotency_key": "zero",
            "reason": "无需开票",
        },
    )
    assert completed.status_code == 200, completed.content
    assert completed.json()["status"] == "COMPLETED_ZERO"


def test_company_sync_preserves_confirmed_invoice_payment_terms(billing_scenario):
    from django.contrib.auth import get_user_model

    from modules.annotation import services
    from modules.annotation.models import (
        CompanyFinanceSync,
        SettlementInvoice,
        SettlementReceivable,
    )
    from modules.annotation.use_cases.company_finance_sync import process_company_finance_sync

    pmo, finance, app, payload = billing_scenario
    response = post(finance, INVOICE_URL, payload)
    assert response.status_code == 200, response.content
    invoice = SettlementInvoice.objects.get(pk=response.json()["id"])
    before = list(SettlementReceivable.objects.order_by("pk").values_list("due_date", flat=True))
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    company = invoice.company
    services.save_customer_company(
        actor,
        {
            "version": company.version,
            "payment_terms_days": 90,
        },
        company_id=company.pk,
    )
    jobs = list(CompanyFinanceSync.objects.filter(company=company, target_type="RECEIVABLE"))
    assert jobs
    for job in jobs:
        assert process_company_finance_sync(job.pk)
    assert (
        list(SettlementReceivable.objects.order_by("pk").values_list("due_date", flat=True))
        == before
    )


def test_legacy_candidate_validation_batches_events_before_pagination():
    from datetime import date

    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.annotation.models import AcceptanceEvent

    pmo, _, project, row, _ = setup_v2()
    batch = AcceptanceBatch.objects.get(pk=row["acceptance_id"])

    def legacy(sequence):
        source = AcceptanceBatch.objects.create(
            project=project,
            recorded_by=batch.recorded_by,
            sequence=sequence,
            title="历史",
            delivery_scope="交付",
            amount="1.00",
            status="ACCEPTED",
            workflow_version=1,
            confirmed_on=date(2026, 10, 20),
            evidence_url="https://example.com/confirmation",
        )
        AcceptanceEvent.objects.create(
            batch=source,
            recorded_by=batch.recorded_by,
            action="CONFIRM",
            after={
                "status": "ACCEPTED",
                "confirmed_on": "2026-10-20",
                "evidence_url": "https://example.com/confirmation",
                "amount": "1.00",
            },
        )

    legacy(2)
    with CaptureQueriesContext(connection) as small:
        response = pmo.get(APPS + "/candidates", {"limit": 1})
    assert response.status_code == 200, response.content
    for sequence in range(3, 23):
        legacy(sequence)
    with CaptureQueriesContext(connection) as large:
        response = pmo.get(APPS + "/candidates", {"limit": 1})
    assert response.status_code == 200, response.content
    assert response.json()["count"] == 21
    assert len(large) <= len(small) + 2
