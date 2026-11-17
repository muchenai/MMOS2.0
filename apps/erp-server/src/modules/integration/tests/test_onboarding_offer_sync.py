import json

import httpx
import pytest

from modules.hr import services as hr_services
from modules.hr.models import OnboardingMaterialOfferSource
from modules.iam.models import LoginGrant
from modules.integration.feishu.onboarding_offer_client import OfferSourceError
from modules.integration.use_cases.onboarding_offer_sync import sync_onboarding_offer_sources


@pytest.mark.django_db
def test_sync_verified_feishu_source_only_applies_a_complete_snapshot(settings, django_user_model):
    settings.FEISHU_HR_APP_ID = "synthetic-hr"
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["verified-tenant"]
    settings.FEISHU_ONBOARDING_OFFER_SOURCE = {
        "tenant_key": "verified-tenant",
        "base_id": "base",
        "table_id": "table",
        "view_id": "view",
        "recruitment_number_field_id": "field-number",
        "issuer_employee_no_field_id": "field-issuer",
    }
    settings.ONBOARDING_MATERIALS_ENABLED = True
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = False
    issuer = django_user_model.objects.create_superuser(username="verified-offer-issuer")
    LoginGrant.objects.create(user=issuer, tenant_key="verified-tenant", employee_no="0007")
    rows = [
        {"record_id": "rec-proof", "fields": {"Number": "0042", "Issuer": "0007"}},
        {"record_id": "rec-unknown", "fields": {"Number": "0043", "Issuer": "0008"}},
    ]
    fail_read = False
    tenant = "verified-tenant"

    def read(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            assert json.loads(request.content)["app_id"] == "synthetic-hr"
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic-token"})
        if request.url.path.endswith("/tenant/query"):
            data = {"tenant": {"tenant_key": tenant}}
        elif request.url.path.endswith("/fields"):
            data = {
                "items": [
                    {"field_id": "field-number", "field_name": "Number", "type": 1},
                    {"field_id": "field-issuer", "field_name": "Issuer", "type": 1},
                ],
                "has_more": False,
            }
        else:
            assert request.url.path.endswith("/records/search")
            assert json.loads(request.content) == {
                "view_id": "view",
                "field_names": ["Number", "Issuer"],
            }
            if fail_read:
                return httpx.Response(503)
            data = {"items": rows, "has_more": False}
        return httpx.Response(200, json={"code": 0, "data": data})

    transport = httpx.MockTransport(read)
    assert sync_onboarding_offer_sources(check_only=True, transport=transport) == {
        "state": "validated",
        "records": 2,
        "needs_review": 1,
    }
    assert not OnboardingMaterialOfferSource.objects.exists()
    assert sync_onboarding_offer_sources(transport=transport) == {
        "state": "completed",
        "synced": 1,
        "needs_review": 1,
        "deactivated": 0,
    }
    source = OnboardingMaterialOfferSource.objects.get()
    assert source.issuer == issuer
    assert source.recruitment_number == "0042"
    assert source.source_key.endswith(":rec-proof")
    link = hr_services.issue_offer_material_link(issuer, source.pk)["path"].split("#")[1]

    fail_read = True
    with pytest.raises(OfferSourceError, match="offer_source_unavailable"):
        sync_onboarding_offer_sources(transport=transport)
    assert hr_services.exchange_material_link(link)
    fail_read = False
    tenant = "other-tenant"
    with pytest.raises(OfferSourceError, match="offer_tenant_invalid"):
        sync_onboarding_offer_sources(transport=transport)
    assert hr_services.exchange_material_link(link)
    tenant = "verified-tenant"

    rows.clear()
    assert sync_onboarding_offer_sources(transport=transport)["deactivated"] == 1
    source.refresh_from_db()
    assert not source.is_active
    assert hr_services.exchange_material_link(link) is None
