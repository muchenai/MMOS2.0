"""Synthetic-only contract sync coordination tests."""

import pytest

from test_contract_projection import source as source

pytestmark = pytest.mark.django_db


def test_manual_sync_idempotent_and_claim_assigns_new_generation(source, settings):
    from granular_helpers import create_ready_actor
    from modules.integration import services

    assert hasattr(services, "request_contract_sync"), "contract request service missing"
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    first = services.request_contract_sync(actor, source.pk, "request-1")
    again = services.request_contract_sync(actor, source.pk, "request-1")
    assert first.pk == again.pk
    assert first.state == "PENDING"
    assert hasattr(services, "claim_contract_sync"), "contract claim service missing"
    claimed = services.claim_contract_sync(first.pk)
    assert claimed.pk == first.pk
    assert claimed.state == "RUNNING"
    assert claimed.lease_token is not None
    assert claimed.generation > 1
    source.refresh_from_db()
    assert source.generation == claimed.generation


def test_human_retry_reuses_failed_job_with_separate_authorization(source, settings):
    from granular_helpers import create_ready_actor
    from modules.integration import services

    assert hasattr(services, "retry_contract_sync"), "contract retry service missing"
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    job = services.request_contract_sync(actor, source.pk, "original")
    job.state = "FAILED"
    job.attempt_count = 4
    job.save(update_fields=["state", "attempt_count"])
    retried = services.retry_contract_sync(actor, job.pk, "retry-1")
    assert retried.pk == job.pk
    assert retried.state == "PENDING"
    assert retried.attempt_count == 0
    assert services.retry_contract_sync(actor, job.pk, "retry-1").pk == job.pk
    with pytest.raises(ValueError, match="contract_retry_invalid"):
        services.retry_contract_sync(actor, job.pk, "retry-2")


def test_provision_uses_server_metadata_and_starts_schedule_disabled(source, settings, monkeypatch):
    from granular_helpers import create_ready_actor
    from modules.integration import services
    from modules.integration.use_cases import contract_configuration

    assert hasattr(services, "provision_contract_source"), "contract provision service missing"
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()

    class Client:
        def __init__(self, coordinates):
            assert coordinates.app_profile == "finance"

        def metadata(self, mapping):
            return {
                value: {"name": key, "type": 1, "result_type": None}
                for key, value in mapping.items()
            }

    monkeypatch.setattr(contract_configuration, "ContractClient", Client)
    # Single-config provisioning is exercised with no active configuration.
    services.delete_contract_source(actor, source.pk, expected_version=1)
    created = services.provision_contract_source(
        actor,
        company_id=source.company_id,
        tenant_key="tenant",
        app_id="finance-app",
        base_id="base2",
        table_id="table2",
        view_id="view2",
        field_mapping={"合同名称": "field1"},
    )
    assert created.sync_enabled is False
    assert created.schema_digest != ""
    assert created.field_mapping == {"合同名称": "field1"}


def test_configuration_does_not_trust_client_digest(source, settings, monkeypatch):
    from granular_helpers import create_ready_actor
    from modules.integration import services
    from modules.integration.use_cases import contract_configuration

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()

    class Client:
        def __init__(self, coordinates):
            pass

        def metadata(self, mapping):
            return {
                value: {"name": key, "type": 1, "result_type": None}
                for key, value in mapping.items()
            }

    monkeypatch.setattr(contract_configuration, "ContractClient", Client)
    updated = services.configure_contract_source(
        actor,
        source.pk,
        expected_version=1,
        field_mapping={"合同名称": "a"},
        sync_enabled=False,
        weekday=None,
        scheduled_time=None,
    )
    assert updated.schema_digest != "a" * 64


