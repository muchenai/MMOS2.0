"""Approved source archives survive retries; discovery is resumable and scoped."""

import pytest

import test_finance_approval_records as record_fixtures
from modules.integration import services
from modules.integration.models import FinanceApprovalRecord
from test_finance_approval_records import facts, observe, source

actor = record_fixtures.actor
config = record_fixtures.config
configure = record_fixtures.configure

pytestmark = pytest.mark.django_db


def test_approved_source_is_frozen_across_retry(config, actor, monkeypatch):
    source(monkeypatch, facts("1200.00"))
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    record = FinanceApprovalRecord.objects.get(pk=job.record_id)
    archived = services.part_time_source_snapshot(record.pk, generation=record.approved_generation)
    source(monkeypatch, facts("9999.00", attachments=[]))
    retry = services.retry_finance_approval_read(
        actor, record.pk, {"version": record.version, "idempotency_key": "retry"}
    )
    services.process_finance_approval_read_job(retry["id"])
    record.refresh_from_db()
    assert record.approved_amount == 1200
    assert record.attachments[0]["source_reference"] == "opaque-file-token"
    assert (
        services.part_time_source_snapshot(record.pk, generation=archived["generation"])["digest"]
        == archived["digest"]
    )


def test_changed_attachment_reference_reports_discrepancy_without_replacing_archive(
    config, actor, monkeypatch
):
    source(monkeypatch, facts())
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    record = FinanceApprovalRecord.objects.get(pk=job.record_id)
    source(
        monkeypatch,
        facts(
            attachments=[
                {
                    "name": "原发票.pdf",
                    "source_reference": "replacement-file-token",
                    "source_field_id": "invoice-widget",
                }
            ]
        ),
    )
    retry = services.retry_finance_approval_read(
        actor, record.pk, {"version": record.version, "idempotency_key": "changed-attachment"}
    )
    services.process_finance_approval_read_job(retry["id"])
    record.refresh_from_db()
    failed = record.read_jobs.get(pk=retry["id"])
    assert failed.state == "FAILED"
    assert failed.error_code == "part_time_attachment_changed"
    assert record.approved_amount == 1200
    assert record.attachments[0]["source_reference"] == "opaque-file-token"


def test_unknown_status_blocks_eligibility_without_erasing_archive(config, actor, monkeypatch):
    source(monkeypatch, facts())
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    record = FinanceApprovalRecord.objects.get(pk=job.record_id)
    generation = record.approved_generation
    source(monkeypatch, facts(conclusion="UNKNOWN", approved_amount=None))
    retry = services.retry_finance_approval_read(
        actor, record.pk, {"version": record.version, "idempotency_key": "unknown"}
    )
    services.process_finance_approval_read_job(retry["id"])
    snapshot = services.part_time_source_snapshot(record.pk, generation=generation)
    assert snapshot["status"] == "UNKNOWN"
    assert snapshot["eligible"] is False
    assert snapshot["approved_amount"] == "1200.00"


@pytest.fixture
def history(settings, monkeypatch):
    settings.FEISHU_PROJECT_PAYMENT_HISTORY_SCOPE = {}
    from modules.integration.use_cases import finance_approval_history as history

    monkeypatch.setattr(history, "_enqueue", lambda _: None)
    return history


def test_history_pages_keep_progress_and_dedupe_instances(config, actor, history, monkeypatch):
    from modules.integration.dto.finance_approval_source import FinanceApprovalInstancePage
    from modules.integration.models import FinanceApprovalHistoryRun, FinanceApprovalReadJob

    pages = iter(
        [
            FinanceApprovalInstancePage(("a", "a"), True, "next"),
            FinanceApprovalInstancePage((), True, "last"),
            FinanceApprovalInstancePage(("b",), False),
        ]
    )
    monkeypatch.setattr(history, "_list_page", lambda run: next(pages))
    run = services.start_part_time_history_sync(actor, idempotency_key="history")
    for _ in range(3):
        services.process_part_time_history_sync(run["id"])
    row = FinanceApprovalHistoryRun.objects.get(pk=run["id"])
    assert row.page_token == ""
    assert row.state == "READING"
    assert FinanceApprovalRecord.objects.count() == 2
    assert FinanceApprovalReadJob.objects.count() == 2
    assert (
        services.start_part_time_history_sync(actor, idempotency_key="history")["id"] == run["id"]
    )


