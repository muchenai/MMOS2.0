"""Finance-only approval records: durable reads, safe retries, no money side effects."""

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import close_old_connections, connection, connections
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from ninja.errors import HttpError

from modules.integration import services
from modules.integration.dto.finance_approval_source import FinanceApprovalSourceError
from modules.integration.feishu.event_verifier import VerificationError
from modules.integration.feishu.finance_approval_channel import _persist_finance_channel_event
from modules.integration.models import (
    FeishuSyncConfig,
    FeishuTenant,
    FinanceApprovalReadJob,
    FinanceApprovalRecord,
    IntegrationInboxEvent,
)
from modules.integration.use_cases import finance_approval_reads as reads
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db
APP, TENANT = "cli_finance_test", "finance-tenant"
DEFINITIONS = {
    kind: f"finance-{kind}"
    for kind in ["PROJECT_PAYMENT", "EXPENSE_CLAIM", "CORPORATE_PAYMENT", "LOAN_REQUEST"]
}


@pytest.fixture(autouse=True)
def configure(settings):
    settings.FEISHU_FINANCE_APP_ID = APP
    settings.FEISHU_FINANCE_APP_SECRET = "finance-test-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = [TENANT]
    settings.FEISHU_FINANCE_APPROVAL_TENANT_KEY = TENANT
    settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS = DEFINITIONS
    settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS = {}
    settings.FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED = True


@pytest.fixture
def config():
    company = Organization.objects.create(
        organization_code="FIN-COMPANY", organization_name="测试公司", organization_type="COMPANY"
    )
    tenant = FeishuTenant.objects.create(tenant_key=TENANT)
    return FeishuSyncConfig.objects.create(
        app_id=APP, tenant=tenant, company=company, read_enabled=True, approval_enabled=True
    )


@pytest.fixture
def actor():
    actor = get_user_model().objects.create_user(username="finance-user")
    for code in ["view_finance_approval", "read_finance_approval"]:
        actor.user_permissions.add(
            Permission.objects.get(content_type__app_label="integration", codename=code)
        )
    return actor


def body(
    *,
    kind="EXPENSE_CLAIM",
    instance="instance-1",
    event_id="event-1",
    version=None,
    status="APPROVED",
):
    now = int(time.time())
    return json.dumps(
        {
            "type": "event_callback",
            "ts": str(now),
            "uuid": event_id,
            "event": {
                "type": "approval_instance",
                "app_id": APP,
                "tenant_key": TENANT,
                "approval_code": DEFINITIONS[kind],
                "instance_code": instance,
                "status": status,
                "operate_time": str(version or now * 1000),
            },
        }
    ).encode()


def observe(**kwargs):
    return _persist_finance_channel_event(body(**kwargs), services.observe_finance_approval_event)


def facts(amount="1200.00", **changes):
    return {
        "conclusion": "APPROVED",
        "approved_amount": Decimal(amount),
        "currency": "CNY",
        "application": {"reason": "测试费用"},
        "attachments": [
            {
                "name": "原发票.pdf",
                "source_reference": "opaque-file-token",
                "source_field_id": "invoice-widget",
            }
        ],
        "project_code": "",
        "project_name": "",
        **changes,
    }


def verified_facts(settings, amount="1200.00", reason="测试费用", files=("opaque-file-token",)):
    """Read result that passes the configured-mapping check, so attachments may be listed.

    Detail pages show attachments only for content verified against a configured field
    mapping; facts() alone is a bare snapshot and is deliberately hidden there.
    """
    from dataclasses import replace

    from modules.integration.use_cases.finance_approval_source import (
        normalize_finance_approval_source,
    )
    from test_finance_approval_normalization import mapping as field_mapping
    from test_finance_approval_normalization import source as feishu_form

    configured = field_mapping() | {"approval_code": DEFINITIONS["EXPENSE_CLAIM"]}
    settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS = {"EXPENSE_CLAIM": configured}
    controls = [
        {"id": "money", "type": "amount", "value": amount, "currency": "CNY"},
        {"id": "reason", "type": "textarea", "value": reason},
        {"id": "files", "type": "attachmentV2", "value": list(files)},
    ]
    form = replace(
        feishu_form(controls=controls), app_id=APP, approval_code=DEFINITIONS["EXPENSE_CLAIM"]
    )
    return normalize_finance_approval_source(form, configured)


def source(monkeypatch, value=None, *, error=None):
    def fetch(**kwargs):
        if error:
            raise error
        return value or facts()

    monkeypatch.setattr(
        "modules.integration.use_cases.finance_approval_source.read_finance_approval_snapshot",
        fetch,
    )


def no_money():
    from modules.annotation.models.cash_journal import CashJournalEntry
    from modules.annotation.models.settlement import ReceiptAllocation, SettlementReceipt

    assert not CashJournalEntry.objects.exists()
    assert not SettlementReceipt.objects.exists()
    assert not ReceiptAllocation.objects.exists()


def test_finance_search_uses_business_serial_and_reason(config, actor):
    row = FinanceApprovalRecord.objects.create(
        config=config,
        app_id=APP,
        tenant_key=TENANT,
        approval_type="CORPORATE_PAYMENT",
        source_approval_code=DEFINITIONS["CORPORATE_PAYMENT"],
        source_instance_code="opaque-instance",
        application={"serial_number": "202611030104", "reason": "办公室设备采购"},
    )
    for query in ("202611030104", "设备采购"):
        result = services.finance_approval_records(actor, q=query)
        assert [item["id"] for item in result["items"]] == [row.pk]


def test_original_applied_migration_bytes_are_preserved():
    path = (
        Path(__file__).parents[1]
        / "src/modules/integration/migrations/0028_finance_approval_record.py"
    )
    # Hash the committed (LF) content so Windows autocrlf checkouts and Linux CI agree.
    assert (
        hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        == "478da720b9e7bbc64110bb39cf366c54bb1c1f8721ee2173e625143cd2e22a54"
    )