def test_partial_retry_updates_corrected_row_and_fences_old_lease(source, settings):
    from granular_helpers import create_ready_actor
    from modules.annotation.models import ContractReadRecord
    from modules.integration import services

    assert hasattr(services, "publish_contract_sync_row"), "contract publish service missing"
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    job = services.request_contract_sync(actor, source.pk, "scan")
    attempt = services.claim_contract_sync(job.pk)
    old_token = attempt.lease_token
    services.publish_contract_sync_row(job.pk, old_token, "row", {"合同名称": "first"})
    services.finish_contract_sync(
        job.pk, old_token, complete=False, error_code="contract_source_unavailable"
    )
    services.retry_contract_sync(actor, job.pk, "retry")
    next_attempt = services.claim_contract_sync(job.pk)
    assert next_attempt.generation > attempt.generation
    with pytest.raises(ValueError, match="contract_lease_invalid"):
        services.publish_contract_sync_row(job.pk, old_token, "row", {"合同名称": "stale"})
    services.publish_contract_sync_row(
        job.pk, next_attempt.lease_token, "row", {"合同名称": "corrected"}
    )
    services.finish_contract_sync(job.pk, next_attempt.lease_token, complete=True)
    job.refresh_from_db()
    assert job.state == "SUCCEEDED"
    assert ContractReadRecord.objects.get().snapshot["合同名称"] == "corrected"
    assert (job.created_count, job.updated_count, job.unchanged_count) == (1, 0, 0)


def test_partial_row_preserves_prior_and_does_not_mark_missing(source, settings):
    from granular_helpers import create_ready_actor
    from modules.annotation.models import ContractReadRecord
    from modules.annotation.services import apply_contract_source_row
    from modules.integration import services
    from modules.integration.use_cases.contract_fields import field_status

    assert hasattr(services, "record_contract_sync_error"), "row error service missing"
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    for record in ("bad", "absent"):
        apply_contract_source_row(
            source.pk, record, 1, {"合同名称": "last good"}, field_status(source.field_mapping)
        )
    job = services.request_contract_sync(actor, source.pk, "partial")
    attempt = services.claim_contract_sync(job.pk)
    services.record_contract_sync_error(
        job.pk, attempt.lease_token, "bad", "contract_value_invalid", "合同名称"
    )
    services.finish_contract_sync(job.pk, attempt.lease_token, complete=True)
    job.refresh_from_db()
    assert job.state == "PARTIAL"
    assert job.failed_count == 1
    assert list(ContractReadRecord.objects.values_list("missing_from_scan", flat=True)) == [
        False,
        False,
    ]
    assert (
        ContractReadRecord.objects.get(source_record_id="bad").snapshot["合同名称"] == "last good"
    )


def test_retry_cannot_overwrite_a_newer_completed_job(source, settings):
    from granular_helpers import create_ready_actor
    from modules.integration import services

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    old = services.request_contract_sync(actor, source.pk, "old")
    attempt = services.claim_contract_sync(old.pk)
    services.finish_contract_sync(
        old.pk, attempt.lease_token, complete=False, error_code="contract_source_unavailable"
    )
    newer = services.request_contract_sync(actor, source.pk, "new")
    newer_attempt = services.claim_contract_sync(newer.pk)
    services.finish_contract_sync(newer.pk, newer_attempt.lease_token, complete=True)
    with pytest.raises(ValueError, match="contract_retry_invalid"):
        services.retry_contract_sync(actor, old.pk, "retry-old")


def test_execution_reads_pages_and_only_full_scan_marks_missing(source, settings, monkeypatch):
    from granular_helpers import create_ready_actor
    from modules.annotation.models import ContractReadRecord
    from modules.annotation.services import apply_contract_source_row
    from modules.integration import services
    from modules.integration.feishu.contract_values import metadata_digest
    from modules.integration.use_cases import contract_sync
    from modules.integration.use_cases.contract_fields import field_status

    assert hasattr(services, "execute_contract_sync"), "contract worker service missing"
    source.field_mapping = {"合同名称": "a"}
    schema = {"a": {"name": "Name", "type": 1, "result_type": None}}
    source.schema_digest = metadata_digest(schema)
    source.save(update_fields=["field_mapping", "schema_digest"])
    apply_contract_source_row(
        source.pk, "old", 1, {"合同名称": "old"}, field_status(source.field_mapping)
    )

    class Client:
        def __init__(self, source):
            pass

        def metadata(self, mapping):
            return schema

        def records(self, mapping, active_schema):
            yield [("new", {"合同名称": "new"})]

    monkeypatch.setattr(contract_sync, "ContractClient", Client)
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    job = services.request_contract_sync(actor, source.pk, "execute")
    services.execute_contract_sync(job.pk)
    job.refresh_from_db()
    assert job.state == "SUCCEEDED"
    assert ContractReadRecord.objects.get(source_record_id="old").missing_from_scan
    assert not ContractReadRecord.objects.get(source_record_id="new").missing_from_scan


