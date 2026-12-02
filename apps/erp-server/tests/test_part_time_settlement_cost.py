"""Independent approved settlement facts and permission-scoped reporting."""

import json
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

import test_finance_approval_records as fixtures
from modules.annotation import services
from modules.annotation.models import Customer, Project
from modules.annotation.use_cases.operations.sources import calculate_report
from modules.integration import services as integration
from modules.integration.models import FinanceApprovalRecord
from test_finance_approval_records import facts, observe, source
from test_project_cost_profit import costs as costs_fixture
from test_project_cost_profit import query

configure = fixtures.configure
config = fixtures.config
actor = fixtures.actor
pytestmark = pytest.mark.django_db


def approved(config, monkeypatch, *, project=None, instance="instance-1", **changes):
    project = (
        project
        or Project.objects.get_or_create(
            project_code="PT-COST",
            defaults={
                "project_name": "Cost",
                "customer": Customer.objects.get_or_create(
                    customer_code="PT-COST", defaults={"customer_name": "Cost"}
                )[0],
            },
        )[0]
    )
    source(
        monkeypatch,
        facts(
            "10000.00",
            project_code=project.project_code,
            project_name=project.project_name,
            attachments=[],
            **changes,
        ),
    )
    job = observe(kind="PROJECT_PAYMENT", instance=instance, event_id=instance)
    integration.process_finance_approval_read_job(job.pk)
    return FinanceApprovalRecord.objects.get(pk=job.record_id)


def test_cost_uses_approved_amount_without_attachments_or_people(config, monkeypatch):
    row = approved(config, monkeypatch, source_completeness={"attachments": False})
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    result = services.part_time_cost_projection([row.pk])[row.pk]
    assert result["amount"] == "10000.00"
    assert result["status"] == "SUCCEEDED"
    assert result["cost_date"] is None
    fixtures.no_money()


@pytest.mark.parametrize(
    "changes",
    [
        {"conclusion": "PENDING", "approved_amount": None},
        {"approved_amount": None},
        {"project_code": "missing"},
    ],
)
def test_pending_or_incomplete_has_no_cost(config, monkeypatch, changes):
    row = approved(config, monkeypatch)
    FinanceApprovalRecord.objects.filter(pk=row.pk).update(**changes)
    if changes.get("project_code"):
        snap = row.approved_snapshot
        snap.update(project_id=None, project_match="UNMATCHED")
        FinanceApprovalRecord.objects.filter(pk=row.pk).update(approved_snapshot=snap)
    elif "approved_amount" in changes and changes.get("conclusion") != "PENDING":
        snap = row.approved_snapshot
        snap["approved_amount"] = None
        snap["completeness"]["amount"] = False
        FinanceApprovalRecord.objects.filter(pk=row.pk).update(approved_snapshot=snap)
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    assert services.part_time_cost_projection([row.pk])[row.pk]["amount"] is None


def test_retry_and_generation_reuse_existing_fact(config, monkeypatch):
    from modules.annotation.models import PartTimeApprovalCost

    row = approved(config, monkeypatch)
    for _ in range(2):
        services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    original = PartTimeApprovalCost.objects.get(record_id=row.pk)
    snap = row.approved_snapshot
    snap["application"]["source_end_time"] = 1793548800000
    FinanceApprovalRecord.objects.filter(pk=row.pk).update(
        approved_snapshot=snap, approved_generation=row.approved_generation + 1
    )
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation + 1)
    fact = PartTimeApprovalCost.objects.get(record_id=row.pk)
    assert fact.pk == original.pk and fact.amount == Decimal("10000")
    assert fact.cost_date == date(2026, 11, 2)
    assert PartTimeApprovalCost.objects.count() == 1


def test_cost_period_never_defaults_to_payment_or_sync_time(config, monkeypatch):
    row = approved(
        config,
        monkeypatch,
        application={"payment_date": "2026-11-30", "source_end_time": 1793548800000},
    )
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    assert services.part_time_cost_projection([row.pk])[row.pk]["cost_date"] == date(2026, 11, 2)


def test_committed_cost_recovered_after_marker_failure(config, monkeypatch):
    from modules.annotation.models import PartTimeApprovalCost
    from modules.annotation.use_cases import part_time_settlement_cost as costs

    row = approved(config, monkeypatch)
    original = costs._complete
    monkeypatch.setattr(
        costs, "_complete", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("marker"))
    )
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    fact = PartTimeApprovalCost.objects.get(record_id=row.pk)
    monkeypatch.setattr(costs, "_complete", original)
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    assert PartTimeApprovalCost.objects.get(record_id=row.pk).pk == fact.pk
    assert services.part_time_cost_projection([row.pk])[row.pk]["status"] == "SUCCEEDED"


