"""Retired project intake and compatibility of previously imported projects."""

import pytest
from django.db import IntegrityError, transaction
from tests.test_pmo_project_initiation import BASE, grant, post
from tests.test_pmo_project_initiation import case as initiation_case

from modules.annotation.models import (
    HistoricalProjectImportBatch,
    Project,
    ProjectInitiationRequest,
    ProjectRequirement,
    ProjectStatusHistory,
)
from modules.audit.models import BusinessOperation

pytestmark = pytest.mark.django_db


@pytest.fixture(params=["LEGACY", "GRANULAR"])
def case(settings, request, monkeypatch):
    actors = initiation_case.__wrapped__(settings, request, monkeypatch)
    grant(actors.pmo.user, actors.pmo.person, "edit_project_basics")
    grant(actors.pmo.user, actors.pmo.person, "change_project")
    return actors


@pytest.fixture
def historical(case):
    batch = HistoricalProjectImportBatch.objects.create(
        actor=case.pmo.user, idempotency_key="archived-batch", fingerprint="a" * 64
    )
    return Project.objects.create(
        project_code="HISTORY-001",
        project_name="合成历史项目",
        customer=case.requirement.customer,
        pm=case.pm.person,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        historical_import_metadata={
            "batch_id": batch.pk,
            "row_key": "source-row-1",
            "source_url": "https://example.test/sheets/history",
            "source_label": "合成历史清单",
            "original_project_code": "HISTORY-001",
        },
        status="OPERATING",
        commercial_workflow_version=2,
        flow_revision=1,
    )


def test_historical_intake_endpoints_are_retired(case):
    tracked_models = (
        Project,
        HistoricalProjectImportBatch,
        ProjectRequirement,
        ProjectInitiationRequest,
        ProjectStatusHistory,
        BusinessOperation,
    )
    counts = [model.objects.count() for model in tracked_models]
    prefix = "historical-project-import/"
    client = case.pmo.client
    responses = (
        client.get(BASE + prefix + "capabilities"),
        post(
            client,
            prefix + "preview",
            {
                "customer_id": case.requirement.customer_id,
                "rows": [
                    {
                        "row_key": "source-row-2",
                        "project_code": "HISTORY-002",
                        "project_name": "合成历史项目",
                        "pm_id": case.pm.person.pk,
                        "source_url": "https://example.test/sheets/history",
                        "source_label": "合成历史清单",
                        "hold_reason": "",
                        "selected": True,
                    }
                ],
            },
        ),
        post(
            client,
            prefix + "confirm",
            {"confirmation_token": "old-preview-token", "idempotency_key": "history-key"},
        ),
    )
    assert [response.status_code for response in responses] == [404, 404, 404]
    assert [model.objects.count() for model in tracked_models] == counts


def test_native_required_links_and_historical_pm_constraints_remain_enforced(case):
    values = {
        "project_code": "CONSTRAINT-1",
        "project_name": "约束测试项目",
        "customer": case.requirement.customer,
        "is_legacy": False,
    }
    with pytest.raises(IntegrityError), transaction.atomic():
        Project.objects.create(**values, pm=case.pm.person)
    with pytest.raises(IntegrityError), transaction.atomic():
        Project.objects.create(**values, project_origin="HISTORICAL_IMPORT")


def test_ordinary_edit_cannot_change_source_code_or_evidence(case, historical):
    for changes in (
        {"project_origin": "NATIVE"},
        {"project_code": "REPLACED"},
        {"historical_import_metadata": {}},
    ):
        response = case.pmo.client.patch(
            BASE + f"projects/{historical.pk}",
            {"version": historical.version, **changes},
            content_type="application/json",
        )
        assert response.status_code == 422
    historical.refresh_from_db()
    assert historical.project_origin == "HISTORICAL_IMPORT"
    assert historical.project_code == "HISTORY-001"
    assert historical.historical_import_metadata["original_project_code"] == "HISTORY-001"
