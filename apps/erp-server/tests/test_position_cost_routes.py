from uuid import uuid4

import pytest

from finance_test_helpers import business_values

pytest_plugins = ["tests.test_position_cost_api"]
pytestmark = pytest.mark.django_db
URL = "/api/v1/payroll/position-costs"


def test_preview_impact_and_retry_route_return_scoped_status(admin_client, monkeypatch):
    from django.test import Client

    from modules.annotation import services as annotation
    from modules.iam.models import User
    from modules.organization.models import Position
    from modules.payroll.models import PositionCostBatchRequest, PositionCostChange

    actor = User.objects.get(is_superuser=True)
    position = Position.objects.get(position_name="A")
    command = {
        "position_id": position.pk,
        "operation": "CREATE",
        "month": "2026-10",
        "mode": "FORWARD",
        "daily_cost": "100",
        "expected_version": 0,
    }
    preview = admin_client.post(
        URL + "/batch/preview", data={"commands": [command]}, content_type="application/json"
    )
    assert preview.status_code == 200
    assert business_values(preview.json()["groups"][0]["impact"]) == {
        "affected_project_count": 0,
        "saved_report_count": 0,
        "unsubmitted_week_count": 0,
        "blocked_source_count": 0,
    }
    request = PositionCostBatchRequest.objects.create(actor=actor, key=uuid4(), payload_digest="x")
    change = PositionCostChange.objects.create(
        actor=actor,
        position=position,
        company_id=position.company_id,
        request=request,
        commands=[],
        before=[],
        after=[],
        intervals=[{"start": "2026-10-01", "end": None}],
        before_version="a",
        after_version="b",
        recalculation_status="FAILED",
        recalculation_error_code="CALCULATION_FAILED",
    )
    calls = []
    monkeypatch.setattr(
        annotation, "retry_position_cost_recalculation", lambda **kw: calls.append(kw)
    )
    retry_url = URL + f"/changes/{change.pk}/retry"
    assert Client().post(retry_url).status_code == 401
    response = admin_client.post(retry_url)
    assert response.status_code == 200
    assert response.json() == {"change_id": str(change.pk), "status": "PENDING", "generation": 2}
    assert calls == [{"change_id": str(change.pk), "generation": 2}]
    row = admin_client.get(URL + "/changes").json()["items"][0]
    assert row["recalculation_generation"] == 2
    assert row["recalculation_error_code"] == ""
    assert row["recalculation_summary"] == {}