def test_one_definition_can_have_multiple_instances_and_event_replays_are_idempotent(config):
    # Replaying an event retains its operation time, even across a wall-clock second.
    first = observe(version=1000)
    replay = observe(version=1000)
    second = observe(instance="instance-2", event_id="event-2")
    assert first.pk == replay.pk and second.record_id != first.record_id
    assert FinanceApprovalRecord.objects.count() == FinanceApprovalReadJob.objects.count() == 2
    assert not IntegrationInboxEvent.objects.exists()
    no_money()


def test_duplicate_event_id_with_changed_payload_is_conflict(config):
    observe()
    with pytest.raises(VerificationError, match="finance_approval_event_conflict"):
        observe(status="REJECTED")
    assert FinanceApprovalReadJob.objects.count() == 1


@pytest.mark.parametrize("status", ["PENDING", "APPROVED", "REJECTED", "CANCELED", "DELETED"])
def test_all_source_statuses_are_observed_without_claiming_read_success(config, status):
    job = observe(status=status)
    row = job.record
    assert job.event_status == status
    assert row.read_status == "PENDING" and row.conclusion == "" and row.approved_amount is None
    no_money()


def test_plain_bytes_outside_private_channel_cannot_create_records(config):
    with pytest.raises(VerificationError, match="finance_approval_channel_required"):
        services.observe_finance_approval_event(body())
    assert not FinanceApprovalRecord.objects.exists()


def test_successful_read_stores_facts_and_connection_evidence(config, actor, monkeypatch, settings):
    read = verified_facts(settings)
    job = observe()
    source(monkeypatch, read)
    services.process_finance_approval_read_job(job.pk)
    row = FinanceApprovalRecord.objects.get(pk=job.record_id)
    assert row.read_status == "READ" and row.approved_amount == Decimal("1200.00")
    assert row.last_success_at and row.last_attempt_at and row.read_at
    detail = services.finance_approval_detail(actor, row.pk)
    assert detail["application"]["reason"] == "测试费用"
    assert detail["attachments"][0]["source_reference"] == "opaque-file-token"
    assert detail["attachments"][0]["status"] == "UNAVAILABLE"
    assert detail["jobs"][0]["state"] == "SUCCEEDED"
    assert detail["paid_amount"] == "0.00" and detail["unpaid_amount"] == "1200.00"
    assert detail["payment_status"] == "UNPAID" and detail["cost_status"] is None
    assert services.finance_approval_records(actor)["connection"]["state"] == "READ_SUCCEEDED"
    no_money()


def test_repeated_source_updates_same_record_without_duplicate_money(config, monkeypatch):
    first = observe()
    source(monkeypatch)
    services.process_finance_approval_read_job(first.pk)
    second = observe(event_id="event-2", version=int(time.time()) * 1000 + 1)
    source(monkeypatch, facts("1500.00"))
    services.process_finance_approval_read_job(second.pk)
    assert first.record_id == second.record_id
    assert FinanceApprovalRecord.objects.count() == 1
    assert FinanceApprovalRecord.objects.get().approved_amount == Decimal("1500.00")
    assert FinanceApprovalReadJob.objects.filter(state="SUCCEEDED").count() == 2
    no_money()


@pytest.mark.parametrize("failure", ["network", "partial", "fields_unconfirmed"])
def test_failure_preserves_last_success_and_finance_owned_invoice_confirmation(
    config, monkeypatch, failure
):
    first = observe()
    source(monkeypatch)
    services.process_finance_approval_read_job(first.pk)
    row = FinanceApprovalRecord.objects.get()
    good_time = row.read_at
    FinanceApprovalRecord.objects.filter(pk=row.pk).update(
        invoice_number="REAL-INVOICE", invoice_confirmed=True
    )
    second = observe(event_id="event-2", version=int(time.time()) * 1000 + 1)
    if failure == "network":
        source(
            monkeypatch,
            error=FinanceApprovalSourceError("finance_approval_unavailable", retryable=True),
        )
    elif failure == "partial":
        source(monkeypatch, {"conclusion": "APPROVED"})
    else:
        source(monkeypatch, error=FinanceApprovalSourceError("finance_approval_fields_unconfirmed"))
    services.process_finance_approval_read_job(second.pk)
    row.refresh_from_db()
    assert row.read_status == "FAILED" and row.failure_reason
    assert row.approved_amount == Decimal("1200.00") and row.application == facts()["application"]
    assert row.attachments == facts()["attachments"]
    assert row.read_at == good_time and row.last_success_at == good_time
    assert row.invoice_number == "REAL-INVOICE" and row.invoice_confirmed is True
    assert row.last_attempt_at >= good_time
    no_money()


def test_unmapped_source_fails_before_network_without_fake_success(config):
    job = observe()
    services.process_finance_approval_read_job(job.pk)
    job.refresh_from_db()
    assert job.state == "FAILED" and job.error_code == "finance_approval_fields_unconfirmed"
    assert job.record.last_success_at is None and job.record.approved_amount is None


@pytest.mark.parametrize(
    "permissions", [[], ["read_finance_approval"], ["view_settlement"], ["view_approval_events"]]
)
def test_other_or_read_only_capabilities_do_not_grant_finance_read_access(config, permissions):
    actor = get_user_model().objects.create_user(username="outsider")
    for code in permissions:
        actor.user_permissions.add(Permission.objects.get(codename=code))
    with pytest.raises(PermissionDenied):
        services.finance_approval_records(actor)


def test_view_permission_can_read_but_cannot_retry(config):
    actor = get_user_model().objects.create_user(username="viewer")
    actor.user_permissions.add(Permission.objects.get(codename="view_finance_approval"))
    job = observe()
    assert services.finance_approval_records(actor)["count"] == 1
    assert services.finance_approval_detail(actor, job.record_id)["can_retry"] is False
    with pytest.raises(PermissionDenied):
        services.retry_finance_approval_read(
            actor, job.record_id, {"version": job.record.version, "idempotency_key": "denied"}
        )