def test_history_failed_page_preserves_checkpoint(config, actor, history, monkeypatch):
    from modules.integration.dto.finance_approval_source import (
        FinanceApprovalInstancePage,
        FinanceApprovalSourceError,
    )
    from modules.integration.models import FinanceApprovalHistoryRun

    monkeypatch.setattr(
        history, "_list_page", lambda run: FinanceApprovalInstancePage(("a",), True, "next")
    )
    run = services.start_part_time_history_sync(actor, idempotency_key="history")
    services.process_part_time_history_sync(run["id"])

    def fail(run):
        raise FinanceApprovalSourceError("finance_approval_unavailable", retryable=True)

    monkeypatch.setattr(history, "_list_page", fail)
    services.process_part_time_history_sync(run["id"])
    row = FinanceApprovalHistoryRun.objects.get(pk=run["id"])
    assert row.page_token == "next" and row.state == "FAILED"
    assert FinanceApprovalRecord.objects.count() == 1


def test_history_config_change_rejects_inflight_page(config, actor, history, monkeypatch):
    from modules.integration.dto.finance_approval_source import FinanceApprovalInstancePage
    from modules.integration.models import FinanceApprovalHistoryRun

    def changed(run):
        config.version += 1
        config.save()
        return FinanceApprovalInstancePage(("a",), False)

    monkeypatch.setattr(history, "_list_page", changed)
    run = services.start_part_time_history_sync(actor, idempotency_key="history")
    services.process_part_time_history_sync(run["id"])
    assert FinanceApprovalHistoryRun.objects.get(pk=run["id"]).state == "STALE"
    assert not FinanceApprovalRecord.objects.exists()


def test_approved_missing_attachment_completes_without_replacing_amount(config, actor, monkeypatch):
    from modules.integration.dto.finance_approval_source import FinanceApprovalSourceError

    source(monkeypatch, facts(attachments=[], source_completeness={"attachments": False}))
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    row = FinanceApprovalRecord.objects.get(pk=job.record_id)
    first = row.approved_generation
    source(monkeypatch, facts("999.00"))
    retry = services.retry_finance_approval_read(
        actor, row.pk, {"version": row.version, "idempotency_key": "fill"}
    )
    services.process_finance_approval_read_job(retry["id"])
    row.refresh_from_db()
    assert row.approved_amount == 1200 and row.approved_generation == first + 1
    assert row.attachments[0]["occurrence_key"] == f"{row.pk}:attachment:1"
    with pytest.raises(FinanceApprovalSourceError, match="part_time_source_stale"):
        services.part_time_source_snapshot(row.pk, generation=first)


def test_pending_to_approved_creates_same_archive_as_history(config, actor, monkeypatch):
    source(monkeypatch, facts(conclusion="PENDING", approved_amount=None))
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    row = FinanceApprovalRecord.objects.get(pk=job.record_id)
    assert row.approved_generation == 0
    source(monkeypatch, facts())
    retry = services.retry_finance_approval_read(
        actor, row.pk, {"version": row.version, "idempotency_key": "approve"}
    )
    services.process_finance_approval_read_job(retry["id"])
    row.refresh_from_db()
    assert row.approved_generation == 1
    snapshot = services.part_time_source_snapshot(row.pk, generation=1)
    assert snapshot["status"] == "APPROVED" and snapshot["approved_amount"] == "1200.00"
    assert not snapshot["eligible"]


def test_history_lost_lease_cannot_write_discoveries(config, actor, history, monkeypatch):
    from datetime import timedelta

    from django.utils import timezone

    from modules.integration.dto.finance_approval_source import FinanceApprovalInstancePage
    from modules.integration.models import FinanceApprovalHistoryRun

    def expired(run):
        FinanceApprovalHistoryRun.objects.filter(pk=run.pk).update(
            lease_until=timezone.now() - timedelta(seconds=1)
        )
        return FinanceApprovalInstancePage(("a",), False)

    monkeypatch.setattr(history, "_list_page", expired)
    run = services.start_part_time_history_sync(actor, idempotency_key="lease")
    services.process_part_time_history_sync(run["id"])
    row = FinanceApprovalHistoryRun.objects.get(pk=run["id"])
    assert row.error_code == "finance_approval_lease_expired" and not row.scan_complete
    assert not FinanceApprovalRecord.objects.exists()


