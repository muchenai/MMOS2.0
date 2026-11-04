from datetime import date
from uuid import uuid4

import pytest
from tests.test_operating_sources_db import add_week_detail

pytest_plugins = ["tests.test_operating_sources_db"]
pytestmark = pytest.mark.django_db


def test_unsubmitted_real_fact_reconciles_exact_week_without_creating_report(data):
    from modules.annotation import services as annotation
    from modules.annotation.models import (
        OperatingWeeklyReport,
        PositionCostRecalculationTarget,
        ProjectWorkItem,
    )
    from modules.payroll.models import PositionCostBatchRequest, PositionCostChange

    actor, company, project, _ = data
    person = project.pm
    person.company = company
    person.save(update_fields=["company"])
    person.position.company = company
    person.position.save(update_fields=["company"])
    add_week_detail(data, date(2026, 10, 1))
    request = PositionCostBatchRequest.objects.create(actor=actor, key=uuid4(), payload_digest="x")
    change = PositionCostChange.objects.create(
        actor=actor,
        position=person.position,
        company=company,
        request=request,
        commands=[],
        before=[],
        after=[],
        intervals=[{"start": "2026-10-01", "end": "2026-11-01"}],
        before_version="a",
        after_version="b",
    )
    result = annotation.invalidate_position_cost_changes(change_ids=[str(change.pk)])
    assert result == {"saved_report_count": 0, "unsubmitted_week_count": 1}
    assert not OperatingWeeklyReport.objects.filter(project=project).exists()
    target = PositionCostRecalculationTarget.objects.get(job__change_id=change.pk)
    assert target.week_start == date(2026, 9, 25) and target.work_item_reconciled
    assert (
        ProjectWorkItem.objects.get(source_key=f"operating:{project.pk}:2026-09-25").status
        == "OPEN"
    )
    assert (
        annotation.position_cost_recalculation_status(change_ids=[str(change.pk)])[0]["status"]
        == "SUCCEEDED"
    )