def test_retry_is_versioned_and_idempotent(config, actor):
    first = observe()
    row = first.record
    payload = {"version": row.version, "idempotency_key": "manual-retry"}
    job = services.retry_finance_approval_read(actor, row.pk, payload)
    assert services.retry_finance_approval_read(actor, row.pk, payload)["id"] == job["id"]
    with pytest.raises(HttpError, match="记录已更新"):
        services.retry_finance_approval_read(actor, row.pk, {**payload, "idempotency_key": "stale"})
    with pytest.raises(HttpError, match="请求标识"):
        services.retry_finance_approval_read(actor, row.pk, {**payload, "version": row.version + 1})
    assert FinanceApprovalReadJob.objects.count() == 2


def test_unbound_legacy_records_survive_but_are_not_visible_or_auto_retried(config, actor):
    old = FinanceApprovalRecord.objects.create(
        approval_type="EXPENSE_CLAIM",
        source_approval_code="OLD-UNCLEAR",
        read_status="READ",
        read_at=timezone.now(),
        approved_amount="100.00",
    )
    assert services.finance_approval_records(actor)["count"] == 0
    assert services.finance_approval_records(actor)["connection"]["state"] == "UNVERIFIED"
    with pytest.raises(Http404):
        services.finance_approval_detail(actor, old.pk)
    with pytest.raises(Http404):
        services.retry_finance_approval_read(
            actor, old.pk, {"version": 1, "idempotency_key": "unknown"}
        )
    old.refresh_from_db()
    assert old.config_id is None and old.app_id is None and old.approved_amount == Decimal("100.00")


def test_latest_generation_wins_over_inflight_old_result(config, monkeypatch):
    first = observe()
    pending = []

    def delayed(**kwargs):
        pending.append(observe(event_id="new-event", version=int(time.time()) * 1000 + 1))
        return facts("100.00")

    monkeypatch.setattr(
        "modules.integration.use_cases.finance_approval_source.read_finance_approval_snapshot",
        delayed,
    )
    services.process_finance_approval_read_job(first.pk)
    first.refresh_from_db()
    assert first.state == "STALE" and first.record.approved_amount is None
    source(monkeypatch, facts("200.00"))
    services.process_finance_approval_read_job(pending[0].pk)
    assert FinanceApprovalRecord.objects.get().approved_amount == Decimal("200.00")
    no_money()


def test_older_event_is_retained_without_superseding_current_read(config):
    event_time = int(time.time()) * 1000
    newer = observe(version=event_time)
    older = observe(event_id="older-event", version=event_time - 1000)
    assert older.state == "STALE" and older.record_id == newer.record_id
    newer.record.refresh_from_db()
    assert newer.record.read_generation == newer.generation


def test_configuration_change_during_read_preserves_prior_facts(config, monkeypatch):
    job = observe()

    def changed(**kwargs):
        FeishuSyncConfig.objects.filter(pk=config.pk).update(
            read_enabled=False, version=config.version + 1
        )
        return facts()

    monkeypatch.setattr(
        "modules.integration.use_cases.finance_approval_source.read_finance_approval_snapshot",
        changed,
    )
    services.process_finance_approval_read_job(job.pk)
    job.refresh_from_db()
    assert job.state == "FAILED" and job.error_code == "finance_approval_source_changed"
    assert job.record.approved_amount is None


def test_transient_retry_budget_is_persistent_and_finite(config, monkeypatch):
    job = observe()
    FinanceApprovalReadJob.objects.filter(pk=job.pk).update(attempt_count=3, enqueue_attempts=3)
    source(
        monkeypatch,
        error=FinanceApprovalSourceError("finance_approval_unavailable", retryable=True),
    )
    services.process_finance_approval_read_job(job.pk)
    job.refresh_from_db()
    assert job.attempt_count == 4 and job.state == "FAILED" and job.next_attempt_at is None
    services.process_finance_approval_read_job(job.pk)
    assert FinanceApprovalReadJob.objects.get(pk=job.pk).attempt_count == 4


def test_queue_failure_keeps_database_job_and_last_success(config, monkeypatch):
    job = observe()
    monkeypatch.setattr(
        "modules.integration.tasks.process_finance_approval_read_task.apply_async",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("sensitive-broker-secret")),
    )
    with CaptureQueriesContext(connection) as queries:
        reads._enqueue(job.pk)
    job.refresh_from_db()
    assert job.state == "FAILED" and job.error_code == "finance_approval_queue_unavailable"
    assert job.next_attempt_at and job.record.last_success_at is None
    assert (
        "sensitive-broker-secret" not in job.error_code
        and "sensitive" not in job.record.failure_reason
    )
    locked = [query["sql"] for query in queries if "FOR UPDATE" in query["sql"]]
    assert '"feishu_sync_config"' in locked[-3]
    assert '"finance_approval_record"' in locked[-2]
    assert '"integration_financeapprovalreadjob"' in locked[-1]


@pytest.fixture
def published_reads(monkeypatch):
    published = []
    monkeypatch.setattr(
        "modules.integration.tasks.process_finance_approval_read_task.apply_async",
        lambda **kwargs: published.append(kwargs["args"]),
    )
    return published


@pytest.mark.parametrize("outcome", ["success", "processing", "backoff", "terminal"])
def test_recovery_rechecks_worker_progress_after_selecting_job(
    config, monkeypatch, outcome, published_reads
):
    job = observe()
    attempts = 1 if outcome == "backoff" else reads.MAX_ATTEMPTS
    FinanceApprovalReadJob.objects.filter(pk=job.pk).update(enqueue_attempts=attempts)
    error = (
        FinanceApprovalSourceError("finance_approval_unavailable", retryable=True)
        if outcome in {"backoff", "terminal"}
        else None
    )
    source(monkeypatch, error=error)
    lock = reads._locked_job

    def worker_before_recovery_lock(pk):
        monkeypatch.setattr(reads, "_locked_job", lock)
        if outcome == "processing":
            assert reads._claim(pk)
        else:
            services.process_finance_approval_read_job(pk)
        return lock(pk)

    monkeypatch.setattr(reads, "_locked_job", worker_before_recovery_lock)
    assert services.recover_finance_approval_reads() == 1
    job.refresh_from_db()
    assert job.attempt_count == 1 and job.enqueue_attempts == attempts and not published_reads
    if outcome == "success":
        assert job.state == "SUCCEEDED" and job.record.read_status == "READ"
        assert job.record.approved_amount == Decimal("1200.00") and not job.record.failure_reason
    elif outcome == "processing":
        assert job.state == "PROCESSING" and job.worker_token and job.lease_until > timezone.now()
        assert job.record.read_status == "PENDING"
    else:
        assert job.state == "FAILED" and job.error_code == "finance_approval_unavailable"
        assert (job.next_attempt_at is not None) == (outcome == "backoff")
        assert (job.completed_at is not None) == (outcome == "terminal")