def test_rebound_field_name_does_not_publish_page(source, settings, monkeypatch):
    from granular_helpers import create_ready_actor
    from modules.annotation.models import ContractReadRecord
    from modules.annotation.services import apply_contract_source_row
    from modules.integration import services
    from modules.integration.feishu.contract_values import metadata_digest
    from modules.integration.use_cases import contract_sync
    from modules.integration.use_cases.contract_fields import field_status

    source.field_mapping = {"合同名称": "a"}
    schema = {"a": {"name": "Name", "type": 1, "result_type": None}}
    source.schema_digest = metadata_digest(schema)
    source.save(update_fields=["field_mapping", "schema_digest"])
    apply_contract_source_row(
        source.pk, "row", 1, {"合同名称": "last good"}, field_status(source.field_mapping)
    )

    class Client:
        def __init__(self, source):
            self.calls = 0

        def metadata(self, mapping):
            self.calls += 1
            if self.calls > 1:
                raise ValueError("contract_metadata_invalid")
            return schema

        def records(self, mapping, active_schema):
            yield [("row", {"合同名称": "wrong associated value"})]

    monkeypatch.setattr(contract_sync, "ContractClient", Client)
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    job = services.request_contract_sync(actor, source.pk, "rebind")
    services.execute_contract_sync(job.pk)
    row = ContractReadRecord.objects.get(source_record_id="row")
    assert row.snapshot["合同名称"] == "last good"
    assert not row.missing_from_scan


def test_weekly_tick_is_idempotent_and_disabled_by_default(source, settings):
    from datetime import UTC, datetime, time

    from modules.integration import services
    from modules.integration.models import ContractSyncJob

    assert hasattr(services, "schedule_contract_syncs"), "contract scheduler missing"
    now = datetime(2026, 11, 3, 1, 0, tzinfo=UTC)
    services.schedule_contract_syncs(now=now)
    assert ContractSyncJob.objects.count() == 0
    source.sync_enabled = True
    source.weekday = 1
    source.scheduled_time = time(8, 30)
    source.save(update_fields=["sync_enabled", "weekday", "scheduled_time"])
    services.schedule_contract_syncs(now=now)
    services.schedule_contract_syncs(now=now)
    assert ContractSyncJob.objects.count() == 1
    assert ContractSyncJob.objects.get().state == "PENDING"


def test_recovery_dispatches_durable_pending_when_due(source, settings, monkeypatch):
    from granular_helpers import create_ready_actor
    from modules.integration import services
    from modules.integration.use_cases import contract_sync

    assert hasattr(services, "recover_contract_syncs"), "contract recovery missing"
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    job = services.request_contract_sync(actor, source.pk, "pending")
    dispatched = []
    monkeypatch.setattr(contract_sync, "_dispatch", lambda job_id: dispatched.append(job_id))
    monkeypatch.setattr(contract_sync.transaction, "on_commit", lambda callback: callback())
    services.recover_contract_syncs()
    assert dispatched == [job.pk]


def test_sync_status_is_scoped_and_has_bounded_safe_diagnostics(source, settings):
    from granular_helpers import create_ready_actor
    from modules.integration import services

    assert hasattr(services, "get_contract_sync_status"), "sync status service missing"
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    job = services.request_contract_sync(actor, source.pk, "diagnostics")
    attempt = services.claim_contract_sync(job.pk)
    services.record_contract_sync_error(
        job.pk, attempt.lease_token, "row1", "contract_value_invalid", "合同名称"
    )
    services.finish_contract_sync(job.pk, attempt.lease_token, complete=True)
    status = services.get_contract_sync_status(actor, job.pk)
    assert status["state"] == "PARTIAL"
    assert status["diagnostics"] == [
        {"source_record_id": "row1", "code": "contract_value_invalid", "field": "合同名称"}
    ]
    assert status["diagnostics_total"] == 1
    assert status["diagnostics_truncated"] is False
    assert status["can_retry"] is True


