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
    assert (
        hashlib.sha256(path.read_bytes()).hexdigest()
        == "9e976f527172fc31469fe2aa9e119145edb8019dfcf5e487269fadf3ddbb105e"
    )


def test_one_definition_can_have_multiple_instances_and_event_replays_are_idempotent(config):
    first = observe()
    replay = observe()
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


def test_successful_read_stores_facts_and_connection_evidence(config, actor, monkeypatch):
    job = observe()
    source(monkeypatch)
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


@pytest.mark.django_db(transaction=True)
def test_upgrade_from_applied_0028_preserves_legacy_data_and_permission_ids():
    from django.db.migrations.executor import MigrationExecutor

    before = {
        row.codename: row.pk
        for row in Permission.objects.filter(
            codename__in=["view_finance_approval", "read_finance_approval"]
        )
    }
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    target = [("integration", "0028_finance_approval_record")]
    try:
        executor.migrate(target)
        historical = executor.loader.project_state(target).apps.get_model(
            "integration", "FinanceApprovalRecord"
        )
        old = historical.objects.create(
            approval_type="EXPENSE_CLAIM",
            source_approval_code="LEGACY-UNCLEAR",
            source_instance_code="legacy-instance",
            approved_amount="125.00",
            application={"reason": "原数据"},
            invoice_number="REAL-OLD-NO",
            invoice_confirmed=True,
        )
        pk = old.pk
    finally:
        MigrationExecutor(connection).migrate(latest)
    row = FinanceApprovalRecord.objects.get(pk=pk)
    assert row.approved_amount == Decimal("125.00") and row.application == {"reason": "原数据"}
    assert row.invoice_confirmed is True and row.invoice_number == "REAL-OLD-NO"
    assert row.config_id is row.app_id is row.tenant_key is None
    after = {
        row.codename: row.pk
        for row in Permission.objects.filter(
            codename__in=["view_finance_approval", "read_finance_approval"]
        )
    }
    assert all(after[code] == pk for code, pk in before.items())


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
    job = observe()
    source(monkeypatch)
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
    assert detail["application"] == facts()["application"]
    assert detail["attachments"][0]["source_reference"] == "opaque-file-token"
    with pytest.raises(HttpError, match="来源身份或读取配置"):
        services.retry_finance_approval_read(
            actor, row.pk, {"version": row.version, "idempotency_key": "source-paused"}
        )
    assert FinanceApprovalReadJob.objects.count() == 1
    no_money()


def test_attachment_download_reauthorizes_without_mutating_facts(config, actor, monkeypatch):
    from dataclasses import replace

    from tests.test_finance_approval_normalization import source

    from modules.integration.feishu.finance_approval_attachments import attachment_reference
    from modules.integration.use_cases import finance_approval_downloads as downloads

    url = "https://files.feishu.cn/original.pdf?signature=secret"
    row = FinanceApprovalRecord.objects.create(
        config=config,
        app_id=APP,
        tenant_key=TENANT,
        approval_type="EXPENSE_CLAIM",
        source_approval_code=DEFINITIONS["EXPENSE_CLAIM"],
        source_instance_code="download-instance",
        attachments=[
            {
                "status": "CONTROLLED",
                "source_field_id": "files",
                "source_reference": attachment_reference(url),
            }
        ],
    )
    src = replace(
        source(), form_json=json.dumps([{"id": "files", "type": "attachmentV2", "value": [url]}])
    )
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


def test_attachment_source_failure_preserves_saved_record(config, actor, monkeypatch):
    from modules.integration.use_cases import finance_approval_downloads as downloads

    row = FinanceApprovalRecord.objects.create(
        config=config,
        app_id=APP,
        tenant_key=TENANT,
        approval_type="EXPENSE_CLAIM",
        source_approval_code=DEFINITIONS["EXPENSE_CLAIM"],
        source_instance_code="failed-download",
        attachments=[
            {
                "status": "CONTROLLED",
                "source_field_id": "files",
                "source_reference": "urlsha256-original",
            }
        ],
        application={"reason": "previous facts"},
    )

    def unavailable(*args):
        raise FinanceApprovalSourceError("finance_approval_rejected")

    monkeypatch.setattr(downloads.FeishuFinanceApprovalClient, "fetch_instance", unavailable)
    with pytest.raises(HttpError, match="暂不可下载"):
        downloads.finance_approval_attachment(actor, row.pk, 0)
    row.refresh_from_db()
    assert row.application == {"reason": "previous facts"} and row.version == 1


@pytest.mark.parametrize("change", ["permission", "config", "version"])
def test_download_discards_bytes_if_access_changes_during_source_request(
    config, actor, monkeypatch, change
):
    from types import SimpleNamespace

    from modules.integration.feishu.finance_approval_attachments import attachment_reference
    from modules.integration.use_cases import finance_approval_downloads as downloads

    url = "https://files.feishu.cn/original.pdf?signature=secret"
    row = FinanceApprovalRecord.objects.create(
        config=config,
        app_id=APP,
        tenant_key=TENANT,
        approval_type="EXPENSE_CLAIM",
        source_approval_code=DEFINITIONS["EXPENSE_CLAIM"],
        source_instance_code="slow-download",
        attachments=[
            {
                "status": "CONTROLLED",
                "source_field_id": "files",
                "source_reference": attachment_reference(url),
            }
        ],
    )
    src = SimpleNamespace(
        form_json=json.dumps([{"id": "files", "type": "attachmentV2", "value": [url]}])
    )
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