def test_history_cannot_report_success_with_failed_instance(
    config, actor, history, monkeypatch, settings
):
    from modules.integration.dto.finance_approval_source import (
        FinanceApprovalInstancePage,
        FinanceApprovalSourceError,
    )
    from modules.integration.models import FinanceApprovalHistoryRun, FinanceApprovalReadJob

    settings.FEISHU_PROJECT_PAYMENT_HISTORY_SCOPE = {}
    monkeypatch.setattr(
        history, "_list_page", lambda run: FinanceApprovalInstancePage(("a", "b"), False)
    )
    run = services.start_part_time_history_sync(actor, idempotency_key="failure")
    services.process_part_time_history_sync(run["id"])
    jobs = list(FinanceApprovalReadJob.objects.order_by("pk"))
    source(monkeypatch, facts())
    services.process_finance_approval_read_job(jobs[0].pk)
    source(monkeypatch, error=FinanceApprovalSourceError("bad_source"))
    services.process_finance_approval_read_job(jobs[1].pk)
    services.process_part_time_history_sync(run["id"])
    row = FinanceApprovalHistoryRun.objects.get(pk=run["id"])
    assert row.scan_complete and row.state == "PARTIAL"
    assert FinanceApprovalRecord.objects.filter(read_status="READ").count() == 1


def test_history_resumes_after_page_failure(config, actor, history, monkeypatch, settings):
    from django.utils import timezone

    from modules.integration.dto.finance_approval_source import (
        FinanceApprovalInstancePage,
        FinanceApprovalSourceError,
    )
    from modules.integration.models import FinanceApprovalHistoryRun

    settings.FEISHU_PROJECT_PAYMENT_HISTORY_SCOPE = {}
    monkeypatch.setattr(
        history, "_list_page", lambda run: FinanceApprovalInstancePage(("a",), True, "next")
    )
    run = services.start_part_time_history_sync(actor, idempotency_key="resume")
    services.process_part_time_history_sync(run["id"])

    def fail(run):
        raise FinanceApprovalSourceError("temporary", retryable=True)

    monkeypatch.setattr(history, "_list_page", fail)
    services.process_part_time_history_sync(run["id"])
    FinanceApprovalHistoryRun.objects.filter(pk=run["id"]).update(next_attempt_at=timezone.now())

    def finish(row):
        assert row.page_token == "next"
        return FinanceApprovalInstancePage(("b",), False)

    monkeypatch.setattr(history, "_list_page", finish)
    services.process_part_time_history_sync(run["id"])
    row = FinanceApprovalHistoryRun.objects.get(pk=run["id"])
    assert row.scan_complete and row.state == "READING" and row.items.count() == 2


def test_automatic_history_replays_after_configured_interval(
    config, history, monkeypatch, settings
):
    from modules.integration.dto.finance_approval_source import FinanceApprovalInstancePage
    from modules.integration.models import FinanceApprovalHistoryRun

    settings.FEISHU_PROJECT_PAYMENT_HISTORY_SCOPE = {"enabled": True, "interval_seconds": 10}
    monkeypatch.setattr(history, "_now_ms", lambda: 2000)
    monkeypatch.setattr(history, "_list_page", lambda run: FinanceApprovalInstancePage((), False))
    services.recover_part_time_history_sync()
    first = FinanceApprovalHistoryRun.objects.get()
    services.process_part_time_history_sync(first.pk)
    services.recover_part_time_history_sync()
    assert FinanceApprovalHistoryRun.objects.count() == 1
    monkeypatch.setattr(history, "_now_ms", lambda: 13000)
    services.recover_part_time_history_sync()
    second = FinanceApprovalHistoryRun.objects.exclude(pk=first.pk).get()
    assert second.scope["mode"] == "query" and second.scope["scan_started_at"] == 13000


def test_mapping_change_while_reading_cannot_freeze_source(config, monkeypatch, settings):
    from modules.integration.models import FinanceApprovalReadJob

    def changed(**kwargs):
        settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS = {
            "PROJECT_PAYMENT": {"approval_code": "changed"}
        }
        return facts()

    monkeypatch.setattr(
        "modules.integration.use_cases.finance_approval_source.read_finance_approval_snapshot",
        changed,
    )
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    row = FinanceApprovalRecord.objects.get(pk=job.record_id)
    assert row.approved_generation == 0
    assert (
        FinanceApprovalReadJob.objects.get(pk=job.pk).error_code
        == "finance_approval_source_changed"
    )


