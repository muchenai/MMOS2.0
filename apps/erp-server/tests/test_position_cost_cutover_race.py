from datetime import date
from uuid import uuid4

import pytest
from django.utils import timezone
from tests.test_operating_sources_db import add_week_detail

pytest_plugins = ["tests.test_operating_sources_db"]
pytestmark = pytest.mark.django_db


def test_cutover_rechecks_marker_after_target_discovery(data, monkeypatch):
    from modules.annotation import services
    from modules.annotation.models import OperatingWeeklyReport
    from modules.annotation.use_cases.operations import position_cost_impact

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
        idempotency_key="cutover-recheck",
        request_digest="x",
        calculation_status="SUCCEEDED",
        calculation_version=1,
        result={"source_snapshot": {}},
    )
    original = position_cost_impact._position_cost_targets

    def discover(**kwargs):
        result = original(**kwargs)
        OperatingWeeklyReport.objects.filter(pk=report.pk).update(
            result={"source_snapshot": {"position_cost_identity": True}}
        )
        return result

    monkeypatch.setattr(position_cost_impact, "_position_cost_targets", discover)
    services.invalidate_legacy_position_cost_snapshots(cutover_id=uuid4(), limit=10)
    report.refresh_from_db()
    assert report.desired_version == 1 and report.calculation_status == "SUCCEEDED"
