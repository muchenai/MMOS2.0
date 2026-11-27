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


def test_receipt_status_filters_before_counting_and_paging(rows):
    actor, project = rows
    own = SettlementReceipt.objects.filter(project=project).order_by("pk")
    reversed_ids = list(own.values_list("pk", flat=True)[:5])
    SettlementReceipt.objects.filter(pk__in=reversed_ids).update(status="REVERSED")
    reversed_page = services.settlement_receipts(actor, status="REVERSED")
    assert reversed_page["count"] == 5
    assert {row["id"] for row in reversed_page["items"]} == set(reversed_ids)
    assert {row["status"] for row in reversed_page["items"]} == {"REVERSED"}
    posted = services.settlement_receipts(actor, status="POSTED", offset=10, limit=10)
    assert posted["count"] == 19
    assert len(posted["items"]) == 9
    assert {row["status"] for row in posted["items"]} == {"POSTED"}
    assert services.settlement_receipts(actor)["count"] == 24
    # Status intersects with the keyword filters rather than replacing them.
    other = {"project_search": "Other"}
    assert services.settlement_receipts(actor, status="POSTED", **other)["count"] == 1
    assert services.settlement_receipts(actor, status="REVERSED", **other)["count"] == 0


def test_http_receipt_status_accepts_known_values_only(rows, client):
    actor, project = rows
    SettlementReceipt.objects.filter(project=project, reference="MATCH-0").update(status="REVERSED")
    url = "/api/v1/annotation-projects/settlement/receipts"
    response = client.get(url, {"status": "REVERSED"})
    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert response.json()["items"][0]["reference"] == "MATCH-0"
    assert client.get(url, {"status": "UNKNOWN"}).status_code == 422


def test_receipt_status_filter_requires_status_field_permission(rows, monkeypatch):
    actor, _ = rows
    checked = []

    def deny(actor, resource, fields, **kwargs):
        checked.append((resource, fields))
        raise PermissionDenied

    monkeypatch.setattr("modules.annotation.use_cases.settlements.require_search", deny)
    with pytest.raises(PermissionDenied):
        services.settlement_receipts(actor, status="POSTED")
    assert checked == [("receipt", ("status",))]


@pytest.mark.parametrize("kind", ["receipts", "receivables"])
def test_project_search_requires_field_permissions(rows, monkeypatch, kind):
    actor, _ = rows

    def deny(*args, **kwargs):
        raise PermissionDenied

    monkeypatch.setattr("modules.annotation.use_cases.settlements.require_search", deny)
    with pytest.raises(PermissionDenied):
        getattr(services, f"settlement_{kind}")(actor, project_search="Finance")
