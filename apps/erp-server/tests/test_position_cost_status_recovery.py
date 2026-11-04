from datetime import date
from uuid import uuid4

import pytest
from django.utils import timezone
from tests.test_operating_sources_db import add_week_detail

pytest_plugins = ["tests.test_operating_sources_db", "tests.test_operating_recalculation"]
pytestmark = pytest.mark.django_db


def test_blocked_internal_source_marks_legacy_snapshot_stale(data):
    from modules.annotation import services
    from modules.annotation.models import OperatingWeeklyReport, ProjectOutputSyncJob

    actor, _, project, config = data
    fact = add_week_detail(data, date(2026, 10, 23))
    ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=fact.work_date,
        date_to=fact.work_date,
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="FAILED",
    )
    report = OperatingWeeklyReport.objects.create(
        project=project,
        week_start=fact.work_date,
        checked_quantity="1",
        subsidy="0",
        extra_cost="0",
        deviation="",
        measures="",
        created_by=actor,
        first_submitted_at=timezone.now(),
        idempotency_key="blocked-identity",
        request_digest="x",
        calculation_status="SUCCEEDED",
        calculation_version=1,
        result={"source_snapshot": {}, "old": True},
    )
    result = services.operating_report_computation(report)
    assert result["calculation_status"] == "PENDING"
    assert any(item["code"] == "POSITION_COST_IDENTITY_PENDING" for item in result["issues"])


def test_recovery_projects_mapping_and_completed_cutover_statuses(report):
    from modules.annotation import services
    from modules.annotation.models import PositionCostRecalculation, PositionCostRecalculationTarget

    report.calculation_status = "FAILED"
    report.error_code = "CALCULATION_FAILED"
    report.save(update_fields=["calculation_status", "error_code"])
    jobs = []
    for kind in ("MAPPING", "CUTOVER"):
        job = PositionCostRecalculation.objects.create(
            change_id=uuid4(),
            kind=kind,
            scope_digest="a" * 64,
            summary={"done": True} if kind == "CUTOVER" else {},
        )
        PositionCostRecalculationTarget.objects.create(
            job=job,
            project=report.project,
            week_start=report.week_start,
            report=report,
            desired_version=report.desired_version,
            work_item_reconciled=True,
        )
        jobs.append(job)
    services.recover_position_cost_recalculations(limit=10)
    for job in jobs:
        job.refresh_from_db()
        assert job.status == "FAILED" and job.error_code == "CALCULATION_FAILED"
    report.calculation_status = "SUCCEEDED"
    report.calculation_version = report.desired_version
    report.save(update_fields=["calculation_status", "calculation_version"])
    services.recover_position_cost_recalculations(limit=10)
    for job in jobs:
        job.refresh_from_db()
        assert job.status == "SUCCEEDED" and job.error_code == ""


def test_unfinished_cutover_scan_is_not_marked_complete(report):
    from modules.annotation import services
    from modules.annotation.models import PositionCostRecalculation, PositionCostRecalculationTarget

    report.calculation_status = "SUCCEEDED"
    report.calculation_version = report.desired_version
    report.save(update_fields=["calculation_status", "calculation_version"])
    job = PositionCostRecalculation.objects.create(
        change_id=uuid4(), kind="CUTOVER", scope_digest="b" * 64, summary={"done": False}
    )
    PositionCostRecalculationTarget.objects.create(
        job=job,
        project=report.project,
        week_start=report.week_start,
        report=report,
        desired_version=report.desired_version,
        work_item_reconciled=True,
    )
    services.recover_position_cost_recalculations(limit=10)
    job.refresh_from_db()
    assert job.status == "PENDING"
