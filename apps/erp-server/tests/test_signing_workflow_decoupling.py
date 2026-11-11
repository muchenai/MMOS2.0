import pytest
from tests.test_quotations import BASE, create, post, review, setup_quote
from tests.test_rev7_startup import submit, waiting_project

from modules.annotation.models import ProjectQuote

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def identity_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


@pytest.mark.parametrize("direct", [False, True])
def test_required_customer_can_quote_without_signing(direct):
    pmo, pm, project, _, payload = setup_quote()
    project.customer.requires_quotation_signing = True
    project.customer.save(update_fields=["requires_quotation_signing"])
    row = create(pmo if direct else pm, payload)
    if not direct:
        response = review(pmo, row)
        assert response.status_code == 200, response.content
    assert ProjectQuote.objects.get(pk=row["quote_id"]).status == "SUCCEEDED"


def test_pending_signing_blocks_startup_but_remains_independent_of_quotation():
    user, _, project = waiting_project(signing=True)
    submit(user, project, "MANAGEMENT")
    result = submit(user, project, "OUTPUT")
    assert result["project_status"] == "WAITING_START"
    assert "SIGNING" in result["missing_conditions"]


def test_quote_submission_cannot_write_project_signing():
    pmo, pm, project, _, payload = setup_quote()
    response = post(pm, BASE, {**payload, "aidp_project_id": "old-client-signing"})
    assert response.status_code == 422
    assert not ProjectQuote.objects.filter(project=project).exists()
