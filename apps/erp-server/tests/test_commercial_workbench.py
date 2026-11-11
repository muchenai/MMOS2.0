import pytest
from tests.test_acceptance_v2 import BASE, action, setup_v2

from modules.hr.models import Person

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def configured_identity(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def test_acceptance_summary_precedes_status_and_pagination():
    _, pm, project, draft, _ = setup_v2()
    action(pm, draft, "submit")
    result = pm.get(BASE, {"project_id": project.pk, "status": "DRAFT", "limit": 1})
    assert result.status_code == 200
    assert result.json()["count"] == 0
    assert result.json()["summary"]["SUBMITTED"] == 1
    assert result.json()["summary"]["ALL"] == 1
    assert pm.get(BASE, {"stage": "REVIEW"}).json()["count"] == 1
    assert pm.get(BASE, {"stage": "CHANGES"}).json()["count"] == 0
    project.pm = Person.objects.create(employee_no="OTHER-PM", name="其他PM")
    project.save(update_fields=["pm"])
    invisible = pm.get(BASE).json()
    assert invisible["summary"]["ALL"] == 0
    assert invisible["items"] == []


def test_billing_summary_search_and_financial_status():
    pmo, pm, _, draft, _ = setup_v2(amount="0.00")
    submitted = action(pm, draft, "submit").json()
    accepted = action(pmo, submitted, "review", approve=True).json()
    base = "/api/v1/annotation-projects/billing-requests"
    result = pmo.get(base, {"search": accepted["acceptance_no"], "status": "PENDING"})
    assert result.status_code == 200
    assert result.json()["summary"]["PENDING"] == 1
    item = result.json()["items"][0]
    assert item["invoice_status"] == "PENDING"
    assert item["receipt_status"] == "NOT_APPLICABLE"
    assert pmo.get(base, {"search": "does-not-exist"}).json()["count"] == 0
    assert pm.get(base).status_code == 403
    from django.contrib.auth import get_user_model
    from tests.test_project_billing_closure import complete_zero_application

    from modules.annotation.models import AcceptanceBillingRequest

    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    completed = complete_zero_application(
        actor, AcceptanceBillingRequest.objects.get(pk=item["id"])
    )
    assert completed["status"] == "COMPLETED_ZERO"
    filtered = pmo.get(base, {"status": "PENDING"}).json()
    assert filtered["count"] == 0
    assert filtered["summary"]["COMPLETED"] == 1