def test_expired_exhausted_worker_keeps_published_counts(source, settings):
    from datetime import timedelta

    from django.utils import timezone

    from granular_helpers import create_ready_actor
    from modules.integration import services

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    job = services.request_contract_sync(actor, source.pk, "exhausted")
    attempt = services.claim_contract_sync(job.pk)
    services.publish_contract_sync_row(job.pk, attempt.lease_token, "row", {"合同名称": "good"})
    attempt.attempt_count = 4
    attempt.lease_until = timezone.now() - timedelta(seconds=1)
    attempt.save(update_fields=["attempt_count", "lease_until"])
    assert services.claim_contract_sync(job.pk) is None
    job.refresh_from_db()
    assert job.state == "PARTIAL"
    assert job.error_code == "contract_retries_exhausted"
    assert job.created_count == 1


def test_second_page_failure_keeps_first_and_does_not_mark_missing(source, settings, monkeypatch):
    from granular_helpers import create_ready_actor
    from modules.annotation.models import ContractReadRecord
    from modules.annotation.services import apply_contract_source_row
    from modules.integration import services
    from modules.integration.feishu.contract_client import ContractClientError
    from modules.integration.feishu.contract_values import metadata_digest
    from modules.integration.use_cases import contract_sync
    from modules.integration.use_cases.contract_fields import field_status

    source.field_mapping = {"合同名称": "a"}
    schema = {"a": {"name": "Name", "type": 1, "result_type": None}}
    source.schema_digest = metadata_digest(schema)
    source.save(update_fields=["field_mapping", "schema_digest"])
    apply_contract_source_row(
        source.pk, "old", 1, {"合同名称": "old"}, field_status(source.field_mapping)
    )

    class Client:
        def __init__(self, source):
            pass

        def metadata(self, mapping):
            return schema

        def records(self, mapping, active_schema):
            yield [("new", {"合同名称": "new"})]
            raise ContractClientError("contract_source_unavailable")

    monkeypatch.setattr(contract_sync, "ContractClient", Client)
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    job = services.request_contract_sync(actor, source.pk, "page-failure")
    services.execute_contract_sync(job.pk)
    job.refresh_from_db()
    assert job.state == "PENDING"
    assert job.created_count == 1
    assert ContractReadRecord.objects.get(source_record_id="new").snapshot["合同名称"] == "new"
    assert not ContractReadRecord.objects.get(source_record_id="old").missing_from_scan


def test_source_list_is_company_scoped_and_exposes_mapping_status(source, settings):
    from granular_helpers import create_ready_actor
    from modules.integration import services

    assert hasattr(services, "list_contract_sources"), "contract source list missing"
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    rows = services.list_contract_sources(actor)
    assert len(rows) == 1
    assert rows[0]["id"] == source.pk
    assert rows[0]["field_status"]["合同月数"]["status"] == "source_unavailable"
    assert rows[0]["sync_enabled"] is False


def test_sync_receipt_rechecks_permission_after_revocation(source, settings):
    from django.core.exceptions import PermissionDenied

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.iam.finance_field_catalog import FINANCE_WORKSPACE
    from modules.integration import services

    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    person.company = source.company
    person.save(update_fields=["company"])
    grant_operation(person, FINANCE_WORKSPACE)
    grant = grant_operation(person, "integration.sync_contracts")
    job = services.request_contract_sync(actor, source.pk, "revoked")
    grant.is_active = False
    grant.save(update_fields=["is_active"])
    with pytest.raises(PermissionDenied):
        services.request_contract_sync(actor, source.pk, "revoked")
    assert job.state == "PENDING"


