from datetime import date
from uuid import uuid4

import pytest

pytest_plugins = ["tests.test_operating_sources_db"]
pytestmark = pytest.mark.django_db


def test_missing_work_item_has_finite_automatic_retries(data, monkeypatch):
    from modules.annotation import services
    from modules.annotation.models import PositionCostRecalculationTarget
    from modules.payroll.models import PositionCostBatchRequest, PositionCostChange

    actor, company, project, _ = data
    position = project.pm.position
    position.company = company
    position.save(update_fields=["company"])
    request = PositionCostBatchRequest.objects.create(actor=actor, key=uuid4(), payload_digest="x")
    change = PositionCostChange.objects.create(
        actor=actor,
        company=company,
        position=position,
        request=request,
        commands=[],
        before=[],
        after=[],
        intervals=[{"start": "2026-10-01", "end": None}],
        before_version="a",
        after_version="b",
    )
    monkeypatch.setattr(
        "modules.annotation.use_cases.operations.position_cost_impact._position_cost_targets",
        lambda **kw: ({(project.pk, date(2026, 10, 23))}, 0),
    )
    services.invalidate_position_cost_changes(change_ids=[str(change.pk)])
    for _ in range(5):
        services.recover_position_cost_recalculations(limit=10)
    target = PositionCostRecalculationTarget.objects.get(job__change_id=change.pk)
    assert target.reconciliation_attempts == 3
    assert (
        services.position_cost_recalculation_status(change_ids=[str(change.pk)])[0]["status"]
        == "FAILED"
    )
    change.refresh_from_db()
    assert change.recalculation_error_code == "WORK_ITEM_RECONCILIATION_FAILED"
    services.recover_position_cost_recalculations(limit=10)
    target.refresh_from_db()
    assert target.reconciliation_attempts == 3
