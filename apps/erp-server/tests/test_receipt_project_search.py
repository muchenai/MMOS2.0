"""Project keywords filter authorized ledger rows before counting and pagination."""

from datetime import date

import pytest
from django.core.exceptions import PermissionDenied
from tests.legacy_invoice_helpers import seed_invoice
from tests.test_bank_http import client as client
from tests.test_settlements import invoice_payload
from tests.test_settlements import ledger_project as ledger_project

from modules.annotation import services
from modules.annotation.models import Project
from modules.annotation.models.settlement import SettlementReceipt

pytestmark = pytest.mark.django_db


@pytest.fixture
def rows(ledger_project):
    user, project, batches = ledger_project
    seed_invoice(user, invoice_payload(project, batches))
    for index in range(23):
        SettlementReceipt.objects.create(
            project=project,
            actor=user,
            received_on=date(2026, 11, 1),
            amount="10.00",
            reference=f"MATCH-{index}",
            idempotency_key=f"r-{index}",
        )
    other = Project.objects.create(
        is_legacy=False,
        project_code="OTHER-2",
        project_name="Other project",
        customer=project.customer,
        requirement=project.requirement,
        pm=project.pm,
        status="OPERATING",
    )
    SettlementReceipt.objects.create(
        project=other,
        actor=user,
        received_on=date(2026, 11, 1),
        amount="10.00",
        reference="Finance FIN-1",
        idempotency_key="other",
    )
    return user, project


@pytest.mark.parametrize("term", ["Finance", "fin-1", " FIN-1 "])
def test_receipt_project_search_matches_name_or_code_before_paging(rows, term):
    actor, _ = rows
    page = services.settlement_receipts(actor, project_search=term, offset=20, limit=20)
    assert page["count"] == 23
    assert len(page["items"]) == 3
    assert all(row["reference"].startswith("MATCH") for row in page["items"])
    assert services.settlement_receipts(actor, project_search=term, search="MATCH-22")["count"] == 1
    assert services.settlement_receipts(actor, project_search="unknown")["count"] == 0
    assert services.settlement_receipts(actor, project_search="")["count"] == 24


@pytest.mark.parametrize("term", ["Finance", "FIN-1"])
def test_receivable_project_search_and_business_keyword_intersect(rows, term):
    actor, _ = rows
    assert services.settlement_receivables(actor, project_search=term)["count"] == 2
    assert (
        services.settlement_receivables(actor, project_search=term, search="missing")["count"] == 0
    )
    assert services.settlement_receivables(actor, project_search="INV-001")["count"] == 0


@pytest.mark.parametrize("kind", ["receipts", "receivables"])
def test_http_accepts_project_keyword(rows, client, kind):
    response = client.get(
        f"/api/v1/annotation-projects/settlement/{kind}", {"project_search": "missing"}
    )
    assert response.status_code == 200
    assert response.json()["count"] == 0


@pytest.mark.parametrize("kind", ["receipts", "receivables"])
def test_project_search_requires_field_permissions(rows, monkeypatch, kind):
    actor, _ = rows

    def deny(*args, **kwargs):
        raise PermissionDenied

    monkeypatch.setattr("modules.annotation.use_cases.settlements.require_search", deny)
    with pytest.raises(PermissionDenied):
        getattr(services, f"settlement_{kind}")(actor, project_search="Finance")
