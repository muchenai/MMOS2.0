from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta

import pytest
from django.db import close_old_connections, connections, transaction
from django.utils import timezone

from granular_helpers import create_ready_actor
from modules.annotation import services


def test_recalculation_service_exists():
    assert callable(getattr(services, "recalculate_operating_report", None))


@pytest.fixture
def report(settings):
    from modules.annotation.models import Customer, OperatingWeeklyReport, Project

    user, person = create_ready_actor(settings, suffix="recalc")
    customer = Customer.objects.create(customer_code="RC", customer_name="计算客户")
    project = Project.objects.create(
        project_code="RC",
        project_name="计算项目",
        customer=customer,
        pm=person,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    return OperatingWeeklyReport.objects.create(
        project=project,
        week_start=date(2026, 10, 23),
        checked_quantity="1",
        subsidy="0",
        extra_cost="0",
        deviation="无",
        measures="继续",
        created_by=user,
        first_submitted_at=timezone.now(),
        idempotency_key="rc",
        request_digest="rc",
    )


@pytest.mark.django_db
def test_result_is_persisted_and_repeat_does_not_recompute(report, monkeypatch):
    calls = []

    def calculate(row):
        calls.append(row.pk)
        return {"output_value": "100", "total_cost": "20", "profit": "80", "issues": []}

    monkeypatch.setattr(
        "modules.annotation.use_cases.operations.recalculation.calculate_report", calculate
    )
    assert services.recalculate_operating_report(report.pk, 1) == "SUCCEEDED"
    assert services.recalculate_operating_report(report.pk, 1) == "CURRENT"
    report.refresh_from_db()
    assert report.result["profit"] == "80"
    assert report.calculation_version == 1
    assert report.computed_at is not None
    assert calls == [report.pk]


@pytest.mark.django_db
def test_old_calculation_cannot_overwrite_new_inputs(report, monkeypatch):
    def calculate(row):
        type(row).objects.filter(pk=row.pk).update(desired_version=2, calculation_status="PENDING")
        return {"profit": "old", "issues": []}

    monkeypatch.setattr(
        "modules.annotation.use_cases.operations.recalculation.calculate_report", calculate
    )
    assert services.recalculate_operating_report(report.pk, 1) == "STALE"
    report.refresh_from_db()
    assert report.result == {}
    assert report.calculation_status == "PENDING"


@pytest.mark.django_db
def test_failure_keeps_last_success_and_saved_input(report, monkeypatch):
    type(report).objects.filter(pk=report.pk).update(
        result={"profit": "80"}, calculation_version=1, desired_version=2
    )

    def fail(row):
        raise ValueError("private details must not reach error response")

    monkeypatch.setattr(
        "modules.annotation.use_cases.operations.recalculation.calculate_report", fail
    )
    assert services.recalculate_operating_report(report.pk, 2) == "FAILED"
    report.refresh_from_db()
    assert report.result["profit"] == "80"
    assert report.checked_quantity == "1"
    assert report.error_code == "CALCULATION_FAILED"


@pytest.mark.django_db
def test_publication_failure_exits_running_and_keeps_saved_inputs(report, monkeypatch):
    type(report).objects.filter(pk=report.pk).update(
        result={"profit": "80"}, calculation_version=1, desired_version=2
    )
    timestamp = report.first_submitted_at
    monkeypatch.setattr(
        "modules.annotation.use_cases.operations.recalculation.calculate_report",
        lambda _: {"invalid_date": date(2026, 10, 1)},
    )
    assert services.recalculate_operating_report(report.pk, 2) == "FAILED"
    report.refresh_from_db()
    assert report.calculation_status == "FAILED"
    assert report.error_code == "CALCULATION_FAILED"
    assert report.calculation_version == 1 and report.result == {"profit": "80"}
    assert report.first_submitted_at == timestamp
    assert (report.checked_quantity, report.subsidy, report.extra_cost) == ("1", "0", "0")


@pytest.mark.django_db
def test_source_invalidation_includes_both_overlapping_weeks(
    report, django_capture_on_commit_callbacks, monkeypatch
):
    from modules.annotation.models import OperatingWeeklyReport

    second = OperatingWeeklyReport.objects.create(
        project=report.project,
        week_start=date(2026, 10, 30),
        checked_quantity="1",
        subsidy="0",
        extra_cost="0",
        deviation="无",
        measures="继续",
        created_by=report.created_by,
        first_submitted_at=timezone.now(),
        idempotency_key="rc2",
        request_digest="rc2",
    )
    scheduled = []
    source_projects = []
    monkeypatch.setattr(
        "modules.annotation.use_cases.operations.recalculation.schedule_operating_report_recalculation",
        lambda pk: scheduled.append(pk),
    )
    monkeypatch.setattr(
        "modules.annotation.use_cases.operations.work_items.dispatch_source_operating_work_items",
        lambda pk: source_projects.append(pk),
    )
    with django_capture_on_commit_callbacks(execute=True):
        assert (
            services.invalidate_operating_sources(
                report.project_id, date_from=date(2026, 10, 29), date_to=date(2026, 10, 30)
            )
            == 2
        )
    report.refresh_from_db()
    second.refresh_from_db()
    assert report.desired_version == second.desired_version == 2
    assert scheduled == [report.pk, second.pk]
    assert source_projects == []  # No output source or operating-stage reminder to reconcile.


@pytest.mark.django_db
def test_rolled_back_invalidation_does_not_dispatch(report, django_capture_on_commit_callbacks):
    from django.db import transaction

    with (
        django_capture_on_commit_callbacks(execute=False) as callbacks,
        pytest.raises(ValueError),
        transaction.atomic(),
    ):
        services.invalidate_operating_sources(report.project_id)
        raise ValueError("cancel source update")
    report.refresh_from_db()
    assert report.desired_version == 1
    assert callbacks == []


@pytest.mark.django_db
def test_expired_worker_lease_recovers_with_new_version(report, monkeypatch):
    from modules.annotation.use_cases.operations import recalculation

    type(report).objects.filter(pk=report.pk).update(
        calculation_status="RUNNING",
        calculation_started_at=timezone.now() - timedelta(minutes=10),
    )
    dispatched = []
    monkeypatch.setattr(
        recalculation,
        "schedule_operating_report_recalculation",
        lambda pk: dispatched.append(pk) or True,
    )
    assert services.recover_operating_calculations() == 1
    report.refresh_from_db()
    assert report.calculation_status == "PENDING"
    assert report.desired_version == 2
    assert dispatched == [report.pk]
    assert services.recalculate_operating_report(report.pk, 1) == "STALE"


@pytest.mark.django_db
def test_legacy_detail_recovery_is_bounded_and_preserves_published_snapshot(report):
    from modules.annotation.models import OperatingWeeklyReport
    from modules.annotation.use_cases.operations.recalculation import invalidate_legacy_calculations

    original_timestamp = report.first_submitted_at
    old_result = {"profit": "80", "computed_at": "old-success"}
    OperatingWeeklyReport.objects.filter(pk=report.pk).update(
        calculation_status="SUCCEEDED", calculation_version=1, result=old_result
    )
    second = OperatingWeeklyReport.objects.create(
        project=report.project,
        week_start=report.week_start - timedelta(days=7),
        created_by=report.created_by,
        first_submitted_at=original_timestamp,
        idempotency_key="legacy-recovery-second",
        request_digest="legacy-recovery-second",
        calculation_status="SUCCEEDED",
        calculation_version=1,
        result=old_result,
    )
    assert invalidate_legacy_calculations(limit=1) == 1
    report.refresh_from_db()
    second.refresh_from_db()
    assert report.calculation_status == "PENDING"
    assert report.desired_version == 2
    assert report.calculation_version == 1
    assert report.first_submitted_at == original_timestamp
    assert report.result == old_result
    assert second.calculation_status == "SUCCEEDED"
    assert invalidate_legacy_calculations(limit=1) == 1
    assert invalidate_legacy_calculations(limit=1) == 0


@pytest.mark.django_db
def test_normal_recovery_dispatches_legacy_detail_recalculation_once(report, monkeypatch):
    from modules.annotation.use_cases.operations import recalculation

    type(report).objects.filter(pk=report.pk).update(
        calculation_status="SUCCEEDED", calculation_version=1, result={"profit": "80"}
    )
    scheduled = []
    monkeypatch.setattr(
        recalculation,
        "schedule_operating_report_recalculation",
        lambda pk: scheduled.append(pk) or True,
    )
    assert recalculation.recover_operating_calculations() == 1
    report.refresh_from_db()
    assert report.desired_version == 2
    assert report.calculation_status == "PENDING"
    assert scheduled == [report.pk]
    recalculation.recover_operating_calculations()
    report.refresh_from_db()
    assert report.desired_version == 2


@pytest.mark.django_db
def test_position_attendance_cache_upgrade_does_not_repeat(report):
    from modules.annotation.use_cases.operations.numeric_policy import BASELINE
    from modules.annotation.use_cases.operations.recalculation import invalidate_legacy_calculations

    old = {"calculation_detail": {"metrics": [], "rows": []}}
    type(report).objects.filter(pk=report.pk).update(calculation_status="SUCCEEDED", result=old)
    assert invalidate_legacy_calculations() == 1
    report.refresh_from_db()
    assert report.result == old
    current = {
        "baseline_version": BASELINE,
        "calculation_detail": {"position_attendance": []},
    }
    type(report).objects.filter(pk=report.pk).update(calculation_status="SUCCEEDED", result=current)
    assert invalidate_legacy_calculations() == 0


@pytest.mark.django_db
@pytest.mark.parametrize(
    "old_baseline",
    ["MMOS1.0-WEEKLY-20261023-V1", "MMOS1.0-WEEKLY-20261029-V3", "MMOS1.0-WEEKLY-20261030-V4"],
)
def test_empty_value_formula_upgrade_keeps_human_fields_and_does_not_repeat(report, old_baseline):
    from modules.annotation.use_cases.operations.recalculation import invalidate_legacy_calculations

    old = {
        "baseline_version": old_baseline,
        "calculation_detail": {"position_attendance": []},
    }
    type(report).objects.filter(pk=report.pk).update(result=old, calculation_status="SUCCEEDED")
    original = (report.checked_quantity, report.first_submitted_at, report.version)
    assert invalidate_legacy_calculations() == 1
    report.refresh_from_db()
    assert (report.checked_quantity, report.first_submitted_at, report.version) == original
    assert report.result == old
    assert invalidate_legacy_calculations() == 0


@pytest.mark.django_db
def test_replacement_archives_previous_success_under_report_lock(report, monkeypatch):
    from modules.annotation.models import OperatingReportCalculationSnapshot

    type(report).objects.filter(pk=report.pk).update(
        result={"profit": "80"},
        calculation_version=1,
        desired_version=2,
        computed_at=timezone.now(),
    )
    monkeypatch.setattr(
        "modules.annotation.use_cases.operations.recalculation.calculate_report",
        lambda _: {"profit": "90"},
    )
    assert services.recalculate_operating_report(report.pk, 2) == "SUCCEEDED"
    archived = OperatingReportCalculationSnapshot.objects.get(report=report, calculation_version=1)
    assert archived.result == {"profit": "80"}
    report.refresh_from_db()
    assert report.result == {"profit": "90"}


def _published_snapshot(cutoff):
    from modules.annotation.use_cases.operations.numeric_policy import BASELINE

    return {
        "baseline_version": BASELINE,
        "calculation_detail": {"position_attendance": []},
        "source_snapshot": {"cutoff": cutoff},
        "output_value": "100",
        "total_cost": "40",
        "profit": "60",
        "value_complete": True,
        "cost_complete": True,
        "profit_complete": True,
    }


def _published_report(report, week, cutoff):
    return type(report).objects.create(
        project=report.project,
        week_start=week,
        created_by=report.created_by,
        first_submitted_at=report.first_submitted_at,
        idempotency_key=f"cutoff:{week}",
        request_digest="cutoff",
        calculation_status="SUCCEEDED",
        calculation_version=1,
        result=_published_snapshot(cutoff),
    )


@pytest.mark.django_db
def test_payment_cost_upgrade_selects_only_snapshots_with_payment_inputs(report):
    from modules.annotation.use_cases.operations.dashboard import _entry
    from modules.annotation.use_cases.operations.periods import DateRange
    from modules.annotation.use_cases.operations.recalculation import (
        invalidate_legacy_calculations,
        operating_report_computation,
    )
    from modules.annotation.use_cases.operations.sources import _hash

    affected = _published_report(report, date(2026, 10, 16), "2026-10-22")
    unaffected = _published_report(report, date(2026, 10, 9), "2026-10-15")
    for row, payment_inputs in [
        (affected, ([("2026-10-16", ["10000", "1"], [])], [])),
        (unaffected, ([], [])),
    ]:
        row.result["source_snapshot"].update(
            project_payment_costs=_hash(payment_inputs),
            position_cost_identity=True,
            business_effective_quantities=[],
        )
        row.result["total_cost"] = "10200" if row == affected else "200"
        row.save(update_fields=["result"])

    period = DateRange(affected.week_start, affected.week_start + timedelta(days=6))
    assert _entry(affected, period)["cost_complete"] is False
    pending = operating_report_computation(affected)
    assert pending["calculation_status"] == "PENDING"
    assert pending["total_cost"] is None and pending["profit"] is None
    assert pending["output_value"] == "100"
    assert operating_report_computation(unaffected)["calculation_status"] == "SUCCEEDED"
    assert invalidate_legacy_calculations(limit=1) == 1
    affected.refresh_from_db()
    unaffected.refresh_from_db()
    assert affected.calculation_status == "PENDING"
    assert affected.result["total_cost"] == "10200"
    assert unaffected.calculation_status == "SUCCEEDED"
    assert invalidate_legacy_calculations(limit=1) == 0


@pytest.mark.django_db
@pytest.mark.parametrize(
    "week,cutoff,now,required_cutoff",
    [
        (date(2026, 10, 23), "2026-10-28", datetime(2026, 10, 29, 16, tzinfo=UTC), "2026-10-29"),
        (date(2026, 10, 16), "2026-10-21", datetime(2026, 10, 30, 1, tzinfo=UTC), "2026-10-22"),
        (date(2026, 10, 23), "2026-10-27", datetime(2026, 10, 28, 1, tzinfo=UTC), "2026-10-28"),
    ],
)
def test_cutoff_recovery_catches_up_exact_week_and_dispatches_once(
    report, monkeypatch, django_capture_on_commit_callbacks, week, cutoff, now, required_cutoff
):
    from modules.annotation.tasks import recalculate_operating_report_task
    from modules.annotation.use_cases.operations import dashboard
    from modules.annotation.use_cases.operations.periods import DateRange

    monkeypatch.setattr(timezone, "now", lambda: now)
    original = _published_snapshot(cutoff)
    type(report).objects.filter(pk=report.pk).update(
        week_start=week, calculation_status="SUCCEEDED", calculation_version=1, result=original
    )
    report.refresh_from_db()
    completed = _published_report(report, date(2026, 10, 9), "2026-10-15")
    period = DateRange(week, week + timedelta(days=6))
    assert "stale:business_date" in dashboard._entry(report, period)["issues"]
    dispatched = []
    monkeypatch.setattr(
        recalculate_operating_report_task,
        "delay",
        lambda pk, version: dispatched.append((pk, version)),
    )

    with django_capture_on_commit_callbacks(execute=True):
        assert services.recover_operating_calculations() == 1

    report.refresh_from_db()
    completed.refresh_from_db()
    assert (report.calculation_status, report.desired_version, report.calculation_version) == (
        "PENDING",
        2,
        1,
    )
    assert report.result == original
    assert report.checked_quantity == "1"
    assert completed.calculation_status == "SUCCEEDED" and completed.desired_version == 1
    assert dispatched == [(report.pk, 2)]

    assert services.recalculate_operating_report(report.pk, 2) == "SUCCEEDED"
    report.refresh_from_db()
    assert report.result["source_snapshot"]["cutoff"] == required_cutoff
    assert "stale:business_date" not in dashboard._entry(report, period)["issues"]
    assert services.recover_operating_calculations() == 0
    report.refresh_from_db()
    assert report.desired_version == 2


@pytest.mark.django_db
def test_cutoff_recovery_filters_complete_history_before_batch_limit(report, monkeypatch):
    from modules.annotation.tasks import recalculate_operating_report_task

    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 10, 30, 1, tzinfo=UTC))
    type(report).objects.filter(pk=report.pk).update(
        calculation_status="SUCCEEDED",
        calculation_version=1,
        result=_published_snapshot("2026-10-29"),
    )
    for offset in range(1, 101):
        week = report.week_start - timedelta(weeks=offset)
        _published_report(report, week, (week + timedelta(days=6)).isoformat())
    stale = _published_report(report, date(2024, 1, 5), "2024-01-10")
    monkeypatch.setattr(recalculate_operating_report_task, "delay", lambda *_: None)

    assert services.recover_operating_calculations() == 1
    stale.refresh_from_db()
    assert stale.calculation_status == "PENDING" and stale.desired_version == 2
    assert (
        type(report).objects.filter(calculation_status="SUCCEEDED", desired_version=1).count()
        == 101
    )


