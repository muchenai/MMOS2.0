import pytest
from django.test import Client

from modules.iam.models import FeishuIdentity
from modules.iam.services import provision_access
from modules.integration.feishu.organization_client import DirectorySnapshot
from modules.organization.models import Organization


def _client(settings, *, administrator):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "org-api-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["org-api-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    employee_no = "ADMIN" if administrator else "OUTSIDER"
    grant = provision_access(
        tenant_key="org-api-tenant",
        employee_no=employee_no,
        display_name=employee_no,
        administrator=administrator,
    )
    identity = FeishuIdentity.objects.create(
        user=grant.user,
        app_id="org-api-app",
        tenant_key="org-api-tenant",
        open_id=f"open-{employee_no}",
        employee_no=employee_no,
    )
    client = Client()
    client.force_login(grant.user)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = grant.user.auth_version
    session.save()
    return client


@pytest.mark.django_db
def test_import_api_previews_and_executes_a_versioned_snapshot(settings, monkeypatch):
    company = Organization.objects.create(
        organization_code="COMPANY", organization_name="总公司", organization_type="COMPANY"
    )
    snapshot = DirectorySnapshot(
        departments=(
            {
                "open_department_id": "od-1",
                "department_id": "D1",
                "parent_department_id": "0",
                "name": "人事处",
            },
        ),
        job_titles=(),
        users=(),
        scope={"department_ids": ["D1"], "user_ids": []},
        snapshot_hash="a" * 64,
    )
    monkeypatch.setattr(
        "modules.integration.use_cases.organization_import.FeishuOrganizationClient.fetch_snapshot",
        lambda self: snapshot,
    )
    client = _client(settings, administrator=True)

    preview = client.post(
        "/api/v1/integrations/feishu/organization/import/preview",
        data={"company_roots": {"od-1": company.pk}},
        content_type="application/json",
    )
    assert preview.status_code == 200, preview.content
    body = preview.json()
    assert body["counts"]["departments_new"] == 1

    applied = client.post(
        "/api/v1/integrations/feishu/organization/import/execute",
        data={"batch_id": body["batch_id"], "version": body["version"]},
        content_type="application/json",
    )
    assert applied.status_code == 200, applied.content
    assert Organization.objects.filter(organization_name="人事处").exists()


@pytest.mark.django_db
def test_import_api_denies_user_without_organization_permission(settings):
    client = _client(settings, administrator=False)

    response = client.post(
        "/api/v1/integrations/feishu/organization/import/preview",
        data={"company_roots": {"od-1": 1}},
        content_type="application/json",
    )

    assert response.status_code == 403
