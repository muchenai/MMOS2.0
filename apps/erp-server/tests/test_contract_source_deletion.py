"""Deleting a sync configuration must never delete imported business records."""

import pytest
from django.core.exceptions import PermissionDenied

from modules.annotation import services as contracts
from modules.integration import services
from modules.integration.models import ContractAttachment, ContractSource
from modules.integration.use_cases.contract_fields import field_status
from test_contract_projection import source as source

pytestmark = pytest.mark.django_db


@pytest.fixture
def actor(settings):
    from granular_helpers import create_ready_actor

    user, _ = create_ready_actor(settings)
    user.is_superuser = True
    user.save()
    return user


def test_delete_preserves_contract_attachment_and_history(source, actor):
    row = contracts.apply_contract_source_row(
        source.pk, "preserved", 1, {"合同名称": "保留合同"}, field_status(source.field_mapping)
    )
    attachment = ContractAttachment.objects.create(
        source=source,
        source_record_id="preserved",
        field_id="file",
        field="合同扫描件",
        file_token="token",
        name="original.pdf",
        status="READY",
    )
    job = services.request_contract_sync(actor, source.pk, "prior")
    job.state = "SUCCEEDED"
    job.save(update_fields=["state"])
    services.delete_contract_source(actor, source.pk, expected_version=1)
    source.refresh_from_db()
    assert source.deleted_at is not None and not source.sync_enabled
    assert ContractSource.objects.filter(pk=source.pk).exists()
    assert ContractAttachment.objects.filter(pk=attachment.pk, status="READY").exists()
    assert contracts.list_contracts(actor)["count"] == 1
    assert contracts.get_contract(actor, row.pk)["values"]["合同名称"] == "保留合同"
    assert services.get_contract_sync_status(actor, job.pk)["state"] == "SUCCEEDED"
    for mode in ("configure", "sync", "history"):
        assert services.contract_source_page(actor, mode)["count"] == 0
    with pytest.raises(PermissionDenied):
        services.request_contract_sync(actor, source.pk, "after-delete")
    # Repeated deletion is safe, even with the original version.
    services.delete_contract_source(actor, source.pk, expected_version=1)


@pytest.mark.parametrize("state", ["PENDING", "RUNNING"])
def test_delete_blocks_active_sync(source, actor, state):
    job = services.request_contract_sync(actor, source.pk, "active")
    job.state = state
    job.save(update_fields=["state"])
    with pytest.raises(ValueError, match="contract_source_busy"):
        services.delete_contract_source(actor, source.pk, expected_version=1)
    source.refresh_from_db()
    assert source.deleted_at is None


def test_delete_checks_version_and_permission(source, actor):
    with pytest.raises(ValueError, match="contract_configuration_changed"):
        services.delete_contract_source(actor, source.pk, expected_version=9)
    actor.is_superuser = False
    actor.save()
    with pytest.raises(PermissionDenied):
        services.delete_contract_source(actor, source.pk, expected_version=1)


def test_deleted_source_cannot_retry_or_claim_queued_message(source, actor):
    job = services.request_contract_sync(actor, source.pk, "failed")
    job.state = "FAILED"
    job.save(update_fields=["state"])
    services.delete_contract_source(actor, source.pk, expected_version=1)
    assert services.contract_retry_options_page(actor)["count"] == 0
    assert not services.get_contract_sync_status(actor, job.pk)["can_retry"]
    with pytest.raises(PermissionDenied):
        services.retry_contract_sync(actor, job.pk, "retry-deleted")
    job.state = "PENDING"
    job.save(update_fields=["state"])
    assert services.claim_contract_sync(job.pk) is None


def test_delete_blocks_attachment_work(source, actor):
    ContractAttachment.objects.create(
        source=source,
        source_record_id="row",
        field_id="file",
        field="合同扫描件",
        file_token="token",
        name="original.pdf",
        status="PENDING",
    )
    with pytest.raises(ValueError, match="contract_source_busy"):
        services.delete_contract_source(actor, source.pk, expected_version=1)