@pytest.mark.parametrize("read_status", ["READ", "FAILED", "PENDING"])
def test_first_retry_archives_preexisting_success_before_fetch(
    config, actor, monkeypatch, read_status
):
    from django.utils import timezone

    from test_finance_approval_records import APP, DEFINITIONS, TENANT

    row = FinanceApprovalRecord.objects.create(
        config=config,
        app_id=APP,
        tenant_key=TENANT,
        approval_type="PROJECT_PAYMENT",
        source_approval_code=DEFINITIONS["PROJECT_PAYMENT"],
        source_instance_code="old-approved",
        conclusion="APPROVED",
        approved_amount="1200.00",
        read_status=read_status,
        read_at=timezone.now(),
        last_success_at=timezone.now(),
        application={"reason": "original"},
        attachments=[{"source_reference": "original-file"}],
    )
    source(monkeypatch, facts("999.00", attachments=[]))
    retry = services.retry_finance_approval_read(
        actor, row.pk, {"version": row.version, "idempotency_key": "first-retry"}
    )
    services.process_finance_approval_read_job(retry["id"])
    row.refresh_from_db()
    assert row.approved_amount == 1200 and row.attachments[0]["source_reference"] == "original-file"


def test_repeat_scan_reuses_unchanged_successful_read(config, actor, history, monkeypatch):
    from modules.integration.dto.finance_approval_source import FinanceApprovalInstancePage
    from modules.integration.models import FinanceApprovalReadJob

    source(monkeypatch, facts())
    job = observe(kind="PROJECT_PAYMENT", instance="same")
    services.process_finance_approval_read_job(job.pk)
    monkeypatch.setattr(
        history,
        "_list_page",
        lambda run: FinanceApprovalInstancePage(("same",), False, "", ("APPROVED",)),
    )
    run = services.start_part_time_history_sync(actor, idempotency_key="repeat")
    services.process_part_time_history_sync(run["id"])
    assert FinanceApprovalReadJob.objects.count() == 1


def test_manual_instance_retry_can_complete_partial_history(config, actor, history, monkeypatch):
    from modules.integration.dto.finance_approval_source import (
        FinanceApprovalInstancePage,
        FinanceApprovalSourceError,
    )
    from modules.integration.models import FinanceApprovalHistoryRun, FinanceApprovalReadJob

    monkeypatch.setattr(
        history, "_list_page", lambda run: FinanceApprovalInstancePage(("one",), False)
    )
    run = services.start_part_time_history_sync(actor, idempotency_key="partial")
    services.process_part_time_history_sync(run["id"])
    job = FinanceApprovalReadJob.objects.get()
    source(monkeypatch, error=FinanceApprovalSourceError("source_invalid"))
    services.process_finance_approval_read_job(job.pk)
    services.process_part_time_history_sync(run["id"])
    row = FinanceApprovalRecord.objects.get()
    source(monkeypatch, facts())
    retry = services.retry_finance_approval_read(
        actor, row.pk, {"version": row.version, "idempotency_key": "fixed"}
    )
    services.process_finance_approval_read_job(retry["id"])
    services.process_part_time_history_sync(run["id"])
    assert FinanceApprovalHistoryRun.objects.get(pk=run["id"]).state == "SUCCEEDED"


def test_history_adopts_existing_success_without_archive(config, actor, history, monkeypatch):
    from modules.integration.dto.finance_approval_source import FinanceApprovalInstancePage

    source(monkeypatch, facts())
    job = observe(kind="PROJECT_PAYMENT", instance="existing")
    services.process_finance_approval_read_job(job.pk)
    FinanceApprovalRecord.objects.filter(pk=job.record_id).update(
        approved_generation=0, approved_snapshot={}
    )
    monkeypatch.setattr(
        history,
        "_list_page",
        lambda run: FinanceApprovalInstancePage(("existing",), False, "", ("APPROVED",)),
    )
    run = services.start_part_time_history_sync(actor, idempotency_key="adopt")
    services.process_part_time_history_sync(run["id"])
    row = FinanceApprovalRecord.objects.get(pk=job.record_id)
    assert row.approved_generation == 1 and row.approved_snapshot["approved_amount"] == "1200.00"


