from datetime import date
from uuid import uuid4

import pytest
from django.utils import timezone
from tests.test_operating_sources_db import add_week_detail

pytest_plugins = ["tests.test_operating_sources_db"]
pytestmark = pytest.mark.django_db


def test_cutover_is_bounded_resumable_and_excludes_external_only(data, monkeypatch):
    from modules.annotation import services
    from modules.annotation.models import OperatingWeeklyReport

    actor, _, project, _ = data
    person = project.pm
    person.position = None
    person.company = None
    person.save(update_fields=["position", "company"])
    first_fact = add_week_detail(data, date(2026, 10, 23))
    second_fact = add_week_detail(data, date(2026, 10, 30))
    second_fact.person_type = "兼职"
    second_fact.save(update_fields=["person_type"])
    reports = []
    for index, week in enumerate([date(2026, 10, 23), date(2026, 10, 30)]):
        reports.append(
            OperatingWeeklyReport.objects.create(
                project=project,
                week_start=week,
                checked_quantity="1",
                subsidy="0",
                extra_cost="0",
                deviation="",
                measures="",
                created_by=actor,
                first_submitted_at=timezone.now(),
                idempotency_key=f"cutover-{index}",
                request_digest="cutover",
                calculation_status="SUCCEEDED",
                calculation_version=1,
                # Snapshots already carry the effective-output rule (920b6515), so only
                # the position-cost identity cutover can mark them pending here.
                result={"source_snapshot": {"business_effective_quantities": []}, "old": True},
            )
        )
    assert first_fact.person_id
    monkeypatch.setattr(
        "modules.annotation.use_cases.operations.recalculation.schedule_operating_report_recalculation",
        lambda pk: False,
    )
    assert services.operating_report_computation(reports[0])["calculation_status"] == "PENDING"
    assert services.operating_report_computation(reports[1])["calculation_status"] == "SUCCEEDED"
    cutover_id = uuid4()
    services.invalidate_legacy_position_cost_snapshots(cutover_id=cutover_id, limit=1)
    services.invalidate_legacy_position_cost_snapshots(cutover_id=cutover_id, limit=1)
    services.invalidate_legacy_position_cost_snapshots(cutover_id=cutover_id, limit=1)
    for report in reports:
        report.refresh_from_db()
    assert reports[0].desired_version == 2
    assert reports[0].result["old"] is True
    assert reports[1].desired_version == 1


def test_retry_empty_unfinished_cutover_then_later_failed_report(data):
    from uuid import NAMESPACE_URL, uuid5

    from modules.annotation import services
    from modules.annotation.models import OperatingWeeklyReport, PositionCostRecalculation
    from modules.payroll import services as payroll

    actor, _, project, _ = data
    external = add_week_detail(data, date(2026, 10, 23))
    external.person_type = "兼职"
    external.save(update_fields=["person_type"])
    add_week_detail(data, date(2026, 10, 30))
    reports = []
    for index, week in enumerate([date(2026, 10, 23), date(2026, 10, 30)]):
        reports.append(
            OperatingWeeklyReport.objects.create(
                project=project,
                week_start=week,
                checked_quantity="1",
                subsidy="0",
                extra_cost="0",
                deviation="",
                measures="",
                created_by=actor,
                first_submitted_at=timezone.now(),
                idempotency_key=f"cutover-retry-page-{index}",
                request_digest="cutover-retry",
                calculation_status="SUCCEEDED",
                calculation_version=1,
                result={"source_snapshot": {}, "old": True},
            )
        )
    cutover_id = uuid4()
    services.invalidate_legacy_position_cost_snapshots(cutover_id=cutover_id, limit=1)
    job = PositionCostRecalculation.objects.get(
        change_id=uuid5(NAMESPACE_URL, "mmos:position-cost-cutover:" + str(cutover_id))
    )
    assert not job.targets.exists() and not job.summary["done"]
    payroll.retry_position_cost_identity_job(actor=actor, kind="CUTOVER", identity=str(cutover_id))
    job.refresh_from_db()
    assert job.status == "PENDING" and not job.summary["done"]
    services.invalidate_legacy_position_cost_snapshots(cutover_id=cutover_id, limit=1)
    services.invalidate_legacy_position_cost_snapshots(cutover_id=cutover_id, limit=1)
    reports[1].refresh_from_db()
    assert reports[1].desired_version == 2
    reports[1].calculation_status = "FAILED"
    reports[1].save(update_fields=["calculation_status"])
    services.recover_position_cost_recalculations(limit=10)
    job.refresh_from_db()
    assert job.summary["done"] and job.status == "FAILED"
    payroll.retry_position_cost_identity_job(actor=actor, kind="CUTOVER", identity=str(cutover_id))
    reports[1].refresh_from_db()
    job.refresh_from_db()
    assert job.status == "PENDING" and reports[1].calculation_status == "PENDING"
    assert reports[1].desired_version == 2
    reports[0].refresh_from_db()
    assert reports[0].desired_version == 1
