import pytest
from django.core.exceptions import PermissionDenied
from tests.legacy_invoice_helpers import seed_client_invoice
from tests.test_billing_application_invoices import billing_scenario as billing_scenario
from tests.test_receipt_project_search import rows as rows
from tests.test_rev7_group_invoices import approved_group
from tests.test_rev7_group_invoices import configure as configure
from tests.test_settlements import ledger_project as ledger_project

from modules.annotation import services

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("term", ["Finance", "fin-1", " FIN-1 "])
def test_single_invoice_project_search_matches_name_code_only(rows, term):
    actor, _ = rows
    assert services.settlement_invoices(actor, project_search=term)["count"] == 1
    assert services.settlement_invoices(actor, project_search=term, search="missing")["count"] == 0
    assert services.settlement_invoices(actor, project_search="INV-001")["count"] == 0
    assert services.settlement_invoices(actor, project_search="")["count"] == 1


def test_group_invoice_search_matches_secondary_project_without_duplicates():
    pmo, _, first, second, _, _, body = approved_group()
    seed_client_invoice(pmo, body)
    url = "/api/v1/annotation-projects/settlement/invoices"
    for term in [first.project_code, second.project_name, second.project_code]:
        page = pmo.get(url, {"project_search": term, "limit": 1}).json()
        assert page["count"] == 1
        assert len(page["items"]) == 1
    assert pmo.get(url, {"project_search": "missing"}).json()["count"] == 0


def test_application_invoice_search_matches_member_projects(billing_scenario):
    from modules.annotation.models.settlement import SettlementInvoice

    _, finance, _, payload = billing_scenario
    response = finance.post(
        "/api/v1/annotation-projects/settlement/invoices/from-billing-application",
        payload,
        content_type="application/json",
    )
    assert response.status_code == 200
    invoice = SettlementInvoice.objects.get()
    url = "/api/v1/annotation-projects/settlement/invoices"
    for member in invoice.billing_application.members.select_related("batch__project"):
        page = finance.get(
            url, {"project_search": member.batch.project.project_code, "limit": 1}
        ).json()
        assert page["count"] == 1
        assert len(page["items"]) == 1
    assert finance.get(url, {"project_search": "missing"}).json()["count"] == 0


def test_project_keyword_requires_financial_field_access(rows, monkeypatch):
    def denied(*args, **kwargs):
        raise PermissionDenied

    monkeypatch.setattr("modules.annotation.use_cases.settlements.require_search", denied)
    with pytest.raises(PermissionDenied):
        services.settlement_invoices(rows[0], project_search="Finance")


def test_anchor_project_cannot_relax_cross_member_search_field_scope(settings):
    from granular_helpers import grant_operation
    from granular_settlement_helpers import create_settlement_context

    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "iam.access_finance")
    grant_operation(ctx.person, "annotation.view_settlement_invoice", "all")
    for field in ("project_name", "project_code"):
        grant_operation(ctx.person, f"iam.fin_invoice_{field}_view", "self")
    with pytest.raises(PermissionDenied):
        services.settlement_invoices(
            ctx.actor, project_id=ctx.project.pk, project_search="other-hidden-project"
        )
    for field in ("project_name", "project_code"):
        grant_operation(ctx.person, f"iam.fin_invoice_{field}_view", "all")
    assert (
        services.settlement_invoices(
            ctx.actor, project_id=ctx.project.pk, project_search="other-hidden-project"
        )["count"]
        == 0
    )