def test_changed_amount_records_conflict_without_overwriting(config, monkeypatch):
    row = approved(config, monkeypatch)
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    snap = row.approved_snapshot
    snap["approved_amount"] = "999.00"
    FinanceApprovalRecord.objects.filter(pk=row.pk).update(approved_snapshot=snap)
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    result = services.part_time_cost_projection([row.pk])[row.pk]
    assert result["amount"] == "10000.00" and result["error_code"] == "part_time_cost_conflict"


costs = costs_fixture


def save_without_charges(report):
    report.subsidy = report.extra_cost = ""
    report.result = json.loads(json.dumps(calculate_report(report), default=str))
    report.save(update_fields=["subsidy", "extra_cost", "result"])


def test_report_does_not_add_estimate_and_actual_twice(config, monkeypatch, costs, settings):
    fixtures.configure.__wrapped__(settings)
    row = approved(config, monkeypatch, project=costs[2])
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    result = query(costs)
    assert result["totals"]["cost"]["value"] == "262"
    assert result["approved_settlement"]["value"] == "10000.00"
    assert result["approved_settlement"]["undated_count"] == 1
    custom = query(costs, date_from=date(2026, 10, 16), date_to=date(2026, 10, 22))
    assert custom["totals"]["cost"]["value"] == "262"
    assert custom["approved_settlement"]["value"] is None
    assert custom["approved_settlement"]["complete"] is False


def test_project_without_an_operating_period_has_only_financial_actuals(
    config, monkeypatch, costs, settings
):
    fixtures.configure.__wrapped__(settings)
    project = costs[2]
    row = approved(
        config, monkeypatch, project=project, application={"source_end_time": 1793548800000}
    )
    from modules.annotation.models import (
        OperatingWeeklyReport,
        ProjectOutputFact,
        ProjectOutputSyncJob,
    )

    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    OperatingWeeklyReport.objects.all().delete()
    ProjectOutputFact.objects.all().delete()
    ProjectOutputSyncJob.objects.all().delete()
    project.started_on = project.ended_on = None
    project.save(update_fields=["started_on", "ended_on"])
    result = query(costs)
    assert result["date_from"] is None and result["date_to"] is None
    assert result["totals"]["cost"]["value"] is None
    assert result["approved_settlement"]["value"] == "10000.00"


def test_projection_explicitly_masks_all_payment_metadata():
    from modules.annotation.use_cases.operations.amount_projection import project_cost_projection

    data = {
        "totals": {},
        "components": {},
        "rows": [],
        "row_count": 0,
        "can_view_details": False,
        "approved_settlement": {
            "value": "10000.00",
            "complete": True,
            "confirmed": True,
            "issues": [],
            "permitted": True,
            "currency": "CNY",
            "record_count": 1,
            "undated_count": 1,
            "undated_amount": "10000.00",
            "subtotal": "0.00",
            "period_complete": False,
        },
    }
    masked = project_cost_projection(data, {"value": True, "cost": False, "profit": True})[
        "approved_settlement"
    ]
    assert masked["value"] is None and masked["currency"] is None
    assert masked["record_count"] == masked["undated_count"] == 0
    assert masked["undated_amount"] is None and masked["subtotal"] is None


def test_source_commit_queues_cost_independent_of_manifest(
    config, monkeypatch, django_capture_on_commit_callbacks
):
    queued = []
    monkeypatch.setattr(
        services,
        "queue_part_time_approval_cost",
        lambda record_id, **kw: queued.append((record_id, kw["generation"])),
    )
    with django_capture_on_commit_callbacks(execute=True):
        row = approved(config, monkeypatch, source_completeness={"attachments": False})
    assert (row.pk, row.approved_generation) in queued


