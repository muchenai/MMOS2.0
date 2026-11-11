from io import BytesIO

import pytest
from django.core.exceptions import PermissionDenied
from pypdf import PdfWriter

from modules.annotation.services import apply_contract_source_row, get_contract
from modules.integration import services
from modules.integration.use_cases.contract_fields import field_status
from test_contract_projection import source as source

pytestmark = pytest.mark.django_db(transaction=True)


def pdf():
    stream = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.write(stream)
    return stream.getvalue()


def project(source, token="file", generation=1):
    source.field_mapping = {"合同扫描件": "fld"}
    source.generation = generation
    source.save()
    return apply_contract_source_row(
        source.pk,
        "record",
        generation,
        {"合同扫描件": [{"token": token, "name": "contract.pdf", "size": len(pdf())}]},
        field_status(source.field_mapping),
    )


def test_attachment_archive_idempotent_private_and_retains_prior_version(
    source, settings, tmp_path, monkeypatch
):
    from granular_helpers import create_ready_actor
    from modules.integration.feishu.contract_client import ContractClient
    from modules.integration.models import ContractAttachment

    settings.MEDIA_ROOT = str(tmp_path)
    settings.LEGACY_MEDIA_ROOT = ""
    monkeypatch.setattr(
        "modules.integration.tasks.archive_contract_attachment_task.delay", lambda *_: None
    )
    monkeypatch.setattr(ContractClient, "__init__", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(ContractClient, "download_attachment", lambda *_args, **_kwargs: pdf())
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    row = project(source)
    attachment = ContractAttachment.objects.get()
    assert services.archive_contract_attachment(attachment.pk) == "READY"
    assert services.archive_contract_attachment(attachment.pk) == "READY"
    detail = get_contract(actor, row.pk)
    assert "token" not in detail["values"]["合同扫描件"][0]
    assert detail["attachments"][0]["preview_url"]
    response = services.download_contract_attachment(actor, row.pk, attachment.pk, preview=True)
    assert b"".join(response.streaming_content) == pdf()
    assert response["Cache-Control"] == "private, no-store"
    response.close()
    from modules.audit.models import BusinessOperation

    assert BusinessOperation.objects.filter(
        actor=actor,
        action="contract.attachment_previewed",
        object_type="contract_attachment",
        object_id=str(attachment.pk),
        after={"contract_id": row.pk, "size": len(pdf())},
    ).exists()
    response = services.download_contract_attachment(actor, row.pk, attachment.pk)
    response.close()
    assert BusinessOperation.objects.filter(
        actor=actor, action="contract.attachment_downloaded", object_id=str(attachment.pk)
    ).exists()
    project(source, "second", 2)
    monkeypatch.setattr(ContractClient, "download_attachment", lambda *_args, **_kwargs: b"bad")
    second = ContractAttachment.objects.exclude(pk=attachment.pk).get()
    assert services.archive_contract_attachment(second.pk) == "FAILED"
    attachment.refresh_from_db()
    assert attachment.status == "READY"
    assert not attachment.current
    assert len(get_contract(actor, row.pk)["attachments"]) == 2
    actor.is_superuser = False
    actor.save()
    with pytest.raises(PermissionDenied):
        services.download_contract_attachment(actor, row.pk, attachment.pk)


def test_backfill_and_retry_require_fresh_contract_permissions(source, settings, monkeypatch):
    from granular_helpers import create_ready_actor
    from modules.integration.models import ContractAttachment

    monkeypatch.setattr(
        "modules.integration.tasks.archive_contract_attachment_task.delay", lambda *_: None
    )
    row = project(source)
    actor, _ = create_ready_actor(settings)
    with pytest.raises(PermissionDenied):
        services.backfill_contract_attachments(actor, source_id=source.pk)
    actor.is_superuser = True
    actor.save()
    assert services.backfill_contract_attachments(actor, source_id=source.pk)["contracts"] == 1
    from modules.audit.models import BusinessOperation

    assert BusinessOperation.objects.filter(
        actor=actor,
        action="contract.attachments_backfilled",
        object_type="contract_source",
        object_id=str(source.pk),
    ).exists()
    attachment = ContractAttachment.objects.get()
    ContractAttachment.objects.filter(pk=attachment.pk).update(status="FAILED", attempts=4)
    result = services.retry_contract_attachment(actor, row.pk, attachment.pk)
    assert result["status"] == "PENDING"
    attachment.refresh_from_db()
    assert attachment.attempts == 0


def test_recovery_expires_last_lease_and_bounds_broker_failures(source, monkeypatch):
    from datetime import timedelta

    from django.utils import timezone

    from modules.integration.models import ContractAttachment

    def broker_down(*_):
        raise ConnectionError("secret transport detail")

    monkeypatch.setattr(
        "modules.integration.tasks.archive_contract_attachment_task.delay", broker_down
    )
    project(source)
    row = ContractAttachment.objects.get()
    assert row.status == "FAILED"
    for _ in range(8):
        services.recover_contract_attachments()
    row.refresh_from_db()
    assert row.attempts == 4
    ContractAttachment.objects.filter(pk=row.pk).update(
        status="RUNNING", lease_until=timezone.now() - timedelta(seconds=1)
    )
    services.recover_contract_attachments()
    row.refresh_from_db()
    assert row.status == "FAILED"
    assert row.error_code == "contract_attachment_exhausted"


def test_changed_source_cannot_disclose_prior_archive(source, settings, monkeypatch):
    from ninja.errors import HttpError

    from granular_helpers import create_ready_actor
    from modules.integration.models import ContractAttachment

    monkeypatch.setattr(
        "modules.integration.tasks.archive_contract_attachment_task.delay", lambda *_: None
    )
    contract = project(source)
    attachment = ContractAttachment.objects.get()
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    source.base_id = "changed"
    source.save()
    assert get_contract(actor, contract.pk)["attachments"] == []
    with pytest.raises(HttpError):
        services.download_contract_attachment(actor, contract.pk, attachment.pk)


def test_uncertain_put_reuses_reserved_object_and_checks_checksum(
    source, settings, tmp_path, monkeypatch
):
    from modules.integration.feishu.contract_client import ContractClient
    from modules.integration.models import ContractAttachment
    from modules.integration.use_cases import contract_attachments as module

    settings.MEDIA_ROOT = str(tmp_path)
    settings.LEGACY_MEDIA_ROOT = ""
    monkeypatch.setattr(
        "modules.integration.tasks.archive_contract_attachment_task.delay", lambda *_: None
    )
    monkeypatch.setattr(ContractClient, "__init__", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(ContractClient, "download_attachment", lambda *_args, **_kwargs: pdf())
    original = module.save_owned_upload

    def uncertain(storage, key, content):
        original(storage, key, content)
        raise ConnectionError("uncertain put")

    monkeypatch.setattr(module, "save_owned_upload", uncertain)
    project(source)
    row = ContractAttachment.objects.get()
    assert services.archive_contract_attachment(row.pk) == "FAILED"
    row.refresh_from_db()
    key = row.storage_key
    assert key
    monkeypatch.setattr(
        module, "save_owned_upload", lambda *_: pytest.fail("must reuse reserved bytes")
    )
    monkeypatch.setattr(
        ContractClient,
        "download_attachment",
        lambda *_args, **_kwargs: pytest.fail("upstream may already be deleted"),
    )
    assert services.archive_contract_attachment(row.pk) == "READY"
    row.refresh_from_db()
    assert row.storage_key == key