def test_changed_approved_source_reports_discrepancy(config, actor, monkeypatch):
    from modules.integration.models import FinanceApprovalReadJob

    source(monkeypatch, facts())
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    row = FinanceApprovalRecord.objects.get(pk=job.record_id)
    source(monkeypatch, facts("999.00"))
    retry = services.retry_finance_approval_read(
        actor, row.pk, {"version": row.version, "idempotency_key": "changed"}
    )
    services.process_finance_approval_read_job(retry["id"])
    row.refresh_from_db()
    failed = FinanceApprovalReadJob.objects.get(pk=retry["id"])
    assert row.approved_amount == 1200
    assert failed.state == "FAILED" and failed.error_code == "part_time_source_discrepancy"
    assert row.failure_reason


def test_source_end_time_refresh_does_not_discard_approved_attachment_manifest(
    config, actor, monkeypatch
):
    source(
        monkeypatch,
        facts(
            attachments=[],
            source_completeness={"amount": True, "application": True, "attachments": False},
            application={"reason": "测试费用", "source_end_time": 1000},
        ),
    )
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    row = FinanceApprovalRecord.objects.get(pk=job.record_id)
    source(
        monkeypatch,
        facts(application={"reason": "测试费用", "source_end_time": 2000}),
    )
    retry = services.retry_finance_approval_read(
        actor, row.pk, {"version": row.version, "idempotency_key": "time-refresh"}
    )
    services.process_finance_approval_read_job(retry["id"])
    row.refresh_from_db()
    from modules.integration.models import FinanceApprovalReadJob

    retry_job = FinanceApprovalReadJob.objects.get(pk=retry["id"])
    assert retry_job.state == "SUCCEEDED"
    assert row.approved_snapshot["attachments"][0]["source_reference"] == "opaque-file-token"
    assert row.approved_snapshot["application"]["source_end_time"] == 1000


def test_missing_local_project_binds_only_frozen_project(config, actor, monkeypatch):
    from modules.annotation.models import Customer, Project

    source(monkeypatch, facts(project_code="FROZEN", project_name="Original"))
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    row = FinanceApprovalRecord.objects.get(pk=job.record_id)
    assert row.project_id is None
    customer = Customer.objects.create(customer_name="Customer")
    original = Project.objects.create(
        customer=customer, project_code="FROZEN", project_name="Original"
    )
    changed = Project.objects.create(
        customer=customer, project_code="CHANGED", project_name="Changed"
    )
    source(monkeypatch, facts(project_code="CHANGED", project_name="Changed"))
    retry = services.retry_finance_approval_read(
        actor, row.pk, {"version": row.version, "idempotency_key": "bind"}
    )
    services.process_finance_approval_read_job(retry["id"])
    row.refresh_from_db()
    assert row.project_id == original.pk and row.project_id != changed.pk
    assert row.project_code == "FROZEN" and row.project_match == "MATCHED"


def test_missing_approved_amount_keeps_metadata_without_eligibility(config, monkeypatch):
    source(
        monkeypatch,
        facts(
            approved_amount=None,
            source_completeness={"amount": False, "attachments": True, "application": False},
        ),
    )
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    row = FinanceApprovalRecord.objects.get(pk=job.record_id)
    assert row.conclusion == "APPROVED" and row.application["reason"] == "测试费用"
    assert row.approved_amount is None and row.source_completeness["amount"] is False
    assert not services.part_time_source_snapshot(row.pk, generation=row.approved_generation)[
        "eligible"
    ]


def test_known_amount_without_local_project_is_not_source_ready(config, monkeypatch):
    source(monkeypatch, facts())
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    row = FinanceApprovalRecord.objects.get(pk=job.record_id)
    assert not services.part_time_source_snapshot(row.pk, generation=row.approved_generation)[
        "eligible"
    ]


def partial_facts(*, changed=False, complete=False):
    return facts(
        "1049.00" if changed else "150.00",
        approved_amount="1049.00" if changed else "150.00" if complete else None,
        project_code="FROZEN",
        project_name="Original",
        application={
            "reason": "changed" if changed else "original",
            "serial_number": "serial",
            "source_start_time": 1609459200000,
            "source_end_time": 1609545600000,
            "requested_amount": "1049.00" if changed else "150.00" if complete else None,
            "payment_details": [
                {
                    "source_line_no": 1,
                    "project_code": "CHANGED" if changed else "FROZEN",
                    "reason": "changed" if changed else "original",
                    "amount": "999.00" if changed else "100.00",
                },
                {
                    "source_line_no": 2,
                    "project_code": "FROZEN",
                    "reason": "original",
                    "amount": "50.00" if changed or complete else None,
                },
            ],
        },
        source_completeness={
            "amount": changed or complete,
            "application": changed or complete,
            "attachments": True,
        },
    )