def test_recovery_adopts_existing_fact_without_status(config, monkeypatch):
    from modules.annotation.models import PartTimeApprovalCost, PartTimeApprovalCostProcessing

    row = approved(config, monkeypatch)
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    fact = PartTimeApprovalCost.objects.get(record_id=row.pk)
    PartTimeApprovalCostProcessing.objects.all().delete()
    queued = []
    from modules.annotation.use_cases import part_time_settlement_cost as costs

    monkeypatch.setattr(
        costs,
        "queue_part_time_approval_cost",
        lambda record_id, **kw: queued.append((record_id, kw)),
    )
    assert services.recover_part_time_approval_costs() == 1
    for record_id, kwargs in queued:
        services.ensure_part_time_approval_cost(record_id, **kwargs)
    assert PartTimeApprovalCost.objects.get(record_id=row.pk).pk == fact.pk
    assert PartTimeApprovalCostProcessing.objects.get(record_id=row.pk).state == "SUCCEEDED"
    assert services.recover_part_time_approval_costs() == 0


@pytest.mark.django_db(transaction=True)
def test_concurrent_consumers_save_once(config, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections

    from modules.annotation.models import PartTimeApprovalCost

    monkeypatch.setattr(services, "queue_part_time_approval_cost", lambda *a, **kw: None)
    row = approved(config, monkeypatch)
    barrier = Barrier(2)

    def consume():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(consume) for _ in range(2)]
        for result in results:
            result.result(timeout=20)
    assert PartTimeApprovalCost.objects.filter(record_id=row.pk).count() == 1
    assert services.part_time_cost_projection([row.pk])[row.pk]["status"] == "SUCCEEDED"


def test_fact_failure_does_not_fail_source_or_create_money(config, monkeypatch):
    from modules.annotation.use_cases import part_time_settlement_cost as costs

    row = approved(config, monkeypatch)
    monkeypatch.setattr(
        costs, "_save_fact", lambda *args: (_ for _ in ()).throw(RuntimeError("sensitive"))
    )
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    result = services.part_time_cost_projection([row.pk])[row.pk]
    assert result["status"] == "FAILED" and result["error_code"] == "part_time_cost_unavailable"
    row.refresh_from_db()
    assert row.read_status == "READ" and row.conclusion == "APPROVED"
    fixtures.no_money()


def test_finance_cost_status_projects_saved_fact(config, actor, monkeypatch):
    row = approved(config, monkeypatch)
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    result = integration.finance_approval_detail(actor, row.pk)
    assert result["cost_status"] == "SUCCEEDED"


def test_finance_cost_status_tracks_new_generation_while_keeping_the_settled_amount(
    config, actor, monkeypatch
):
    row = approved(config, monkeypatch)
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    generation = row.approved_generation + 1
    FinanceApprovalRecord.objects.filter(pk=row.pk).update(approved_generation=generation)
    assert integration.finance_approval_detail(actor, row.pk)["cost_status"] == "PENDING"
    services.queue_part_time_approval_cost(row.pk, generation=generation)
    pending = services.part_time_cost_projection([row.pk])[row.pk]
    assert pending["status"] == "PENDING" and pending["amount"] == "10000.00"
    services.ensure_part_time_approval_cost(row.pk, generation=generation)
    assert integration.finance_approval_detail(actor, row.pk)["cost_status"] == "SUCCEEDED"


@pytest.mark.parametrize("approved_generation", [0, 1])
def test_unprocessed_approved_amount_is_not_a_reported_zero(
    config, monkeypatch, costs, settings, approved_generation
):
    fixtures.configure.__wrapped__(settings)
    row = approved(config, monkeypatch)
    FinanceApprovalRecord.objects.filter(pk=row.pk).update(
        project=costs[2], approved_generation=approved_generation
    )
    result = query(costs)["approved_settlement"]
    assert result["value"] is None and result["complete"] is False
    assert result["pending_count"] == 1


def test_stale_configuration_keeps_existing_cost_and_diagnostic(config, monkeypatch):
    row = approved(config, monkeypatch)
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    config.version += 1
    config.save()
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    result = services.part_time_cost_projection([row.pk])[row.pk]
    assert result["amount"] == "10000.00"
    assert result["status"] == "FAILED" and result["error_code"] == "part_time_source_stale"


def test_approval_date_controls_custom_period(config, monkeypatch, costs, settings):
    fixtures.configure.__wrapped__(settings)
    row = approved(
        config, monkeypatch, project=costs[2], application={"source_end_time": 1793548800000}
    )

    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    included = query(costs, date_from=date(2026, 11, 2), date_to=date(2026, 11, 2))[
        "approved_settlement"
    ]
    excluded = query(costs, date_from=date(2026, 10, 16), date_to=date(2026, 10, 22))[
        "approved_settlement"
    ]
    assert included["value"] == "10000.00" and included["complete"] is True
    assert excluded["value"] == "0.00" and excluded["record_count"] == 0