def test_preflight_uses_metadata_but_does_not_create_source(source, settings, monkeypatch):
    from granular_helpers import create_ready_actor
    from modules.integration import services
    from modules.integration.models import ContractSource
    from modules.integration.use_cases import contract_configuration

    assert hasattr(services, "preflight_contract_source"), "source preflight service missing"
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()

    class Client:
        def __init__(self, coordinates):
            pass

        def metadata(self, mapping):
            return {
                value: {"name": key, "type": 1, "result_type": None}
                for key, value in mapping.items()
            }

    monkeypatch.setattr(contract_configuration, "ContractClient", Client)
    result = services.preflight_contract_source(
        actor,
        company_id=source.company_id,
        tenant_key="tenant",
        app_id="finance-app",
        base_id="base2",
        table_id="table2",
        view_id="view2",
        field_mapping={"合同名称": "field1"},
    )
    assert result["field_status"]["合同月数"]["status"] == "source_unavailable"
    assert len(result["schema_digest"]) == 64
    assert ContractSource.objects.count() == 1


def test_sync_request_is_audited_once(source, settings):
    from granular_helpers import create_ready_actor
    from modules.audit.models import BusinessOperation
    from modules.integration import services

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    job = services.request_contract_sync(actor, source.pk, "audit-key")
    services.request_contract_sync(actor, source.pk, "audit-key")
    audit = BusinessOperation.objects.filter(action="contract_sync.requested")
    assert audit.count() == 1
    assert audit.get().after["job_id"] == str(job.pk)


def test_config_rejects_identity_change_during_metadata_fetch(source, settings, monkeypatch):
    from granular_helpers import create_ready_actor
    from modules.integration import services
    from modules.integration.models import ContractSource
    from modules.integration.use_cases import contract_configuration

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()

    class Client:
        def __init__(self, row):
            pass

        def metadata(self, mapping):
            ContractSource.objects.filter(pk=source.pk).update(table_id="different_table")
            return {
                value: {"name": key, "type": 1, "result_type": None}
                for key, value in mapping.items()
            }

    monkeypatch.setattr(contract_configuration, "ContractClient", Client)
    with pytest.raises(ValueError, match="contract_configuration_invalid"):
        services.configure_contract_source(
            actor,
            source.pk,
            expected_version=1,
            field_mapping={"合同名称": "a"},
            sync_enabled=False,
            weekday=None,
            scheduled_time=None,
        )


def test_history_list_requires_history_permission_and_has_receipts(source, settings):
    from granular_helpers import create_ready_actor
    from modules.integration import services

    assert hasattr(services, "list_contract_sync_jobs"), "sync history list missing"
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    job = services.request_contract_sync(actor, source.pk, "history")
    rows = services.list_contract_sync_jobs(actor, source.pk)
    assert [row["id"] for row in rows] == [str(job.pk)]
    assert services.list_contract_sync_sources(actor)[0]["id"] == source.pk


def test_human_retry_requires_independent_permission_each_time(source, settings):
    from django.core.exceptions import PermissionDenied

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.iam.finance_field_catalog import FINANCE_WORKSPACE
    from modules.integration import services

    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    person.company = source.company
    person.save(update_fields=["company"])
    grant_operation(person, FINANCE_WORKSPACE)
    grant_operation(person, "integration.sync_contracts")
    job = services.request_contract_sync(actor, source.pk, "independent")
    attempt = services.claim_contract_sync(job.pk)
    services.finish_contract_sync(
        job.pk, attempt.lease_token, complete=False, error_code="contract_source_unavailable"
    )
    with pytest.raises(PermissionDenied):
        services.retry_contract_sync(actor, job.pk, "retry")
    retry_grant = grant_operation(person, "integration.retry_contract_sync")
    assert services.retry_contract_sync(actor, job.pk, "retry").pk == job.pk
    retry_grant.is_active = False
    retry_grant.save(update_fields=["is_active"])
    with pytest.raises(PermissionDenied):
        services.retry_contract_sync(actor, job.pk, "retry")


