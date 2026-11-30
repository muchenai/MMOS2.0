from datetime import date
from uuid import NAMESPACE_URL, uuid4, uuid5

import pytest
from django.core.exceptions import PermissionDenied

from modules.payroll.tests.test_position_cost_mapping import admin as admin

pytest_plugins = [
    "tests.test_operating_sources_db",
    "tests.test_operating_recalculation",
]
pytestmark = pytest.mark.django_db


def test_authorized_identity_retry_resets_failed_targets_without_reversion(
    admin, report, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation.models import PositionCostRecalculation, PositionCostRecalculationTarget
    from modules.iam.models import User
    from modules.payroll import services
    from modules.payroll.models import PositionCostMappingRequest

    digest, cutover_id = "a" * 64, uuid4()
    PositionCostMappingRequest.objects.create(digest=digest, status="FINALIZED")
    report.calculation_status = "FAILED"
    report.save(update_fields=["calculation_status"])
    jobs = []
    for kind, identity, jobid in [
        ("MAPPING", digest, uuid5(NAMESPACE_URL, "mmos:position-cost-mapping:" + digest)),
        (
            "CUTOVER",
            str(cutover_id),
            uuid5(NAMESPACE_URL, "mmos:position-cost-cutover:" + str(cutover_id)),
        ),
    ]:
        job = PositionCostRecalculation.objects.create(
            change_id=jobid,
            kind=kind,
            scope_digest="b" * 64,
            status="FAILED",
            summary={"done": True},
        )
        PositionCostRecalculationTarget.objects.create(
            job=job,
            project=report.project,
            week_start=report.week_start,
            report=report,
            desired_version=report.desired_version,
            work_item_reconciled=True,
        )
        if kind == "MAPPING":
            PositionCostRecalculationTarget.objects.create(
                job=job,
                project=report.project,
                week_start=date(2026, 10, 16),
                work_item_reconciled=False,
                reconciliation_attempts=3,
            )
        jobs.append((job, kind, identity))
    denied = User.objects.create_user(username="retry-identity-denied")
    with pytest.raises(PermissionDenied):
        services.retry_position_cost_identity_job(actor=denied, kind="MAPPING", identity=digest)
    dispatched = []
    monkeypatch.setattr(
        "modules.annotation.use_cases.operations.recalculation.schedule_operating_report_recalculation",
        lambda pk: dispatched.append(pk),
    )
    with django_capture_on_commit_callbacks(execute=True):
        for _, kind, identity in jobs:
            services.retry_position_cost_identity_job(actor=admin, kind=kind, identity=identity)
    report.refresh_from_db()
    assert report.desired_version == 1 and report.calculation_status == "PENDING"
    assert dispatched
    for job, _, _ in jobs:
        job.refresh_from_db()
        assert job.generation == 2 and job.status == "PENDING"
    assert jobs[0][0].targets.get(report__isnull=True).reconciliation_attempts == 0


def test_old_mapping_failure_cannot_consume_new_generation(admin):
    from modules.payroll import services
    from modules.payroll.models import PositionCostMappingRequest

    intent = PositionCostMappingRequest.objects.create(digest="c" * 64, status="FAILED", attempts=3)
    services.retry_position_cost_mapping_finalization(actor=admin, mapping_digest=intent.digest)
    intent.refresh_from_db()
    assert intent.generation == 2 and intent.attempts == 0
    services.record_position_cost_mapping_failure(mapping_digest=intent.digest, generation=1)
    intent.refresh_from_db()
    assert intent.generation == 2 and intent.attempts == 0 and intent.status == "PENDING"


def test_failed_cost_change_reconciles_after_newer_current_publication(data, report):
    from modules.annotation import services as annotation
    from modules.annotation.models import PositionCostRecalculation, PositionCostRecalculationTarget
    from modules.payroll.models import PositionCostBatchRequest, PositionCostChange

    actor, company, _, _ = data
    request = PositionCostBatchRequest.objects.create(actor=actor, key=uuid4(), payload_digest="x")
    change = PositionCostChange.objects.create(
        actor=actor,
        company=company,
        position=report.project.pm.position,
        request=request,
        commands=[],
        before=[],
        after=[],
        intervals=[],
        before_version="a",
        after_version="b",
        recalculation_status="FAILED",
    )
    job = PositionCostRecalculation.objects.create(
        change_id=change.pk, kind="COST_CHANGE", scope_digest="d" * 64, status="FAILED"
    )
    PositionCostRecalculationTarget.objects.create(
        job=job,
        project=report.project,
        week_start=report.week_start,
        report=report,
        desired_version=1,
        work_item_reconciled=True,
    )
    report.desired_version = report.calculation_version = 2
    report.calculation_status = "SUCCEEDED"
    report.save(update_fields=["desired_version", "calculation_version", "calculation_status"])
    annotation.recover_position_cost_recalculations(limit=1)
    change.refresh_from_db()
    assert change.recalculation_status == "SUCCEEDED"


def test_unfinalized_receipt_not_starved_by_older_pending(data, monkeypatch):
    from modules.annotation import services as annotation
    from modules.annotation.models import PositionCostRecalculation
    from modules.payroll.models import PositionCostBatchRequest, PositionCostChange

    actor, company, project, _ = data
    position = project.pm.position
    position.company = company
    position.save(update_fields=["company"])
    changes = []
    for _ in range(2):
        request = PositionCostBatchRequest.objects.create(
            actor=actor, key=uuid4(), payload_digest="x"
        )
        changes.append(
            PositionCostChange.objects.create(
                actor=actor,
                company=company,
                position=position,
                request=request,
                commands=[],
                before=[],
                after=[],
                intervals=[{"start": "2026-10-01", "end": None}],
                before_version="a",
                after_version="b",
            )
        )
    PositionCostRecalculation.objects.create(
        change_id=changes[0].pk, kind="COST_CHANGE", scope_digest="e" * 64, status="PENDING"
    )
    monkeypatch.setattr(
        "modules.annotation.use_cases.operations.position_cost_impact._position_cost_targets",
        lambda **kw: (set(), 0),
    )
    annotation.recover_position_cost_recalculations(limit=1)
    assert PositionCostRecalculation.objects.filter(change_id=changes[1].pk).exists()
