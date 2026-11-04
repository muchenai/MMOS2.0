from datetime import date
from uuid import uuid4

import pytest
from django.utils import timezone
from tests.test_operating_sources_db import add_week_detail

pytest_plugins = ["tests.test_operating_sources_db"]
pytestmark = pytest.mark.django_db


def test_retry_before_handoff_finalizes_whole_receipt(data):
    from modules.annotation.models import OperatingWeeklyReport, PositionCostRecalculation
    from modules.payroll import services
    from modules.payroll.models import PositionCostBatchRequest, PositionCostChange

    actor, company, project, _ = data
    person = project.pm
    person.company = company
    person.save(update_fields=["company"])
    person.position.company = company
    person.position.save(update_fields=["company"])
    add_week_detail(data, date(2026, 10, 23))
    report = OperatingWeeklyReport.objects.create(
        project=project,
        week_start=date(2026, 10, 23),
        checked_quantity="1",
        subsidy="0",
        extra_cost="0",
        deviation="",
        measures="",
        created_by=actor,
        first_submitted_at=timezone.now(),
        idempotency_key="retry-missing-job",
        request_digest="x",
    )
    request = PositionCostBatchRequest.objects.create(actor=actor, key=uuid4(), payload_digest="x")
    changes = [
        PositionCostChange.objects.create(
            actor=actor,
            company=company,
            position=person.position,
            request=request,
            commands=[],
            before=[],
            after=[],
            intervals=[{"start": "2026-10-01", "end": None}],
            before_version="a",
            after_version="b",
        )
        for _ in range(2)
    ]
    services.retry_position_cost_change_recalculation(actor, changes[0].pk)
    report.refresh_from_db()
    assert report.desired_version == 2
    assert (
        PositionCostRecalculation.objects.filter(change_id__in=[row.pk for row in changes]).count()
        == 2
    )