def test_partial_provenance_only_fills_missing_paths_and_requires_coherent_total(
    config, actor, monkeypatch
):
    from modules.integration.models import FinanceApprovalReadJob

    source(monkeypatch, partial_facts())
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    row = FinanceApprovalRecord.objects.get(pk=job.record_id)
    snapshot = services.part_time_source_snapshot(row.pk, generation=row.approved_generation)
    assert snapshot["application"]["payment_details"][0]["amount"] == "100.00"
    assert snapshot["application"]["reason"] == "original"
    assert (
        snapshot["approved_at"] == 1609545600000 and snapshot["source_start_time"] == 1609459200000
    )
    source(monkeypatch, partial_facts(changed=True))
    retry = services.retry_finance_approval_read(
        actor, row.pk, {"version": row.version, "idempotency_key": "mixed"}
    )
    services.process_finance_approval_read_job(retry["id"])
    row.refresh_from_db()
    assert row.application["payment_details"][0]["amount"] == "100.00"
    assert row.application["payment_details"][0]["project_code"] == "FROZEN"
    assert row.application["payment_details"][1]["amount"] == "50.00"
    assert row.application["reason"] == "original" and row.application["requested_amount"] is None
    assert row.approved_amount is None and not row.approved_snapshot["completeness"]["amount"]
    assert (
        FinanceApprovalReadJob.objects.get(pk=retry["id"]).error_code
        == "part_time_source_discrepancy"
    )
    source(monkeypatch, partial_facts(complete=True))
    retry = services.retry_finance_approval_read(
        actor, row.pk, {"version": row.version, "idempotency_key": "coherent"}
    )
    services.process_finance_approval_read_job(retry["id"])
    row.refresh_from_db()
    assert row.approved_amount == 150 and row.application["requested_amount"] == "150.00"


@pytest.mark.parametrize("change", ["mapping", "version"])
def test_archive_config_cannot_be_promoted_by_supplement(
    config, actor, monkeypatch, settings, change
):
    import copy

    from modules.annotation.models import Customer, Project
    from modules.integration.dto.finance_approval_source import FinanceApprovalSourceError
    from modules.integration.models import FinanceApprovalReadJob

    source(
        monkeypatch,
        facts(
            project_code="FROZEN",
            project_name="Original",
            attachments=[],
            source_completeness={"attachments": False},
        ),
    )
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    row = FinanceApprovalRecord.objects.get(pk=job.record_id)
    old = (
        copy.deepcopy(row.approved_snapshot),
        row.approved_generation,
        row.approved_config_hash,
        row.approved_config_version,
    )
    customer = Customer.objects.create(customer_name="Customer")
    Project.objects.create(customer=customer, project_code="FROZEN", project_name="Original")
    if change == "mapping":
        settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS = {
            "PROJECT_PAYMENT": {"changed": "mapping"}
        }
    else:
        config.version += 1
        config.save()
    source(
        monkeypatch,
        facts(
            project_code="FROZEN",
            project_name="Original",
            application={"reason": "测试费用", "source_end_time": 1609545600000},
        ),
    )
    retry = services.retry_finance_approval_read(
        actor, row.pk, {"version": row.version, "idempotency_key": "new-config"}
    )
    services.process_finance_approval_read_job(retry["id"])
    row.refresh_from_db()
    assert (
        row.approved_snapshot,
        row.approved_generation,
        row.approved_config_hash,
        row.approved_config_version,
    ) == old
    assert row.project_id is None
    assert FinanceApprovalReadJob.objects.get(pk=retry["id"]).error_code == "part_time_source_stale"
    with pytest.raises(FinanceApprovalSourceError, match="part_time_source_stale"):
        services.part_time_source_snapshot(row.pk, generation=row.approved_generation)


