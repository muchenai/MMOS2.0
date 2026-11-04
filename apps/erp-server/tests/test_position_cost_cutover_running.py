from datetime import date
from uuid import uuid4

import pytest
from django.utils import timezone
from tests.test_operating_sources_db import add_week_detail

pytest_plugins = ["tests.test_operating_sources_db"]
pytestmark = pytest.mark.django_db


def test_cutover_invalidates_running_old_snapshot(data):
    from modules.annotation import services
    from modules.annotation.models import OperatingWeeklyReport

    actor, _, project, _ = data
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
        idempotency_key="cutover-running",
        request_digest="x",
        calculation_status="RUNNING",
        calculation_version=1,
        result={"source_snapshot": {}, "old": True},
    )
    services.invalidate_legacy_position_cost_snapshots(cutover_id=uuid4(), limit=10)
    report.refresh_from_db()
    assert report.desired_version == 2 and report.calculation_status == "PENDING"
