"""Real ORM budgets for bounded contract history and fresh capabilities."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.integration import services
from modules.integration.models import ContractSyncDiagnostic, ContractSyncJob, ContractSyncReceipt
from modules.integration.use_cases.contract_sync import _configuration
from test_contract_projection import source as contract_source

source = contract_source

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("size", [10, 50])
def test_contract_history_batches_diagnostics_without_changing_detail(source, settings, size):
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    for index in range(size):
        job = ContractSyncJob.objects.create(
            source=source,
            state="FAILED",
            generation=index + 1,
            mapping_version=1,
            configuration=_configuration(source),
            attempt_serial=2,
            history_error_count=1,
            request_key=f"history-budget-{index}",
        )
        ContractSyncReceipt.objects.create(
            job=job,
            source_record_id=f"row-{index}",
            seen_attempt=2,
            outcome="error",
            error_code="field_invalid",
            error_field="contract_name",
        )
        ContractSyncDiagnostic.objects.create(
            job=job,
            attempt_serial=1,
            source_record_id=f"old-{index}",
            error_code="field_invalid",
            error_field="contract_name",
        )
    expected = services.list_contract_sync_jobs(actor, source.pk, limit=size)
    for item in expected:
        assert item == services.get_contract_sync_status(actor, item["id"])
        assert item["can_retry"] == (
            item["id"] == str(ContractSyncJob.objects.get(generation=1).pk)
        )
        assert item["diagnostics_total"] == 1
        assert item["history_diagnostics_total"] == 1
    with CaptureQueriesContext(connection) as small:
        services.list_contract_sync_jobs(actor, source.pk, limit=1)
    with CaptureQueriesContext(connection) as large:
        actual = services.list_contract_sync_jobs(actor, source.pk, limit=size)
    print(f"contract_history size=1/{size} queries={len(small)}/{len(large)}")
    assert actual == expected
    assert len(large) <= len(small) + 2, (len(small), len(large))


def test_contract_capabilities_share_fresh_granular_context(source, settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    person.company = source.company
    person.save(update_fields=["company"])
    from modules.iam.finance_field_catalog import FINANCE_WORKSPACE

    grant_operation(person, FINANCE_WORKSPACE)
    grant = grant_operation(person, "integration.view_contract_sync")
    with CaptureQueriesContext(connection) as queries:
        result = services.contract_capabilities(actor)
    print(f"contract_capabilities queries={len(queries)}")
    assert result == dict(
        view=False, configure=False, delete=False, sync=False, retry=False, history=True
    )
    assert len(queries) <= 40, len(queries)
    grant.is_active = False
    grant.save(update_fields=["is_active"])
    assert not services.contract_capabilities(actor)["history"]


def test_contract_diagnostic_page_limits_are_per_job_and_current_attempt(source, settings):
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    for generation in (1, 2):
        job = ContractSyncJob.objects.create(
            source=source,
            state="FAILED",
            generation=generation,
            mapping_version=1,
            request_key=f"bounded-{generation}",
            attempt_serial=2,
            history_error_count=101,
        )
        ContractSyncReceipt.objects.bulk_create(
            [
                ContractSyncReceipt(
                    job=job,
                    source_record_id=f"row-{index}",
                    seen_attempt=2,
                    outcome="error",
                    error_code="invalid_value",
                )
                for index in range(101)
            ]
            + [
                ContractSyncReceipt(
                    job=job,
                    source_record_id="old",
                    seen_attempt=1,
                    outcome="error",
                    error_code="old_error",
                )
            ]
        )
        ContractSyncDiagnostic.objects.bulk_create(
            [
                ContractSyncDiagnostic(
                    job=job,
                    source_record_id=f"old-{index}",
                    attempt_serial=1,
                    error_code="invalid_value",
                )
                for index in range(101)
            ]
        )
    page = services.contract_sync_jobs_page(actor, source.pk, limit=2)
    assert page["count"] == 2
    for item in page["items"]:
        assert item["state"] == "FAILED" and item["source_id"] == source.pk
        assert item["diagnostics_total"] == item["history_diagnostics_total"] == 101
        assert item["diagnostics_truncated"] and item["history_diagnostics_truncated"]
        assert len(item["diagnostics"]) == len(item["history_diagnostics"]) == 100
        assert item["diagnostics"][0] == {
            "source_record_id": "row-0",
            "code": "invalid_value",
            "field": None,
        }
        assert item["diagnostics"][-1]["source_record_id"] == "row-99"
        assert item["history_diagnostics"][-1] == {
            "source_record_id": "old-99",
            "code": "invalid_value",
            "field": None,
            "attempt_serial": 1,
        }


def test_diagnostics_keep_loaded_attempt_when_retry_advances(source, settings, monkeypatch):
    from modules.integration.use_cases import contract_sync

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    job = ContractSyncJob.objects.create(
        source=source,
        state="FAILED",
        generation=1,
        mapping_version=1,
        request_key="attempt-race",
        attempt_serial=1,
    )
    for attempt in (1, 2):
        ContractSyncReceipt.objects.create(
            job=job,
            source_record_id=f"attempt-{attempt}",
            seen_attempt=attempt,
            outcome="error",
            error_code="invalid_value",
        )
    original = contract_sync._contract_job_rows

    def advance_after_job_read(jobs, retry):
        ContractSyncJob.objects.filter(pk=job.pk).update(attempt_serial=2)
        return original(jobs, retry)

    monkeypatch.setattr(contract_sync, "_contract_job_rows", advance_after_job_read)
    item = services.get_contract_sync_status(actor, job.pk)
    assert item["diagnostics"] == [
        {"source_record_id": "attempt-1", "code": "invalid_value", "field": None}
    ]