@pytest.mark.parametrize("claimed", [True, False])
def test_recovery_gives_final_publish_time_to_be_claimed(
    config, monkeypatch, claimed, published_reads
):
    job = observe()
    FinanceApprovalReadJob.objects.filter(pk=job.pk).update(enqueue_attempts=reads.MAX_ATTEMPTS - 1)
    services.recover_finance_approval_reads()
    services.recover_finance_approval_reads()
    job.refresh_from_db()
    assert published_reads == [[job.pk]] and job.enqueue_attempts == reads.MAX_ATTEMPTS
    assert job.state == "PENDING" and job.attempt_count == 0
    if claimed:
        source(monkeypatch)
        services.process_finance_approval_read_job(job.pk)
        job.refresh_from_db()
        assert job.state == "SUCCEEDED" and job.record.read_status == "READ"
    else:
        expired = timezone.now() - timedelta(seconds=reads.LEASE_SECONDS + 1)
        FinanceApprovalReadJob.objects.filter(pk=job.pk).update(
            updated_at=expired, lease_until=expired
        )
        services.recover_finance_approval_reads()
        job.refresh_from_db()
        assert job.state == "FAILED" and job.error_code == "finance_approval_read_exhausted"
        assert job.completed_at and job.next_attempt_at is None
        assert job.record.read_status == "FAILED"
        assert services.recover_finance_approval_reads() == 0
        assert published_reads == [[job.pk]]


def test_legacy_final_publish_uses_last_update_as_claim_window(config, published_reads):
    job = observe()
    rows = FinanceApprovalReadJob.objects.filter(pk=job.pk)
    rows.update(enqueue_attempts=reads.MAX_ATTEMPTS)
    services.recover_finance_approval_reads()
    job.refresh_from_db()
    assert job.state == "PENDING" and not published_reads
    rows.update(updated_at=timezone.now() - timedelta(seconds=reads.LEASE_SECONDS + 1))
    services.recover_finance_approval_reads()
    job.refresh_from_db()
    assert job.state == "FAILED" and job.completed_at and not published_reads


def test_recovery_replaces_expired_worker_once_and_discards_its_late_result(
    config, monkeypatch, published_reads
):
    job = observe()

    def delayed(**kwargs):
        FinanceApprovalReadJob.objects.filter(pk=job.pk).update(
            lease_until=timezone.now() - timedelta(seconds=1)
        )
        services.recover_finance_approval_reads()
        services.recover_finance_approval_reads()
        source(monkeypatch, facts("200.00"))
        services.process_finance_approval_read_job(job.pk)
        return facts("100.00")

    monkeypatch.setattr(
        "modules.integration.use_cases.finance_approval_source.read_finance_approval_snapshot",
        delayed,
    )
    services.process_finance_approval_read_job(job.pk)
    job.refresh_from_db()
    assert published_reads == [[job.pk]] and job.attempt_count == 2 and job.state == "SUCCEEDED"
    assert job.record.approved_amount == Decimal("200.00")


def test_reverted_notification_waits_for_matching_detail(config, actor, monkeypatch):
    job = observe(status="REVERTED")
    source(monkeypatch)
    services.process_finance_approval_read_job(job.pk)
    job.refresh_from_db()
    assert job.state == "FAILED" and job.error_code == "finance_approval_status_conflict"
    assert job.next_attempt_at and job.completed_at is None
    assert job.record.last_success_at is None and job.record.approved_amount is None
    assert services.finance_approval_payment_summary(actor)["unpaid_count"] == 0
    services.process_finance_approval_read_job(job.pk)
    job.refresh_from_db()
    assert job.attempt_count == 1

    job.next_attempt_at = timezone.now() - timedelta(seconds=1)
    job.save(update_fields=["next_attempt_at"])
    source(monkeypatch, facts(conclusion="REVERTED", approved_amount=None))
    services.process_finance_approval_read_job(job.pk)
    job.refresh_from_db()
    assert job.state == "SUCCEEDED" and job.attempt_count == 2
    assert job.record.conclusion == "REVERTED" and job.record.read_status == "READ"
    assert services.finance_approval_payment_summary(actor)["unpaid_count"] == 0
    no_money()


