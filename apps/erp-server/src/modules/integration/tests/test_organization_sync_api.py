import pytest

from modules.integration.models import OrganizationSyncBatch, OrganizationSyncConfig
from modules.organization.models import Organization

from .test_organization_import_api import _client


@pytest.mark.django_db
def test_cutover_and_push_api_requires_applied_import(settings):
    client = _client(settings, administrator=True)
    company = Organization.objects.create(
        organization_code="COMPANY", organization_name="总公司", organization_type="COMPANY"
    )
    batch = OrganizationSyncBatch.objects.create(
        app_id="org-api-app",
        tenant_key="org-api-tenant",
        direction="IMPORT",
        status="PREVIEWED",
        company_roots={"od-root": company.pk},
    )
    path = "/api/v1/integrations/feishu/organization"

    rejected = client.post(
        f"{path}/cutover",
        data={"import_batch_id": batch.pk},
        content_type="application/json",
    )
    assert rejected.status_code == 409
    assert not OrganizationSyncConfig.objects.exists()

    batch.status = "APPLIED"
    batch.save(update_fields=["status"])
    accepted = client.post(
        f"{path}/cutover",
        data={"import_batch_id": batch.pk},
        content_type="application/json",
    )
    assert accepted.status_code == 200, accepted.content
    assert OrganizationSyncConfig.objects.get().mode == "ERP"

    preview = client.post(f"{path}/push/preview")
    assert preview.status_code == 200, preview.content
    body = preview.json()
    assert body["counts"] == {"departments": 0, "people": 0}

    detail = client.get(f"{path}/batches/{body['batch_id']}")
    assert detail.status_code == 200
    assert detail.json()["items"] == []


@pytest.mark.django_db
def test_push_api_denies_user_without_organization_permission(settings):
    client = _client(settings, administrator=False)

    response = client.post("/api/v1/integrations/feishu/organization/push/preview")

    assert response.status_code == 403
    repush = client.post("/api/v1/integrations/feishu/organization/reconcile/1/repush/preview")
    assert repush.status_code == 403
