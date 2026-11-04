from uuid import uuid4

import pytest

pytest_plugins = ["tests.test_operating_recalculation"]
pytestmark = pytest.mark.django_db


def test_direct_status_does_not_finish_incomplete_cutover(report):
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
    assert (
        services.position_cost_recalculation_status(change_ids=[str(job.change_id)])[0]["status"]
        == "PENDING"
    )
    job.refresh_from_db()
    assert job.status == "PENDING"


def test_completed_empty_cutover_has_terminal_success():
    from modules.annotation import services
    from modules.annotation.models import PositionCostRecalculation

    job = PositionCostRecalculation.objects.create(
        change_id=uuid4(), kind="CUTOVER", scope_digest="c" * 64, summary={"done": True}
    )
    assert (
        services.position_cost_recalculation_status(change_ids=[str(job.change_id)])[0]["status"]
        == "SUCCEEDED"
    )
    job.refresh_from_db()
    assert job.status == "SUCCEEDED"