@pytest.mark.parametrize("kind", ["EXPENSE_CLAIM", "PROJECT_PAYMENT"])
def test_reversal_blocks_old_approval_through_exhaustion_and_manual_retry(
    config, actor, monkeypatch, kind
):
    first = observe(kind=kind, version=1000)
    source(monkeypatch)
    services.process_finance_approval_read_job(first.pk)
    first.refresh_from_db()
    row = first.record
    digest, read_at = row.source_digest, row.read_at
    attachments, archive = row.attachments, row.approved_snapshot
    assert services.finance_approval_payment_summary(actor)["unpaid_count"] == 1
    if kind == "EXPENSE_CLAIM":
        assert services.list_finance_payment_targets(actor)["total"] == 1
    revoked = observe(kind=kind, event_id="revoked", version=2000, status="REVERTED")
    assert services.finance_approval_payment_summary(actor)["unpaid_count"] == 0
    source(monkeypatch, facts("9999.00", attachments=[]))
    for attempt in range(1, reads.MAX_ATTEMPTS + 1):
        services.process_finance_approval_read_job(revoked.pk)
        revoked.refresh_from_db()
        assert revoked.attempt_count == attempt and revoked.state == "FAILED"
        assert revoked.error_code == "finance_approval_status_conflict"
        if attempt < reads.MAX_ATTEMPTS:
            assert revoked.next_attempt_at is not None
            revoked.next_attempt_at = timezone.now() - timedelta(seconds=1)
            revoked.save(update_fields=["next_attempt_at"])
    assert revoked.next_attempt_at is None and revoked.completed_at
    row.refresh_from_db()
    assert row.read_status == "FAILED" and row.failure_reason
    retry = services.retry_finance_approval_read(
        actor, row.pk, {"version": row.version, "idempotency_key": "verify-reversal"}
    )
    services.process_finance_approval_read_job(retry["id"])
    row.refresh_from_db()
    first.refresh_from_db()
    assert row.read_status == "FAILED" and row.conclusion != "APPROVED"
    assert row.source_digest == digest and row.read_at == row.last_success_at == read_at
    assert row.approved_amount == Decimal("1200.00") and row.attachments == attachments
    assert row.approved_snapshot == archive
    assert first.state == "SUCCEEDED" and first.result_snapshot["conclusion"] == "APPROVED"
    assert first.result_snapshot["approved_amount"] == "1200.00"
    summary = services.finance_approval_payment_summary(actor)
    assert (summary["unpaid_count"], summary["unpaid_amount"]) == (0, "0.00")
    detail = services.finance_approval_detail(actor, row.pk)
    assert detail["unpaid_amount"] is None and detail["payment_status"] == "UNKNOWN"
    assert not services.list_finance_payment_targets(actor)["items"]
    with pytest.raises(HttpError, match="通过结论"):
        services.finance_payment_target_for_cash_write(actor, row.pk)
    no_money()


@pytest.mark.parametrize(
    "status,end_time", [("REVERTED", 1000), ("CANCELED", 2000), ("REVERTED", None)]
)
def test_late_revocation_pauses_unproven_approval_until_new_detail(
    config, actor, monkeypatch, status, end_time
):
    approved = observe(version=3000)
    source(monkeypatch, facts(source_end_time=end_time))
    services.process_finance_approval_read_job(approved.pk)
    approved.refresh_from_db()
    assert approved.state == "SUCCEEDED"
    assert services.finance_approval_payment_summary(actor)["unpaid_amount"] == "1200.00"

    late = observe(event_id="late", version=2000, status=status)
    summary = services.finance_approval_payment_summary(actor)
    assert (summary["unpaid_count"], summary["unpaid_amount"]) == (0, "0.00")
    assert not services.list_finance_payment_targets(actor)["items"]
    assert late.state == "PENDING" and late.record.read_generation == late.generation
    assert late.record.approved_amount == Decimal("1200.00")
    assert late.record.source_digest == approved.after_digest
    assert approved.result_snapshot.get("source_end_time") == end_time
    assert "source_end_time" not in late.record.application

    services.process_finance_approval_read_job(late.pk)
    late.refresh_from_db()
    assert late.state == "FAILED" and late.error_code == "finance_approval_status_conflict"
    assert late.next_attempt_at
    assert services.finance_approval_payment_summary(actor)["unpaid_count"] == 0
    late.next_attempt_at = timezone.now() - timedelta(seconds=1)
    late.save(update_fields=["next_attempt_at"])
    source(monkeypatch, facts(source_end_time=3000))
    services.process_finance_approval_read_job(late.pk)
    late.refresh_from_db()
    assert late.state == "SUCCEEDED" and late.record.conclusion == "APPROVED"
    assert services.finance_approval_payment_summary(actor)["unpaid_amount"] == "1200.00"
    no_money()


def test_late_revocation_uses_last_success_even_after_failed_refresh(config, actor, monkeypatch):
    approved = observe(version=3000)
    source(monkeypatch, facts(source_end_time=3000))
    services.process_finance_approval_read_job(approved.pk)
    refresh = observe(event_id="refresh", version=4000)
    source(monkeypatch, error=FinanceApprovalSourceError("finance_approval_unavailable"))
    services.process_finance_approval_read_job(refresh.pk)
    late = observe(event_id="late", version=2000, status="CANCELED")
    assert late.state == "STALE" and late.record.read_generation == refresh.generation
    assert late.record.read_status == "FAILED" and late.record.conclusion == "APPROVED"
    assert services.finance_approval_payment_summary(actor)["unpaid_count"] == 1
    stale_read = observe(event_id="stale-detail", version=5000)
    source(monkeypatch, facts("100.00", source_end_time=1000))
    services.process_finance_approval_read_job(stale_read.pk)
    stale_read.refresh_from_db()
    assert stale_read.state == "FAILED" and stale_read.next_attempt_at
    assert "已暂停待付" not in stale_read.record.failure_reason
    assert services.finance_approval_payment_summary(actor)["unpaid_amount"] == "1200.00"


def test_approval_cannot_commit_stale_detail_after_revocation_during_verification(
    config, actor, monkeypatch
):
    job = observe(kind="PROJECT_PAYMENT", version=3000)
    source(monkeypatch, facts(source_end_time=1000))

    def revoke_during_verification(record, snapshot):
        observe(kind="PROJECT_PAYMENT", event_id="late", version=2000, status="REVERTED")

    monkeypatch.setattr(
        "modules.integration.use_cases.finance_approval_archive.verify_part_time_attachment_content",
        revoke_during_verification,
    )
    services.process_finance_approval_read_job(job.pk)
    job.refresh_from_db()
    assert job.record.last_success_at is None and not job.record.approved_snapshot
    assert services.finance_approval_payment_summary(actor)["unpaid_count"] == 0


def test_reapproval_requires_newer_event_and_no_known_stale_detail(config, actor, monkeypatch):
    observe(status="REVERTED", version=2000)
    tied = observe(event_id="tie", version=2000)
    source(monkeypatch)
    services.process_finance_approval_read_job(tied.pk)
    tied.refresh_from_db()
    assert tied.state == "FAILED"
    newer = observe(event_id="newer", version=3000)
    source(monkeypatch, facts(source_end_time=1000))
    services.process_finance_approval_read_job(newer.pk)
    newer.refresh_from_db()
    assert newer.state == "FAILED" and newer.next_attempt_at
    newer.next_attempt_at = timezone.now() - timedelta(seconds=1)
    newer.save(update_fields=["next_attempt_at"])
    source(monkeypatch, facts(source_end_time=3000))
    services.process_finance_approval_read_job(newer.pk)
    late = observe(status="REVERTED", event_id="late", version=1900)
    assert late.state == "STALE"
    assert services.finance_approval_payment_summary(actor)["unpaid_count"] == 1
    no_money()