def test_processing_retry_cost_with_incomplete_manifest(
    config, actor, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation.models import PartTimeApprovalCostProcessing

    row = approved(config, monkeypatch, source_completeness={"attachments": False})
    PartTimeApprovalCostProcessing.objects.create(
        record_id=row.pk,
        generation=row.approved_generation,
        state="FAILED",
        attempts=4,
        error_code="part_time_cost_unavailable",
    )
    queued = []
    monkeypatch.setattr(
        services,
        "queue_part_time_approval_cost",
        lambda record_id, **kw: queued.append((record_id, kw)),
    )
    with django_capture_on_commit_callbacks(execute=True):
        integration.retry_part_time_processing(actor, row.pk, version=row.version)
    marker = PartTimeApprovalCostProcessing.objects.get(record_id=row.pk)
    assert marker.attempts == 0 and marker.state == "PENDING"
    assert queued == [(row.pk, {"generation": row.approved_generation})]
    from modules.integration.models import PartTimeAttachmentArchive

    assert not PartTimeAttachmentArchive.objects.exists()
    row.refresh_from_db()
    assert (
        row.approved_amount == Decimal("10000") and row.source_completeness["attachments"] is False
    )


def test_pm_requires_independent_settlement_permission(config, monkeypatch, costs, settings):
    from granular_helpers import activate_granular_permissions, grant_operation

    fixtures.configure.__wrapped__(settings)
    row = approved(config, monkeypatch, project=costs[2])
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["test-tenant", fixtures.TENANT]
    actor, person = costs[:2]
    actor.is_superuser = False
    actor.save()
    activate_granular_permissions()
    for code in ["view_project", "view_operating_reports", "view_operating_cost"]:
        grant_operation(person, "annotation." + code, "self")
    result = query(costs)
    assert result["totals"]["cost"]["value"] == "262"
    assert result["approved_settlement"]["permitted"] is False
    assert result["approved_settlement"]["value"] is None
    assert result["approved_settlement"]["record_count"] == 0
    assert result["approved_settlement"]["pending_count"] == 0
    grant_operation(person, "annotation.view_part_time_settlements_all", "all")
    result = query(costs)
    assert result["approved_settlement"]["value"] == "10000.00"
    assert result["totals"]["cost"]["value"] == "262"


def test_module_all_never_grants_project_report_access(config, monkeypatch):
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    from django.core.exceptions import PermissionDenied
    from django.http import Http404
    from ninja.errors import HttpError

    row = approved(config, monkeypatch)
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    actor = get_user_model().objects.create_user(username="hr-cost-module")
    actor.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="view_part_time_settlements_all"
        )
    )
    from modules.annotation.use_cases.operations.approved_settlement import (
        approved_settlement_projection,
    )

    assert approved_settlement_projection(actor, row.project)["value"] == "10000.00"
    with pytest.raises((Http404, HttpError, PermissionDenied)):
        services.project_cost_profit(actor, row.project_id)


def test_known_zero_amount_is_a_real_cost_fact(config, monkeypatch):
    row = approved(config, monkeypatch, approved_amount=Decimal("0.00"))
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    result = services.part_time_cost_projection([row.pk])[row.pk]
    assert result["amount"] == "0.00" and result["status"] == "SUCCEEDED"


@pytest.mark.parametrize("stamp,pending", [(1793548800000, 0), (1792152000000, 1), (None, 1)])
def test_pending_approval_gap_uses_requested_period(
    config, monkeypatch, costs, settings, stamp, pending
):
    fixtures.configure.__wrapped__(settings)
    row = approved(config, monkeypatch, application={"source_end_time": stamp})
    FinanceApprovalRecord.objects.filter(pk=row.pk).update(project=costs[2])
    result = query(costs, date_from=date(2026, 10, 16), date_to=date(2026, 10, 22))[
        "approved_settlement"
    ]
    assert result["pending_count"] == pending
    assert result["complete"] is (not pending)
    assert result["value"] == (None if pending else "0.00")