@pytest.mark.django_db
def test_cutoff_recovery_advances_bounded_batches_without_reinvalidating_pending(
    report, monkeypatch
):
    from modules.annotation.tasks import recalculate_operating_report_task

    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 10, 30, 1, tzinfo=UTC))
    type(report).objects.filter(pk=report.pk).update(
        calculation_status="SUCCEEDED",
        calculation_version=1,
        result=_published_snapshot("2026-10-28"),
    )
    for offset in range(1, 101):
        week = report.week_start - timedelta(weeks=offset)
        _published_report(report, week, (week + timedelta(days=5)).isoformat())
    monkeypatch.setattr(recalculate_operating_report_task, "delay", lambda *_: None)

    assert services.recover_operating_calculations() == 100
    assert (
        type(report).objects.filter(calculation_status="PENDING", desired_version=2).count() == 100
    )
    assert (
        type(report).objects.filter(calculation_status="SUCCEEDED", desired_version=1).count() == 1
    )
    services.recover_operating_calculations()
    assert (
        type(report).objects.filter(calculation_status="PENDING", desired_version=2).count() == 101
    )
    services.recover_operating_calculations()
    assert not type(report).objects.exclude(desired_version=2).exists()


@pytest.mark.django_db(transaction=True)
def test_cutoff_recovery_skips_locked_report_and_catches_it_on_next_run(report, monkeypatch):
    from modules.annotation.tasks import recalculate_operating_report_task

    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 10, 30, 1, tzinfo=UTC))
    type(report).objects.filter(pk=report.pk).update(
        calculation_status="SUCCEEDED",
        calculation_version=1,
        result=_published_snapshot("2026-10-28"),
    )
    other = _published_report(report, date(2026, 10, 16), "2026-10-21")
    monkeypatch.setattr(recalculate_operating_report_task, "delay", lambda *_: None)

    def recover():
        close_old_connections()
        try:
            return services.recover_operating_calculations()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            type(report).objects.select_for_update().get(pk=report.pk)
            assert pool.submit(recover).result(timeout=10) == 1
            report.refresh_from_db()
            other.refresh_from_db()
            assert report.desired_version == 1 and report.calculation_status == "SUCCEEDED"
            assert other.desired_version == 2 and other.calculation_status == "PENDING"
        services.recover_operating_calculations()
    report.refresh_from_db()
    other.refresh_from_db()
    assert report.desired_version == other.desired_version == 2
    assert report.calculation_status == "PENDING"