def test_reversal_preserves_cash_even_if_read_fails_on_a_legacy_approval(
    config, actor, monkeypatch
):
    from tests.test_finance_payment_targets import cash, record

    row = record(config)
    cash(actor, row, amount="30.00")
    assert services.finance_approval_payment_summary(actor)["unpaid_amount"] == "70.00"
    job = observe(instance=row.source_instance_code, status="CANCELED")
    source(
        monkeypatch,
        error=FinanceApprovalSourceError("finance_approval_unavailable", retryable=True),
    )
    services.process_finance_approval_read_job(job.pk)
    summary = services.finance_approval_payment_summary(actor)
    assert (summary["unpaid_count"], summary["unpaid_amount"]) == (0, "0.00")
    assert summary["paid_amount"] == "30.00"
    detail = services.finance_approval_detail(actor, row.pk)
    assert detail["read_status"] == "FAILED" and detail["approved_amount"] == "100.00"
    assert detail["paid_amount"] == "30.00" and detail["unpaid_amount"] is None
    assert detail["outstanding_amount"] is None


def test_reverted_source_is_saved_as_real_conclusion_without_money(config, monkeypatch):
    job = observe()
    source(
        monkeypatch,
        facts(
            conclusion="REVERTED",
            approved_amount=None,
            application={"source_status": "APPROVED", "reverted": True},
        ),
    )
    services.process_finance_approval_read_job(job.pk)
    row = FinanceApprovalRecord.objects.get()
    assert (
        row.read_status == "READ" and row.conclusion == "REVERTED" and row.approved_amount is None
    )
    no_money()


def test_expired_latest_lease_remains_recoverable(config, monkeypatch):
    job = observe()

    def slow(**kwargs):
        FinanceApprovalReadJob.objects.filter(pk=job.pk).update(
            lease_until=timezone.now() - timedelta(seconds=1)
        )
        return facts()

    monkeypatch.setattr(
        "modules.integration.use_cases.finance_approval_source.read_finance_approval_snapshot", slow
    )
    services.process_finance_approval_read_job(job.pk)
    job.refresh_from_db()
    assert job.state == "FAILED" and job.next_attempt_at is not None
    assert job.record.approved_amount is None


@pytest.mark.django_db(transaction=True)
def test_concurrent_same_event_creates_one_record_and_job(config, monkeypatch):
    monkeypatch.setattr(reads, "_enqueue", lambda job_id: None)
    payload = body()
    barrier = Barrier(2)

    def receive(_):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return _persist_finance_channel_event(
                payload, services.observe_finance_approval_event
            ).pk
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(receive, [1, 2]))
    assert ids[0] == ids[1]
    assert FinanceApprovalRecord.objects.count() == FinanceApprovalReadJob.objects.count() == 1
    no_money()


def test_finance_permissions_are_manual_only_and_not_inferred_from_old_roles():
    from modules.iam.permission_catalog import BUSINESS_CATALOG, business_permission_dependencies
    from modules.iam.use_cases import permission_conversion

    codes = {"integration.view_finance_approval", "integration.read_finance_approval"}
    assert codes <= permission_conversion.MANUAL_ONLY_OPERATIONS
    assert not permission_conversion.converter_coverage()["missing_operations"]
    assert business_permission_dependencies("integration.read_finance_approval") == (
        "integration.view_finance_approval",
    )
    for code in codes:
        assert BUSINESS_CATALOG[code].supported_scopes == ("all",)
        assert BUSINESS_CATALOG[code].integration_status == "integrated"
    for legacy in [
        "annotation.manage_all_projects",
        "annotation.view_settlement",
        "annotation.manage_settlement",
        "annotation.view_cash_journal",
        "hr.manage_people",
        "integration.view_approval_events",
    ]:
        assert not codes.intersection(
            code for code, _ in permission_conversion.mapped_operations(legacy, "all", "allow")
        )


def granular_actor(settings):
    from tests.granular_helpers import (
        activate_granular_permissions,
        attach_company_fixture,
        create_ready_actor,
    )

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="finance-approvals")
    attach_company_fixture(person)
    from finance_test_helpers import grant_finance

    grant_finance(person, "finance_approval")
    settings.FEISHU_ALLOWED_TENANT_KEYS = [TENANT, "test-tenant"]
    return actor, person


def test_granular_read_and_view_permissions_remain_independent_and_revocable(config, settings):
    from tests.granular_helpers import grant_operation

    actor, person = granular_actor(settings)
    observe()
    read = grant_operation(person, "integration.read_finance_approval", "all")
    with pytest.raises(PermissionDenied):
        services.finance_approval_records(actor)
    view = grant_operation(person, "integration.view_finance_approval", "all")
    assert services.finance_approval_records(actor)["count"] == 1
    view.delete()
    with pytest.raises(PermissionDenied):
        services.finance_approval_records(actor)
    assert read.pk