def test_broker_failure_keeps_pending_for_recovery(source, settings, monkeypatch):
    from granular_helpers import create_ready_actor
    from modules.integration import services, tasks
    from modules.integration.use_cases import contract_sync

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    monkeypatch.setattr(contract_sync.transaction, "on_commit", lambda callback: callback())

    def broken(*args, **kwargs):
        raise RuntimeError("synthetic broker secret")

    monkeypatch.setattr(tasks.execute_contract_sync_task, "delay", broken)
    job = services.request_contract_sync(actor, source.pk, "broker")
    job.refresh_from_db()
    assert job.state == "PENDING"
    delivered = []
    monkeypatch.setattr(
        tasks.execute_contract_sync_task, "delay", lambda job_id: delivered.append(job_id)
    )
    services.recover_contract_syncs()
    assert delivered == [str(job.pk)]


def test_duplicate_rows_count_once_and_conflicts_cannot_overwrite(source, settings):
    from granular_helpers import create_ready_actor
    from modules.annotation.models import ContractReadRecord
    from modules.integration import services

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    job = services.request_contract_sync(actor, source.pk, "duplicates")
    attempt = services.claim_contract_sync(job.pk)
    services.publish_contract_sync_row(job.pk, attempt.lease_token, "row", {"合同名称": "first"})
    services.publish_contract_sync_row(job.pk, attempt.lease_token, "row", {"合同名称": "first"})
    services.publish_contract_sync_row(
        job.pk, attempt.lease_token, "row", {"合同名称": "different"}
    )
    services.finish_contract_sync(job.pk, attempt.lease_token, complete=True)
    job.refresh_from_db()
    assert job.state == "PARTIAL"
    assert job.failed_count == 1
    assert ContractReadRecord.objects.count() == 1
    assert ContractReadRecord.objects.get().snapshot["合同名称"] == "first"


def test_sync_company_scope_denies_foreign_source(source, settings):
    from django.core.exceptions import PermissionDenied

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.integration import services
    from modules.organization.models import Organization

    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    person.company = Organization.objects.create(
        organization_code="foreign-contract", organization_name="Other", organization_type="COMPANY"
    )
    person.save(update_fields=["company"])
    grant_operation(person, "integration.sync_contracts")
    with pytest.raises(PermissionDenied):
        services.request_contract_sync(actor, source.pk, "foreign")


def test_status_reports_diagnostic_truncation(source, settings):
    from granular_helpers import create_ready_actor
    from modules.integration import services
    from modules.integration.models import ContractSyncReceipt

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    job = services.request_contract_sync(actor, source.pk, "many-errors")
    attempt = services.claim_contract_sync(job.pk)
    ContractSyncReceipt.objects.bulk_create(
        [
            ContractSyncReceipt(
                job=job,
                source_record_id=f"row{i}",
                seen_attempt=attempt.attempt_serial,
                outcome="error",
                error_code="contract_value_invalid",
                error_field="合同名称",
            )
            for i in range(105)
        ]
    )
    services.finish_contract_sync(job.pk, attempt.lease_token, complete=True)
    result = services.get_contract_sync_status(actor, job.pk)
    assert result["diagnostics_total"] == 105
    assert len(result["diagnostics"]) == 100
    assert result["diagnostics_truncated"] is True


def test_duplicate_source_is_a_sanitized_error(source, settings, monkeypatch):
    from granular_helpers import create_ready_actor
    from modules.integration import services
    from modules.integration.use_cases import contract_configuration

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()

    class Client:
        def __init__(self, coordinates):
            pass

        def metadata(self, mapping):
            return {
                value: {"name": key, "type": 1, "result_type": None}
                for key, value in mapping.items()
            }

    monkeypatch.setattr(contract_configuration, "ContractClient", Client)
    with pytest.raises(ValueError, match="contract_source_exists"):
        services.provision_contract_source(
            actor,
            company_id=source.company_id,
            tenant_key=source.tenant_key,
            app_id=source.app_id,
            base_id=source.base_id,
            table_id=source.table_id,
            view_id=source.view_id,
            field_mapping={"合同名称": "a"},
        )