@pytest.mark.parametrize("terminal", ["exhausted", "stale"])
def test_configured_history_restarts_after_terminal_run(
    config, history, settings, monkeypatch, terminal
):
    from modules.integration.dto.finance_approval_source import FinanceApprovalSourceError
    from modules.integration.models import FinanceApprovalHistoryRun

    settings.FEISHU_PROJECT_PAYMENT_HISTORY_SCOPE = {"enabled": True, "interval_seconds": 10}
    monkeypatch.setattr(history, "_now_ms", lambda: 2000)
    services.recover_part_time_history_sync()
    first = FinanceApprovalHistoryRun.objects.get()
    FinanceApprovalHistoryRun.objects.filter(pk=first.pk).update(
        page_token="saved", attempt_count=3
    )
    if terminal == "stale":
        config.version += 1
        config.save()

    def fail(run):
        raise FinanceApprovalSourceError("unavailable", retryable=True)

    monkeypatch.setattr(history, "_list_page", fail)
    services.process_part_time_history_sync(first.pk)
    first.refresh_from_db()
    before = (first.state, first.attempt_count, first.page_token)
    assert first.state == ("FAILED" if terminal == "exhausted" else "STALE")
    monkeypatch.setattr(history, "_now_ms", lambda: 13000)
    services.recover_part_time_history_sync()
    assert FinanceApprovalHistoryRun.objects.count() == 2
    first.refresh_from_db()
    assert (first.state, first.attempt_count, first.page_token) == before


def test_partial_completion_queue_cannot_starve_page_recovery(config, actor, history, monkeypatch):
    from django.utils import timezone

    from modules.integration.dto.finance_approval_source import FinanceApprovalSourceError
    from modules.integration.models import FinanceApprovalHistoryItem, FinanceApprovalHistoryRun

    partial = []
    records = []
    for index in range(2):
        source(monkeypatch, error=FinanceApprovalSourceError("permanent"))
        job = observe(
            kind="PROJECT_PAYMENT", instance=f"broken-{index}", event_id=f"broken-{index}"
        )
        services.process_finance_approval_read_job(job.pk)
        run = services.start_part_time_history_sync(actor, idempotency_key=f"partial-{index}")
        FinanceApprovalHistoryRun.objects.filter(pk=run["id"]).update(
            state="PARTIAL", scan_complete=True
        )
        FinanceApprovalHistoryItem.objects.create(
            run_id=run["id"], record_id=job.record_id, job=job
        )
        partial.append(run["id"])
        records.append(job.record_id)
    pending = services.start_part_time_history_sync(actor, idempotency_key="stranded")["id"]
    due = services.start_part_time_history_sync(actor, idempotency_key="retry-page")["id"]
    FinanceApprovalHistoryRun.objects.filter(pk=due).update(
        state="FAILED", next_attempt_at=timezone.now()
    )
    queued = []
    monkeypatch.setattr(history, "_enqueue", queued.append)
    services.recover_part_time_history_sync(limit=2)
    assert pending in queued and due in queued
    row = FinanceApprovalRecord.objects.get(pk=records[0])
    source(monkeypatch, facts())
    retry = services.retry_finance_approval_read(
        actor, row.pk, {"version": row.version, "idempotency_key": "repair"}
    )
    services.process_finance_approval_read_job(retry["id"])

    def reconcile(run_id):
        if run_id in partial:
            services.process_part_time_history_sync(run_id)

    monkeypatch.setattr(history, "_enqueue", reconcile)
    for _ in range(3):
        services.recover_part_time_history_sync(limit=2)
    assert FinanceApprovalHistoryRun.objects.get(pk=partial[0]).state == "SUCCEEDED"


@pytest.mark.parametrize("failure", ["runtime", "invalid_scope"])
def test_optional_history_failure_does_not_disable_finance_read_recovery(
    config, settings, monkeypatch, caplog, failure
):
    from modules.integration import tasks

    calls = []
    if failure == "runtime":

        def broken():
            raise RuntimeError("private-source-value")

        monkeypatch.setattr(services, "recover_part_time_history_sync", broken)
    else:
        settings.FEISHU_PROJECT_PAYMENT_HISTORY_SCOPE = {"enabled": True, "interval_seconds": 0}
    monkeypatch.setattr(
        services, "recover_finance_approval_reads", lambda: calls.append("ordinary") or 7
    )
    with caplog.at_level("ERROR"):
        assert tasks.recover_finance_approval_reads_task.run() == 7
    assert calls == ["ordinary"]
    assert "part_time_history_recovery_failed" in caplog.text
    assert "private-source-value" not in caplog.text