def test_queue_claim_and_consumer_failure_budget(
    config, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation.models import PartTimeApprovalCostProcessing
    from modules.annotation.tasks import ensure_part_time_approval_cost_task
    from modules.annotation.use_cases import part_time_settlement_cost as costs

    row = approved(config, monkeypatch)
    deliveries = []
    monkeypatch.setattr(
        ensure_part_time_approval_cost_task, "delay", lambda *a, **kw: deliveries.append((a, kw))
    )
    calls = []

    def fail(*args):
        calls.append(args)
        raise RuntimeError("persistent")

    monkeypatch.setattr(costs, "_save_fact", fail)
    with django_capture_on_commit_callbacks(execute=True):
        for _ in range(8):
            services.recover_part_time_approval_costs()
            services.queue_part_time_approval_cost(row.pk, generation=row.approved_generation)
    assert len(deliveries) == 1
    # Simulate duplicate messages already in the broker as well as fresh callbacks.
    for _ in range(12):
        services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    assert len(calls) == 4
    marker = PartTimeApprovalCostProcessing.objects.get(record_id=row.pk)
    assert marker.attempts == 4 and marker.state == "FAILED"
    for _ in range(3):
        services.recover_part_time_approval_costs()
        services.queue_part_time_approval_cost(row.pk, generation=row.approved_generation)
    assert len(deliveries) == 1
    services.reset_part_time_cost_failures(row.pk)
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    assert len(calls) == 5
    FinanceApprovalRecord.objects.filter(pk=row.pk).update(
        approved_generation=row.approved_generation + 1
    )
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation + 1)
    assert len(calls) == 6


def test_expired_queue_claim_is_recovered_once(
    config, monkeypatch, django_capture_on_commit_callbacks
):
    from datetime import timedelta

    from django.utils import timezone

    from modules.annotation.models import PartTimeApprovalCostProcessing
    from modules.annotation.tasks import ensure_part_time_approval_cost_task

    row = approved(config, monkeypatch)
    deliveries = []
    monkeypatch.setattr(
        ensure_part_time_approval_cost_task, "delay", lambda *a, **kw: deliveries.append((a, kw))
    )
    with django_capture_on_commit_callbacks(execute=True):
        services.queue_part_time_approval_cost(row.pk, generation=row.approved_generation)
    PartTimeApprovalCostProcessing.objects.filter(record_id=row.pk).update(
        lease_until=timezone.now() - timedelta(seconds=1)
    )
    with django_capture_on_commit_callbacks(execute=True):
        for _ in range(3):
            services.recover_part_time_approval_costs()
    assert len(deliveries) == 2
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    assert services.part_time_cost_projection([row.pk])[row.pk]["amount"] == "10000.00"


def test_last_attempt_committed_fact_repairs_marker_without_fresh_work(config, monkeypatch):
    from modules.annotation.models import PartTimeApprovalCost, PartTimeApprovalCostProcessing
    from modules.annotation.use_cases import part_time_settlement_cost as costs

    row = approved(config, monkeypatch)
    PartTimeApprovalCostProcessing.objects.create(
        record_id=row.pk, generation=row.approved_generation, attempts=3, state="FAILED"
    )
    complete = costs._complete
    monkeypatch.setattr(
        costs, "_complete", lambda *args: (_ for _ in ()).throw(RuntimeError("interrupted"))
    )
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    fact = PartTimeApprovalCost.objects.get(record_id=row.pk)
    assert PartTimeApprovalCostProcessing.objects.get(record_id=row.pk).attempts == 4
    monkeypatch.setattr(costs, "_complete", complete)
    monkeypatch.setattr(costs, "_save_fact", lambda *args: pytest.fail("exhausted fresh work"))
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    assert PartTimeApprovalCost.objects.get(record_id=row.pk).pk == fact.pk
    assert PartTimeApprovalCostProcessing.objects.get(record_id=row.pk).state == "SUCCEEDED"


def test_expired_last_processing_claim_without_fact_is_failed(config, monkeypatch):
    from datetime import timedelta
    from uuid import uuid4

    from django.utils import timezone

    from modules.annotation.models import PartTimeApprovalCostProcessing

    row = approved(config, monkeypatch)
    marker = PartTimeApprovalCostProcessing.objects.create(
        record_id=row.pk,
        generation=row.approved_generation,
        state="PROCESSING",
        attempts=4,
        lease=uuid4(),
        lease_until=timezone.now() - timedelta(seconds=1),
    )
    services.recover_part_time_approval_costs()
    marker.refresh_from_db()
    assert marker.state == "FAILED" and marker.attempts == 4
    assert marker.error_code == "part_time_cost_exhausted"