def test_one_active_configuration_per_company(source, actor, monkeypatch):
    from modules.integration.use_cases import contract_configuration

    class Client:
        def __init__(self, coordinates):
            pass

        def metadata(self, mapping):
            return {
                value: {"name": key, "type": 1, "result_type": None}
                for key, value in mapping.items()
            }

    monkeypatch.setattr(contract_configuration, "ContractClient", Client)
    payload = dict(
        company_id=source.company_id,
        tenant_key=source.tenant_key,
        app_id=source.app_id,
        base_id=source.base_id,
        table_id=source.table_id,
        view_id=source.view_id,
        field_mapping={"合同名称": "name"},
    )
    with pytest.raises(ValueError, match="contract_source_exists"):
        services.provision_contract_source(actor, **payload)
    services.delete_contract_source(actor, source.pk, expected_version=1)
    restored = services.provision_contract_source(actor, **payload)
    assert restored.pk == source.pk and restored.deleted_at is None
    assert not restored.sync_enabled


def test_delete_endpoint_is_separately_authorized_and_checks_company(client, source, settings):
    from finance_test_helpers import grant_finance
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.organization.models import Organization
    from test_contract_api import login

    activate_granular_permissions()
    user, person = create_ready_actor(settings)
    person.company = source.company
    person.save(update_fields=["company"])
    grant_finance(person)
    grant_operation(person, "integration.configure_contract_sources")
    login(client, user)
    url = f"/api/v1/integrations/contract-sources/{source.pk}/delete"
    assert (
        client.post(url, {"expected_version": 1}, content_type="application/json").status_code
        == 403
    )
    grant_operation(person, "integration.delete_contract_sources")
    assert services.contract_source_page(user, "configure")["count"] == 1
    assert (
        client.post(
            url, {"expected_version": 1, "reason": "x" * 1001}, content_type="application/json"
        ).status_code
        == 422
    )
    company = person.company
    person.company = Organization.objects.create(
        organization_code="foreign-delete", organization_name="Other", organization_type="COMPANY"
    )
    person.save(update_fields=["company"])
    assert (
        client.post(url, {"expected_version": 1}, content_type="application/json").status_code
        == 403
    )
    person.company = company
    person.save(update_fields=["company"])
    assert (
        client.post(url, {"expected_version": 1}, content_type="application/json").status_code
        == 200
    )


def test_delete_permission_is_manual_only_for_conversion():
    from modules.iam.use_cases.permission_conversion import converter_coverage

    assert "integration.delete_contract_sources" not in converter_coverage()["missing_operations"]


@pytest.mark.django_db(transaction=True)
def test_archived_attachment_download_stays_available_after_delete(
    source, actor, settings, tmp_path, monkeypatch
):
    from modules.integration.feishu.contract_client import ContractClient
    from test_contract_attachments import pdf, project

    settings.MEDIA_ROOT = str(tmp_path)
    settings.LEGACY_MEDIA_ROOT = ""
    monkeypatch.setattr(
        "modules.integration.tasks.archive_contract_attachment_task.delay", lambda *_: None
    )
    monkeypatch.setattr(ContractClient, "__init__", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(ContractClient, "download_attachment", lambda *_args, **_kwargs: pdf())
    row = project(source)
    attachment = ContractAttachment.objects.get()
    assert services.archive_contract_attachment(attachment.pk) == "READY"
    services.delete_contract_source(actor, source.pk, expected_version=1)
    response = services.download_contract_attachment(actor, row.pk, attachment.pk)
    assert b"".join(response.streaming_content) == pdf()
    response.close()
    assert contracts.get_contract(actor, row.pk)["attachments"][0]["download_url"]
    with pytest.raises(PermissionDenied):
        services.retry_contract_attachment(actor, row.pk, attachment.pk)