def test_finance_http_contract_does_not_accept_arbitrary_fact_creation(
    config, settings, client, monkeypatch
):
    from tests.granular_helpers import grant_operation

    actor, person = granular_actor(settings)
    grant_operation(person, "integration.view_finance_approval", "all")
    grant_operation(person, "integration.read_finance_approval", "all")
    job = observe()
    settings.SESSION_COOKIE_SECURE = False
    client.force_login(actor)
    session = client.session
    session["iam_auth_version"] = actor.auth_version
    from modules.iam.models import FeishuIdentity

    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session.save()
    url = "/api/v1/integrations/finance-approvals"
    page = client.get(url)
    assert page.status_code == 200, page.content
    assert page.json()["summary"]["EXPENSE_CLAIM"] == 1
    assert page.json()["connection"]["state"] == "UNVERIFIED"
    assert client.get(f"{url}/{job.record_id}").status_code == 200
    import io

    from django.http import FileResponse

    calls = []

    def downloaded(request_actor, record_id, attachment_index):
        calls.append((request_actor.pk, record_id, attachment_index))
        return FileResponse(
            io.BytesIO(b"verified-file"), as_attachment=True, filename="attachment.bin"
        )

    monkeypatch.setattr(services, "finance_approval_attachment", downloaded)
    download = client.get(f"{url}/{job.record_id}/attachments/0")
    assert download.status_code == 200
    assert b"".join(download.streaming_content) == b"verified-file"
    assert calls == [(actor.pk, job.record_id, 0)]
    denied = client.post(
        url,
        data=json.dumps({"conclusion": "APPROVED", "approved_amount": "9999"}),
        content_type="application/json",
    )
    assert denied.status_code in {404, 405}
    payload = {"version": job.record.version, "idempotency_key": "http-retry"}
    retry = client.post(
        f"{url}/{job.record_id}/retry", data=json.dumps(payload), content_type="application/json"
    )
    assert retry.status_code == 202, retry.content
    assert (
        client.post(
            f"{url}/{job.record_id}/retry",
            data=json.dumps(payload),
            content_type="application/json",
        ).json()["id"]
        == retry.json()["id"]
    )
    no_money()


@pytest.mark.parametrize(
    "grants,expected",
    [
        ([], (False, False)),
        (["view_finance_approval"], (True, False)),
        (["read_finance_approval"], (False, False)),
        (["view_finance_approval", "read_finance_approval"], (True, True)),
        (["view_settlement", "manage_settlement", "view_approval_events"], (False, False)),
    ],
)
def test_legacy_capabilities_project_only_explicit_finance_approval_grants(grants, expected):
    from modules.annotation.services import capabilities

    user = get_user_model().objects.create_user(username="legacy-capabilities")
    for code in grants:
        user.user_permissions.add(Permission.objects.get(codename=code))
    operations = capabilities(user)["operations"]
    assert (
        operations["integration.view_finance_approval"],
        operations["integration.read_finance_approval"],
    ) == expected


@pytest.mark.django_db(transaction=True)
def test_concurrent_workers_read_and_apply_one_job_exactly_once(config, monkeypatch):
    from threading import Event

    monkeypatch.setattr(reads, "_enqueue", lambda job_id: None)
    job = observe()
    started, release = Event(), Event()
    calls = []

    def fetch(**kwargs):
        calls.append(kwargs)
        started.set()
        assert release.wait(timeout=10)
        return facts()

    monkeypatch.setattr(
        "modules.integration.use_cases.finance_approval_source.read_finance_approval_snapshot",
        fetch,
    )

    def process():
        close_old_connections()
        try:
            services.process_finance_approval_read_job(job.pk)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(process)
        assert started.wait(timeout=10)
        second = pool.submit(process)
        second.result(timeout=10)
        release.set()
        first.result(timeout=10)
    job.refresh_from_db()
    assert job.state == "SUCCEEDED" and job.attempt_count == 1 and len(calls) == 1
    assert job.record.approved_amount == Decimal("1200.00")
    no_money()


@pytest.mark.parametrize("pause", ["read_enabled", "approval_enabled", "secret"])
def test_pausing_source_reads_preserves_authorized_finance_history(
    config, actor, monkeypatch, settings, pause
):
    read = verified_facts(settings)
    job = observe()
    source(monkeypatch, read)
    services.process_finance_approval_read_job(job.pk)
    row = FinanceApprovalRecord.objects.get(pk=job.record_id)
    if pause == "secret":
        settings.FEISHU_FINANCE_APP_SECRET = ""
    else:
        setattr(config, pause, False)
        config.save(update_fields=[pause])
    page = services.finance_approval_records(actor)
    assert page["count"] == 1
    assert page["items"][0]["approved_amount"] == "1200.00"
    assert page["items"][0]["can_retry"] is False
    assert page["connection"]["state"] == "NOT_CONFIGURED"
    detail = services.finance_approval_detail(actor, row.pk)
    assert detail["application"]["reason"] == facts()["application"]["reason"]
    assert detail["application"]["source_fields_status"] == "unavailable"
    assert "fields" not in detail["application"]
    assert detail["attachments"][0]["source_reference"] == "opaque-file-token"
    with pytest.raises(HttpError, match="飞书审批实例或读取配置待核实"):
        services.retry_finance_approval_read(
            actor, row.pk, {"version": row.version, "idempotency_key": "source-paused"}
        )
    assert FinanceApprovalReadJob.objects.count() == 1
    no_money()


def test_attachment_download_reauthorizes_without_mutating_facts(
    config, actor, settings, monkeypatch
):
    from modules.integration.use_cases import finance_approval_downloads as downloads
    from test_finance_source_review import normalized_record

    row, src = normalized_record(settings, config)
    monkeypatch.setattr(downloads.FeishuFinanceApprovalClient, "fetch_instance", lambda *args: src)
    monkeypatch.setattr(downloads, "download_attachment_bytes", lambda value: b"test-file")
    response = downloads.finance_approval_attachment(actor, row.pk, 0)
    assert b"".join(response.streaming_content) == b"test-file"
    assert response["Cache-Control"] == "no-store, private"
    assert "secret" not in str(response.headers)
    actor.user_permissions.clear()
    with pytest.raises(PermissionDenied):
        downloads.finance_approval_attachment(actor, row.pk, 0)
    row.refresh_from_db()
    assert row.read_status == "PENDING" and row.version == 1


def test_attachment_source_failure_preserves_saved_record(config, actor, settings, monkeypatch):
    from modules.integration.use_cases import finance_approval_downloads as downloads
    from test_finance_source_review import normalized_record

    row, _ = normalized_record(settings, config)
    before = row.application

    def unavailable(*args):
        raise FinanceApprovalSourceError("finance_approval_rejected")

    monkeypatch.setattr(downloads.FeishuFinanceApprovalClient, "fetch_instance", unavailable)
    with pytest.raises(HttpError, match="暂不可下载"):
        downloads.finance_approval_attachment(actor, row.pk, 0)
    row.refresh_from_db()
    assert row.application == before and row.version == 1