@pytest.mark.parametrize("resume", ["explicit_retry", "new_generation"])
def test_exhausted_cost_can_resume_and_save_real_fact(config, monkeypatch, resume):
    from modules.annotation.models import PartTimeApprovalCost, PartTimeApprovalCostProcessing
    from modules.annotation.use_cases import part_time_settlement_cost as costs

    row = approved(config, monkeypatch)
    save = costs._save_fact
    monkeypatch.setattr(
        costs, "_save_fact", lambda *a: (_ for _ in ()).throw(RuntimeError("persistent"))
    )
    for _ in range(7):
        services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    assert PartTimeApprovalCostProcessing.objects.get(record_id=row.pk).attempts == 4
    assert not PartTimeApprovalCost.objects.exists()
    monkeypatch.setattr(costs, "_save_fact", save)
    if resume == "explicit_retry":
        services.reset_part_time_cost_failures(row.pk)
    else:
        row.approved_generation += 1
        FinanceApprovalRecord.objects.filter(pk=row.pk).update(
            approved_generation=row.approved_generation
        )
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    assert PartTimeApprovalCost.objects.get(record_id=row.pk).amount == Decimal("10000")
    assert PartTimeApprovalCostProcessing.objects.get(record_id=row.pk).state == "SUCCEEDED"


@pytest.mark.parametrize("existing_date", [None, date(2026, 11, 1)])
def test_exhausted_older_fact_adoption_completes_current_date_before_success(
    config, monkeypatch, django_capture_on_commit_callbacks, existing_date
):
    from modules.annotation.models import PartTimeApprovalCost, PartTimeApprovalCostProcessing
    from modules.annotation.tasks import ensure_part_time_approval_cost_task
    from modules.annotation.use_cases import part_time_settlement_cost as costs

    row = approved(config, monkeypatch)
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    fact = PartTimeApprovalCost.objects.get(record_id=row.pk)
    assert fact.cost_date is None
    if existing_date:
        PartTimeApprovalCost.objects.filter(pk=fact.pk).update(cost_date=existing_date)
    snapshot = row.approved_snapshot
    snapshot["application"]["source_end_time"] = 1793548800000
    generation = row.approved_generation + 1
    FinanceApprovalRecord.objects.filter(pk=row.pk).update(
        approved_generation=generation, approved_snapshot=snapshot
    )
    calls = []

    def fail_before_save(*args):
        calls.append(args)
        raise RuntimeError("transient-before-save")

    monkeypatch.setattr(costs, "_save_fact", fail_before_save)
    for _ in range(4):
        services.ensure_part_time_approval_cost(row.pk, generation=generation)
    marker = PartTimeApprovalCostProcessing.objects.get(record_id=row.pk)
    assert marker.attempts == 4 and marker.state == "FAILED"
    fact.refresh_from_db()
    assert fact.cost_date == existing_date
    monkeypatch.setattr(
        ensure_part_time_approval_cost_task,
        "delay",
        lambda record_id, **kwargs: services.ensure_part_time_approval_cost(record_id, **kwargs),
    )
    with django_capture_on_commit_callbacks(execute=True):
        services.recover_part_time_approval_costs()
    fact.refresh_from_db()
    marker.refresh_from_db()
    assert len(calls) == 4  # adoption cannot re-enter exhausted fresh monetary work
    assert PartTimeApprovalCost.objects.get(record_id=row.pk).pk == fact.pk
    assert PartTimeApprovalCost.objects.count() == 1 and fact.amount == Decimal("10000")
    if existing_date is None:
        assert fact.cost_date == date(2026, 11, 2)
        assert marker.state == "SUCCEEDED" and marker.generation == generation
    else:
        assert fact.cost_date == existing_date
        assert marker.state == "FAILED" and marker.error_code == "part_time_cost_conflict"


