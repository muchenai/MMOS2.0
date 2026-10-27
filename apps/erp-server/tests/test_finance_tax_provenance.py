"""Unknown tax basis must not turn into a claimed historical fact."""

import pytest
from tests.test_customer_billing_and_confirmation import GROUP_URL, one_acceptance_project, post

from modules.annotation.models import SettlementInvoice

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def finance_settings(settings, tmp_path):
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("value", [True, False, None, "omitted"])
def test_new_invoice_tax_basis_requires_explicit_input(legacy, value):
    client, _, project, batch, _, _, _, body = one_acceptance_project()
    if legacy:
        type(project).objects.filter(pk=project.pk).update(flow_revision=6)
        url = "/api/v1/annotation-projects/settlement/invoices"
        body = {
            "project_id": project.pk,
            "invoice_no": "TAX-BASIS-LEGACY",
            "issued_on": "2026-10-20",
            "amount": "100.00",
            "invoice_file_id": body["invoice_file_id"],
            "idempotency_key": "tax-basis-legacy",
            "allocations": [{"batch_id": batch.pk, "amount": "100.00"}],
        }
    else:
        url = GROUP_URL
    if value != "omitted":
        body["is_tax_inclusive"] = value

    response = post(client, url, body)
    assert response.status_code == 200, response.content
    expected = None if value == "omitted" else value
    assert response.json()["is_tax_inclusive"] is expected
    invoice = SettlementInvoice.objects.get(pk=response.json()["id"])
    assert invoice.is_tax_inclusive is expected
    assert invoice.is_tax_inclusive_verified is (expected is not None)


def test_unverified_historical_value_is_hidden_without_changing_it():
    client, _, _, _, _, _, _, body = one_acceptance_project()
    body["is_tax_inclusive"] = True
    response = post(client, GROUP_URL, body)
    assert response.status_code == 200, response.content
    invoice_id = response.json()["id"]
    # Equivalent to an earlier record whose True was populated by migration 0084.
    SettlementInvoice.objects.filter(pk=invoice_id).update(is_tax_inclusive_verified=False)
    response = client.get("/api/v1/annotation-projects/settlement/invoices")
    assert response.status_code == 200, response.content
    row = next(item for item in response.json()["items"] if item["id"] == invoice_id)
    assert row["is_tax_inclusive"] is None
    assert SettlementInvoice.objects.get(pk=invoice_id).is_tax_inclusive is True