@pytest.mark.parametrize("change", ["permission", "config", "version"])
def test_download_discards_bytes_if_access_changes_during_source_request(
    config, actor, settings, monkeypatch, change
):
    from modules.integration.use_cases import finance_approval_downloads as downloads
    from test_finance_source_review import normalized_record

    row, src = normalized_record(settings, config)
    monkeypatch.setattr(downloads.FeishuFinanceApprovalClient, "fetch_instance", lambda *args: src)

    def fetch(value):
        if change == "permission":
            actor.user_permissions.clear()
        elif change == "config":
            config.read_enabled = False
            config.save(update_fields=["read_enabled"])
        else:
            FinanceApprovalRecord.objects.filter(pk=row.pk).update(version=2)
        return b"must-not-be-disclosed"

    monkeypatch.setattr(downloads, "download_attachment_bytes", fetch)
    with pytest.raises(PermissionDenied if change == "permission" else HttpError):
        downloads.finance_approval_attachment(actor, row.pk, 0)
    no_money()


def test_attachment_download_sanitizes_filename_and_preserves_safe_extension(
    config, actor, settings, monkeypatch
):
    from modules.integration.use_cases import finance_approval_downloads as downloads
    from test_finance_source_review import normalized_record

    row, src = normalized_record(settings, config)
    monkeypatch.setattr(downloads.FeishuFinanceApprovalClient, "fetch_instance", lambda *args: src)
    monkeypatch.setattr(downloads, "download_attachment_bytes", lambda value: b"test-pdf")

    row.attachments[0]["name"] = "结算单_2026.pdf"
    row.save(update_fields=["attachments"])
    response = downloads.finance_approval_attachment(actor, row.pk, 0)
    disposition = response["Content-Disposition"]
    assert "结算单_2026.pdf" in disposition or "%E7%BB%93%E7%AE%97" in disposition
    assert ".pdf" in disposition

    row.attachments[0]["name"] = "../../evil.exe"
    row.save(update_fields=["attachments"])
    unsafe = downloads.finance_approval_attachment(actor, row.pk, 0)
    assert f"approval-{row.pk}-attachment-1.bin" in unsafe["Content-Disposition"]


def test_reversion_seen_in_detail_must_survive_stale_manual_retry(config, actor, monkeypatch):
    def refresh(snapshot, key):
        action = services.retry_finance_approval_read(
            actor, row.pk, {"version": row.version, "idempotency_key": key}
        )
        source(monkeypatch, snapshot)
        services.process_finance_approval_read_job(action["id"])
        row.refresh_from_db()

    job = observe(version=1000)
    source(monkeypatch, facts(source_end_time=1000))
    services.process_finance_approval_read_job(job.pk)
    row = job.record
    row.refresh_from_db()
    assert services.finance_approval_payment_summary(actor)["unpaid_amount"] == "1200.00"
    # No withdrawal notification was delivered. A subsequent manual read is the proof.
    refresh(
        facts(
            conclusion="REVERTED",
            approved_amount=None,
            source_end_time=2000,
            application={"source_status": "APPROVED", "reverted": True},
        ),
        "withdrawn",
    )
    assert row.conclusion == "REVERTED" and row.read_status == "READ"
    assert services.finance_approval_payment_summary(actor)["unpaid_amount"] == "0.00"
    refresh(facts(source_end_time=1000), "lagging-detail")
    result = services.finance_approval_payment_summary(actor)
    targets = services.list_finance_payment_targets(actor)["total"]
    assert (result["unpaid_amount"], targets) == ("0.00", 0), (
        row.conclusion,
        row.read_status,
        result["unpaid_amount"],
        targets,
    )
    assert row.conclusion == "REVERTED"
    # A lagging withdrawal must not lower the confirmed source time either.
    refresh(
        facts(conclusion="REVERTED", approved_amount=None, source_end_time=1200), "older-withdrawal"
    )
    refresh(facts(source_end_time=1500), "older-approval")
    assert row.conclusion == "REVERTED"
    refresh(facts(source_end_time=3000), "later-approval")
    assert row.conclusion == "APPROVED"


def test_older_approval_detail_does_not_change_payment(config, actor, monkeypatch):
    first = observe(version=3000)
    source(monkeypatch, facts("120.00", source_end_time=3000))
    services.process_finance_approval_read_job(first.pk)
    record = first.record

    def refresh(amount, end, key):
        record.refresh_from_db()
        job = services.retry_finance_approval_read(
            actor, record.pk, {"version": record.version, "idempotency_key": key}
        )
        source(monkeypatch, facts(amount, source_end_time=end))
        services.process_finance_approval_read_job(job["id"])
        return record.read_jobs.get(pk=job["id"])

    assert refresh("120.00", 900, "same-payment").state == "SUCCEEDED"
    stale = refresh("1200.00", 1000, "older")
    assert stale.error_code == "finance_approval_stale_detail" and stale.next_attempt_at
    assert services.finance_approval_payment_summary(actor)["unpaid_amount"] == "120.00"
    assert refresh("200.00", 4000, "newer").state == "SUCCEEDED"
    assert services.finance_approval_payment_summary(actor)["unpaid_amount"] == "200.00"


@pytest.mark.parametrize("timestamp", [0, None])
def test_withdrawal_without_completion_time_blocks_stale_payment(
    config, actor, monkeypatch, timestamp
):
    first = observe(version=1000)
    source(monkeypatch, facts(source_end_time=1000))
    services.process_finance_approval_read_job(first.pk)
    record = first.record
    for key, detail in [
        ("cancel", facts(conclusion="REVERTED", approved_amount=None, source_end_time=timestamp)),
        ("older", facts(source_end_time=1000)),
    ]:
        record.refresh_from_db()
        job = services.retry_finance_approval_read(
            actor, record.pk, {"version": record.version, "idempotency_key": key}
        )
        source(monkeypatch, detail)
        services.process_finance_approval_read_job(job["id"])
        assert services.finance_approval_payment_summary(actor)["unpaid_amount"] == "0.00"
        assert services.list_finance_payment_targets(actor)["total"] == 0