def test_approval_is_counted_once_only_in_finance_across_three_external_output_rows(
    config, costs, monkeypatch, settings
):
    from modules.annotation.models import ProjectOutputFact
    from modules.annotation.use_cases.operations.source_reads import ReportSourceReads

    fixtures.configure.__wrapped__(settings)
    project, report = costs[2], costs[4]
    fact = ProjectOutputFact.objects.get(project=project, source_record_key="out")
    fact.raw_fields = {"外部人员类型": "兼职"}
    fact.save(update_fields=["raw_fields"])
    for key, work in [("external-trial", "试标"), ("second-part-time", "兼职")]:
        fact.pk, fact.source_record_key, fact.business_key, fact.work_type = None, key, key, work
        fact.save()
    save_without_charges(report)
    fingerprint = report.result["input_fingerprint"]
    assert report.result["total_cost"] == "200"
    day = report.week_start + timedelta(days=1)
    stamp = int(datetime.combine(day, time(8), ZoneInfo("Asia/Shanghai")).timestamp() * 1000)
    for instance, bound_project, amount in [("ours", project, "10000"), ("other", None, "8000")]:
        row = approved(
            config,
            monkeypatch,
            project=bound_project,
            instance=instance,
            approved_amount=Decimal(amount),
            application={"source_end_time": stamp, "reason": "设备款"},
        )
        services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)

    report.refresh_from_db()
    assert report.calculation_status == "SUCCEEDED"
    direct = calculate_report(report, include_cost_detail=True, include_calculation_rows=True)
    batched = calculate_report(report, source_reads=ReportSourceReads([report]))
    assert direct["input_fingerprint"] == batched["input_fingerprint"] == fingerprint
    for result in [direct, batched]:
        assert result["details"]["external_cost"]["value"] == "0"
        assert result["total_cost"] == "200"
        assert result["profit"] == "-40" and result["profit_margin"] == "-0.25"
        assert result["daily"][0]["cost"] == "200"
        assert result["daily"][1]["cost"] == "0"
        metrics = {item["key"]: item for item in result["calculation_detail"]["metrics"]}
        assert metrics["cost"]["value"] == metrics["cost"]["subtotal"] == "200"
        assert metrics["external_cost"]["value"] == metrics["external_cost"]["subtotal"] == "0"
    external = [r for r in direct["cost_detail"]["rows"] if r["source_kind"] == "external"]
    assert len(external) == 3
    assert all(r["amount"] is None and r["cost_unit_price"] is None for r in external)
    assert direct["cost_detail"]["daily"][1]["components"]["external_cost"]["value"] == "0"
    result = query(
        costs, date_from=report.week_start, date_to=report.week_start + timedelta(days=6)
    )
    assert result["totals"]["cost"]["value"] == "200"
    assert result["approved_settlement"]["value"] == "10000.00"
    assert result["approved_settlement"]["record_count"] == 1
    fixtures.no_money()


def test_approval_only_week_has_no_operating_obligation_or_period_extension(
    config, costs, monkeypatch, settings
):
    from modules.annotation.models import ProjectOutputConfiguration, ProjectWorkItem
    from modules.annotation.use_cases.operations.project_costs import _range
    from modules.annotation.use_cases.operations.week_scope import project_week_scope
    from modules.annotation.use_cases.operations.work_items import (
        ensure_operating_source_work_items,
    )

    fixtures.configure.__wrapped__(settings)
    project = costs[2]
    ProjectOutputConfiguration.objects.filter(project=project).delete()
    week = date(2026, 10, 30)
    before = query(costs, date_from=week, date_to=week + timedelta(days=6))
    row = approved(
        config, monkeypatch, project=project, application={"source_end_time": 1793548800000}
    )
    assert not project_week_scope(project, week).reconciliation_required
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    assert not project_week_scope(project, week).required
    assert _range(project, None, None).end == project.ended_on
    assert ensure_operating_source_work_items(project.pk) == 0
    assert not ProjectWorkItem.objects.filter(
        project=project, evidence__week_start=str(week)
    ).exists()
    result = query(costs, date_from=week, date_to=week + timedelta(days=6))
    assert result["totals"] == before["totals"]
    assert result["components"] == before["components"]
    assert result["approved_settlement"]["value"] == "10000.00"


def test_operating_cost_stays_232_from_pending_through_collection(
    config, costs, monkeypatch, settings
):
    from modules.annotation.use_cases.operations.dashboard import summary
    from modules.annotation.use_cases.operations.unsubmitted import operating_week_preview

    fixtures.configure.__wrapped__(settings)
    actor, _, project, _, report = costs
    save_without_charges(report)
    start, end = report.week_start, report.week_start + timedelta(days=6)
    assert report.result["total_cost"] == "232"
    row = approved(
        config, monkeypatch, project=project, application={"source_end_time": 1792152000000}
    )
    services.queue_part_time_approval_cost(row.pk, generation=row.approved_generation)
    for pending in [True, False]:
        if not pending:
            services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
        report.refresh_from_db()
        assert report.calculation_status == "SUCCEEDED"
        result = query(costs, date_from=start, date_to=end)
        settlement = result["approved_settlement"]
        assert settlement["pending_count"] == int(pending)
        assert settlement["value"] == (None if pending else "10000.00")
        assert settlement["complete"] is not pending
        assert result["components"]["external_cost"]["value"] == "32"
        assert result["totals"]["cost"]["value"] == "232"
        assert result["totals"]["profit"]["value"] == "-72"
        assert result["totals"]["margin"]["value"] == "-0.45"
        dashboard = summary(
            actor, kind="custom", selected_date=start, custom_end=end, project_ids=str(project.pk)
        )
        assert dashboard["totals"] == {
            key: {**metric, "scope_label": "完整合计", "permission_scope": "FULL"}
            for key, metric in result["totals"].items()
        }
    report.delete()
    preview = operating_week_preview(actor, project.pk, start)
    assert preview["confirmation_status"] == "UNSUBMITTED"
    assert preview["total_cost"] == "232" and preview["profit"] == "-72"
    assert preview["profit_margin"] == "-0.45"
    assert query(costs, date_from=start, date_to=start)["totals"]["cost"]["value"] == "232"


