from datetime import date
from uuid import uuid4

import pytest
from django.db import IntegrityError, transaction
from tests.test_operating_sources_db import add_week_detail

from modules.payroll.tests.test_position_cost_commands import roster as roster

pytest_plugins = ["tests.test_operating_sources_db"]
pytestmark = pytest.mark.django_db


def test_ledger_has_unique_identity_and_unique_normalized_project_week(data):
    from modules.annotation.models import PositionCostRecalculation, PositionCostRecalculationTarget

    _, _, project, _ = data
    change_id = uuid4()
    job = PositionCostRecalculation.objects.create(
        change_id=change_id, scope_digest="a" * 64, kind="COST_CHANGE"
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        PositionCostRecalculation.objects.create(
            change_id=change_id, scope_digest="b" * 64, kind="COST_CHANGE"
        )
    PositionCostRecalculationTarget.objects.create(
        job=job, project=project, week_start=date(2026, 10, 23), work_item_reconciled=True
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        PositionCostRecalculationTarget.objects.create(
            job=job, project=project, week_start=date(2026, 10, 23)
        )


def test_batch_union_replay_and_stale_then_current_coverage_after_unread_refresh(data):
    from django.utils import timezone

    from modules.annotation import services
    from modules.annotation.models import OperatingWeeklyReport, ProjectOutputSyncJob
    from modules.payroll.models import PositionCostBatchRequest, PositionCostChange

    actor, company, project, _ = data
    person = project.pm
    person.company = company
    person.save(update_fields=["company"])
    person.position.company = company
    person.position.save(update_fields=["company"])
    receipt = PositionCostBatchRequest.objects.create(actor=actor, key=uuid4(), payload_digest="x")
    changes = [
        PositionCostChange.objects.create(
            position=person.position,
            company=company,
            actor=actor,
            request=receipt,
            commands=[],
            before=[],
            after=[],
            intervals=[{"start": "2026-10-01", "end": None}],
            before_version="a",
            after_version="b",
        )
        for _ in range(2)
    ]
    week = date(2026, 10, 23)
    attendance = add_week_detail(data, week)
    ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=attendance.work_date,
        date_to=attendance.work_date,
        logical_source_id=attendance.logical_source_id,
        source_version=attendance.source_version,
        status="FAILED",
        error_code="feishu_unavailable",
    )
    report = OperatingWeeklyReport.objects.create(
        project=project,
        week_start=week,
        checked_quantity="1",
        subsidy="0",
        extra_cost="0",
        deviation="untouched",
        measures="untouched",
        created_by=actor,
        first_submitted_at=timezone.now(),
        idempotency_key="position-cost-ledger",
        request_digest="x",
        calculation_status="SUCCEEDED",
        calculation_version=1,
        result={"old": True},
    )
    assert services.preview_position_cost_impact(
        position_id=person.position_id, company_id=company.pk, intervals=changes[0].intervals
    ) == {
        "affected_project_count": 1,
        "saved_report_count": 1,
        "unsubmitted_week_count": 0,
        "blocked_source_count": 0,
    }
    ids = [str(change.pk) for change in changes]
    first = services.invalidate_position_cost_changes(change_ids=ids)
    assert first["saved_report_count"] == 1
    report.refresh_from_db()
    assert report.desired_version == 2
    assert report.result == {"old": True}
    services.invalidate_position_cost_changes(change_ids=ids)
    report.refresh_from_db()
    assert report.desired_version == 2
    report.desired_version = 3
    report.calculation_version = 2
    report.calculation_status = "PENDING"
    report.save(update_fields=["desired_version", "calculation_version", "calculation_status"])
    statuses = services.position_cost_recalculation_status(change_ids=ids)
    assert all(item["status"] == "PENDING" for item in statuses)
    report.calculation_version = 3
    report.calculation_status = "SUCCEEDED"
    report.save(update_fields=["calculation_version", "calculation_status"])
    statuses = services.position_cost_recalculation_status(change_ids=ids)
    assert all(item["status"] == "SUCCEEDED" for item in statuses)
    report.refresh_from_db()
    assert report.deviation == "untouched" and report.measures == "untouched"


def test_business_batch_handoff_is_post_commit_and_receipt_bound(
    roster, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation import services as annotation
    from modules.payroll import services as payroll
    from modules.payroll.tests.test_position_cost_commands import command

    actor, _, _, position = roster
    calls = []
    monkeypatch.setattr(
        annotation, "invalidate_position_cost_changes", lambda **kw: calls.append(kw["change_ids"])
    )
    commands = [command(position)]
    preview = payroll.preview_position_cost_batch(actor, commands)
    with django_capture_on_commit_callbacks(execute=True):
        result = payroll.apply_position_cost_batch(
            actor, commands, preview_digest=preview["digest"], idempotency_key=uuid4()
        )
        assert not calls
    assert calls == [[result["groups"][0]["change_id"]]]


def test_recovery_discovers_committed_receipt_and_preserves_batch(roster, monkeypatch):
    from modules.annotation import services as annotation
    from modules.payroll import services as payroll
    from modules.payroll.tests.test_position_cost_commands import command

    actor, _, _, position = roster
    commands = [command(position)]
    preview = payroll.preview_position_cost_batch(actor, commands)
    result = payroll.apply_position_cost_batch(
        actor, commands, preview_digest=preview["digest"], idempotency_key=uuid4()
    )
    calls = []
    monkeypatch.setattr(
        annotation,
        "invalidate_position_cost_changes",
        lambda **kw: calls.append(kw["change_ids"]) or {},
    )
    annotation.recover_position_cost_recalculations(limit=10)
    assert calls == [[result["groups"][0]["change_id"]]]