def test_retry_keeps_cumulative_effects_and_separate_error_history(source, settings):
    from datetime import timedelta

    from django.utils import timezone

    from granular_helpers import create_ready_actor
    from modules.integration import services

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    job = services.request_contract_sync(actor, source.pk, "history-retry")
    first = services.claim_contract_sync(job.pk)
    services.publish_contract_sync_row(job.pk, first.lease_token, "good", {"合同名称": "good"})
    services.record_contract_sync_error(
        job.pk, first.lease_token, "bad", "contract_value_invalid", "合同名称"
    )
    services.finish_contract_sync(
        job.pk,
        first.lease_token,
        complete=False,
        error_code="contract_source_unavailable",
        retryable=True,
    )
    job.refresh_from_db()
    job.next_attempt_at = timezone.now() - timedelta(seconds=1)
    job.save(update_fields=["next_attempt_at"])
    second = services.claim_contract_sync(job.pk)
    services.finish_contract_sync(
        job.pk, second.lease_token, complete=False, error_code="contract_source_invalid"
    )
    job.refresh_from_db()
    status = services.get_contract_sync_status(actor, job.pk)
    assert job.state == "PARTIAL"
    assert job.created_count == 1
    assert status["diagnostics_total"] == 0
    assert status["history_diagnostics_total"] == 1
    assert status["history_diagnostics"][0]["source_record_id"] == "bad"
    services.retry_contract_sync(actor, job.pk, "repair")
    third = services.claim_contract_sync(job.pk)
    services.publish_contract_sync_row(job.pk, third.lease_token, "good", {"合同名称": "good"})
    services.publish_contract_sync_row(job.pk, third.lease_token, "bad", {"合同名称": "repaired"})
    services.finish_contract_sync(job.pk, third.lease_token, complete=True)
    job.refresh_from_db()
    status = services.get_contract_sync_status(actor, job.pk)
    assert job.state == "SUCCEEDED"
    assert job.failed_count == 0
    assert status["diagnostics_total"] == 0
    assert status["history_diagnostics_total"] == 1
    assert job.created_count == 2


def test_scheduler_cursor_eventually_reaches_sources_past_first_batch(source, monkeypatch):
    from datetime import UTC, datetime, time

    from modules.integration import services
    from modules.integration.models import ContractSource, ContractSyncJob
    from modules.integration.use_cases import contract_sync

    monkeypatch.setattr(contract_sync, "_SOURCE_SCAN_LIMIT", 2, raising=False)
    source.sync_enabled = True
    source.weekday = 0
    source.scheduled_time = time(8, 30)
    source.save(update_fields=["sync_enabled", "weekday", "scheduled_time"])
    for index, weekday in ((2, 0), (3, 1)):
        ContractSource.objects.create(
            company=source.company,
            tenant_key=source.tenant_key,
            app_id=source.app_id,
            base_id=source.base_id,
            table_id=f"table{index}",
            view_id=source.view_id,
            field_mapping=source.field_mapping,
            schema_digest=source.schema_digest,
            sync_enabled=True,
            weekday=weekday,
            scheduled_time=time(8, 30),
        )
    now = datetime(2026, 11, 3, 1, 0, tzinfo=UTC)
    assert services.schedule_contract_syncs(now=now) == 0
    assert services.schedule_contract_syncs(now=now) == 1
    assert ContractSyncJob.objects.get().source.table_id == "table3"


def test_existing_current_errors_are_preserved_by_history_migration(source, settings):
    import importlib

    from django.apps import apps

    from granular_helpers import create_ready_actor
    from modules.integration import services
    from modules.integration.models import ContractSyncDiagnostic, ContractSyncReceipt

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    job = services.request_contract_sync(actor, source.pk, "migrate-errors")
    attempt = services.claim_contract_sync(job.pk)
    ContractSyncReceipt.objects.create(
        job=job,
        source_record_id="row",
        seen_attempt=attempt.attempt_serial,
        outcome="error",
        error_code="contract_value_invalid",
        error_field="合同名称",
    )
    migration = importlib.import_module(
        "modules.integration.migrations.0033_contractsyncjob_history_error_count_and_more"
    )
    migration.preserve_current_diagnostics(apps, None)
    job.refresh_from_db()
    assert job.history_error_count == 1
    item = ContractSyncDiagnostic.objects.get(job=job)
    assert (item.source_record_id, item.error_code, item.error_field) == (
        "row",
        "contract_value_invalid",
        "合同名称",
    )