@pytest.mark.parametrize("change", ["currency", "undated", "stale", "pending"])
def test_financial_gaps_and_non_cny_approval_never_block_operating_cost(
    config, costs, monkeypatch, settings, change
):
    fixtures.configure.__wrapped__(settings)
    report = costs[4]
    stamp = int(
        datetime.combine(report.week_start, time(8), ZoneInfo("Asia/Shanghai")).timestamp() * 1000
    )
    row = approved(
        config,
        monkeypatch,
        project=costs[2],
        currency="USD" if change == "currency" else "CNY",
        application={} if change == "undated" else {"source_end_time": stamp},
    )
    if change != "pending":
        services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    if change == "stale":
        FinanceApprovalRecord.objects.filter(pk=row.pk).update(
            approved_generation=row.approved_generation + 1
        )
    report.refresh_from_db()
    result = calculate_report(report)
    assert result["total_cost"] == "262"
    assert result["details"]["external_cost"]["value"] == "32"
    assert not any("approval_cost" in code for code in (*result["issues"], *result["warnings"]))
    financial = query(
        costs, date_from=report.week_start, date_to=report.week_start + timedelta(days=6)
    )["approved_settlement"]
    if change == "currency":
        assert financial["value"] == "10000.00" and financial["currency"] == "USD"
    elif change == "undated":
        assert financial["value"] is None and financial["undated_count"] == 1
    else:
        assert financial["value"] is None and financial["pending_count"] == 1


def test_historical_payment_only_work_item_retires_without_output_deletion_proof(costs):
    from modules.annotation.models import ProjectWorkItem
    from modules.annotation.use_cases.operations.work_items import (
        reconcile_source_work_item_absence,
    )

    project = costs[2]
    week = date(2026, 10, 30)
    item = ProjectWorkItem.objects.create(
        project=project,
        assignee=project.pm,
        kind="OPERATING_RECONCILE",
        source_key=f"operating:{project.pk}:{week}",
        evidence={"week_start": str(week), "source": "PROJECT_PAYMENT", "source_fact": None},
    )
    assert reconcile_source_work_item_absence(project.pk) == 1
    item.refresh_from_db()
    assert item.status == "DONE" and item.evidence["resolution"] == "NO_LONGER_APPLICABLE"


@pytest.mark.parametrize("expected_source", ["OUTPUT_FACT", "OUTPUT_SYNC"])
def test_historical_payment_work_item_follows_current_operating_evidence(costs, expected_source):
    from modules.annotation.models import ProjectOutputFact, ProjectOutputSyncJob, ProjectWorkItem
    from modules.annotation.use_cases.operations.work_items import source_operating_work_items

    project, report = costs[2], costs[4]
    week = report.week_start
    report.delete()
    item = ProjectWorkItem.objects.create(
        project=project,
        assignee=project.pm,
        kind="OPERATING_RECONCILE",
        source_key=f"operating:{project.pk}:{week}",
        evidence={
            "week_start": str(week),
            "source": "PROJECT_PAYMENT",
            "source_fact": None,
            "weekly_reminder": True,
        },
    )
    if expected_source == "OUTPUT_SYNC":
        ProjectOutputFact.objects.filter(project=project).delete()
        ProjectOutputSyncJob.objects.filter(project=project).update(status="FAILED")
    source_operating_work_items(project.pk)
    item.refresh_from_db()
    assert item.status == "OPEN" and item.evidence["source"] == expected_source
    if expected_source == "OUTPUT_FACT":
        assert item.evidence["source_fact"]["id"]
    else:
        assert item.evidence["reconciliation_only"]
        assert any(i["code"] == "incomplete:latest_output_sync" for i in item.evidence["issues"])
