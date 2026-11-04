from datetime import date
from uuid import uuid4

import pytest
from django.utils import timezone

pytest_plugins = ["tests.test_operating_sources_db"]
pytestmark = pytest.mark.django_db


def test_mapping_intent_recovers_once_without_changed_amount(
    data, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation import services as annotation
    from modules.annotation.models import OperatingWeeklyReport
    from modules.payroll import services as payroll
    from modules.payroll.models import PositionCostMappingRequest, PositionCostVersion

    actor, company, project, _ = data
    person = project.pm
    person.position.company = company
    person.position.save(update_fields=["company"])
    PositionCostVersion.objects.create(
        position_name=person.position.position_name,
        effective_month=date(2026, 10, 1),
        daily_cost="100",
    )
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
        idempotency_key="mapping",
        request_digest="mapping",
        calculation_status="SUCCEEDED",
        calculation_version=1,
        result={"old": True},
    )
    monkeypatch.setattr(
        "modules.annotation.use_cases.operations.position_cost_impact._position_cost_targets",
        lambda **kw: ({(project.pk, report.week_start)}, 0),
    )
    monkeypatch.setattr(
        "modules.annotation.use_cases.operations.recalculation.schedule_operating_report_recalculation",
        lambda pk: False,
    )
    preview = payroll.preview_position_cost_mapping(actor=actor)
    with django_capture_on_commit_callbacks(execute=False):
        payroll.apply_position_cost_mapping(actor=actor, preview_digest=preview["digest"])
    intent = PositionCostMappingRequest.objects.get(digest=preview["digest"])
    assert intent.status == "PENDING"
    annotation.recover_position_cost_recalculations(limit=10)
    intent.refresh_from_db()
    report.refresh_from_db()
    assert intent.status == "FINALIZED"
    assert report.desired_version == 2 and report.result == {"old": True}
    mappings = [
        {"position_id": person.position_id, "company_id": company.pk, "month": "2026-10-01"}
    ]
    annotation.invalidate_position_cost_mapping(
        mapping_digest=preview["digest"], mappings=mappings, generation=1
    )
    report.refresh_from_db()
    assert report.desired_version == 2


def test_real_retry_reuses_captured_report_version(data, monkeypatch):
    from modules.annotation import services as annotation
    from modules.annotation.models import OperatingWeeklyReport
    from modules.payroll import services as payroll
    from modules.payroll.models import PositionCostBatchRequest, PositionCostChange

    actor, company, project, _ = data
    position = project.pm.position
    position.company = company
    position.save(update_fields=["company"])
    request = PositionCostBatchRequest.objects.create(actor=actor, key=uuid4(), payload_digest="x")
    change = PositionCostChange.objects.create(
        actor=actor,
        position=position,
        company=company,
        request=request,
        commands=[],
        before=[],
        after=[],
        intervals=[{"start": "2026-10-01", "end": None}],
        before_version="a",
        after_version="b",
    )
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
        idempotency_key="real-retry",
        request_digest="real-retry",
        calculation_status="SUCCEEDED",
        calculation_version=1,
        result={"old": True},
    )
    monkeypatch.setattr(
        "modules.annotation.use_cases.operations.position_cost_impact._position_cost_targets",
        lambda **kw: ({(project.pk, report.week_start)}, 0),
    )
    annotation.invalidate_position_cost_changes(change_ids=[str(change.pk)])
    report.refresh_from_db()
    assert report.desired_version == 2
    report.calculation_status = "FAILED"
    report.error_code = "CALCULATION_FAILED"
    report.save(update_fields=["calculation_status", "error_code"])
    assert (
        annotation.position_cost_recalculation_status(change_ids=[str(change.pk)])[0]["status"]
        == "FAILED"
    )
    payroll.retry_position_cost_change_recalculation(actor, change.pk)
    report.refresh_from_db()
    assert report.desired_version == 2
    assert report.calculation_status == "PENDING" and report.result == {"old": True}


def test_unsubmitted_without_current_fact_never_counts_as_reconciled(data, monkeypatch):
    from modules.annotation import services as annotation
    from modules.payroll.models import PositionCostBatchRequest, PositionCostChange

    actor, company, project, _ = data
    position = project.pm.position
    position.company = company
    position.save(update_fields=["company"])
    request = PositionCostBatchRequest.objects.create(actor=actor, key=uuid4(), payload_digest="x")
    change = PositionCostChange.objects.create(
        actor=actor,
        position=position,
        company=company,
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
    annotation.invalidate_position_cost_changes(change_ids=[str(change.pk)])
    status = annotation.position_cost_recalculation_status(change_ids=[str(change.pk)])[0]
    assert status["status"] != "SUCCEEDED"
