import pytest
from django.core.files.storage import InMemoryStorage

import test_finance_approval_records as fixtures
from test_finance_approval_records import facts, observe, source

config = fixtures.config
configure = fixtures.configure
pytestmark = pytest.mark.django_db


def test_archive_ignores_money_eligibility_and_reuses_original_bytes(
    config, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration import services
    from modules.integration.models import FinanceApprovalRecord, PartTimeAttachmentArchive
    from modules.integration.use_cases import finance_approval_archive as archive

    source(monkeypatch, facts())
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    record = FinanceApprovalRecord.objects.get(pk=job.record_id)
    snapshot = services.part_time_source_snapshot(record.pk, generation=record.approved_generation)
    assert not snapshot["eligible"]
    storage = InMemoryStorage()
    monkeypatch.setattr(archive, "default_storage", storage)
    monkeypatch.setattr(archive, "_download", lambda *_: b"original-fixed-bytes")
    imported = []
    monkeypatch.setattr(archive, "_import", lambda *args: imported.append(args))
    key = snapshot["attachments"][0]["occurrence_key"]
    with django_capture_on_commit_callbacks(execute=True):
        services.archive_part_time_attachment(record.pk, key, generation=record.approved_generation)
    stored = PartTimeAttachmentArchive.objects.get()
    assert stored.state == "ARCHIVED"
    monkeypatch.setattr(
        archive, "_download", lambda *_: pytest.fail("archived source downloaded again")
    )
    with django_capture_on_commit_callbacks(execute=True):
        services.archive_part_time_attachment(record.pk, key, generation=record.approved_generation)
    assert (
        services.read_part_time_attachment(record.pk, key, generation=record.approved_generation)
        == b"original-fixed-bytes"
    )
    assert len(imported) == 2


def test_archive_failure_is_finite_and_observable(config, monkeypatch):
    from modules.integration import services
    from modules.integration.models import FinanceApprovalRecord, PartTimeAttachmentArchive
    from modules.integration.use_cases import finance_approval_archive as archive

    source(monkeypatch, facts())
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    record = FinanceApprovalRecord.objects.get(pk=job.record_id)
    key = services.part_time_source_snapshot(record.pk, generation=record.approved_generation)[
        "attachments"
    ][0]["occurrence_key"]
    monkeypatch.setattr(archive, "default_storage", InMemoryStorage())

    def fail(*args):
        raise RuntimeError("sensitive source must never be persisted")

    monkeypatch.setattr(archive, "_download", fail)
    for _ in range(6):
        services.archive_part_time_attachment(record.pk, key, generation=record.approved_generation)
    stored = PartTimeAttachmentArchive.objects.get()
    assert stored.attempts == 4
    assert stored.error_code == "part_time_archive_failed"
    record.refresh_from_db()
    assert record.approved_amount == 1200
    from django.contrib.auth import get_user_model
    from django.utils import timezone
    from ninja.errors import HttpError

    actor = get_user_model().objects.create_superuser(
        username="retry-finance", password="synthetic"
    )
    old_version = record.version
    stored.state = "DOWNLOADING"
    stored.lease_until = timezone.now()
    stored.save(update_fields=["state", "lease_until"])
    response = services.retry_part_time_processing(actor, record.pk, version=old_version)
    stored.refresh_from_db()
    assert (stored.attempts, stored.state) == (0, "PENDING")
    assert response["version"] == old_version + 1
    with pytest.raises(HttpError):
        services.retry_part_time_processing(actor, record.pk, version=old_version)


def test_recover_part_time_attachments_skips_completed_records_without_mutating_updated_at(
    config, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation.models import PartTimeSettlementImport
    from modules.integration import services
    from modules.integration.models import FinanceApprovalRecord, PartTimeAttachmentArchive
    from modules.integration.use_cases import finance_approval_archive as archive

    source(monkeypatch, facts())
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    record = FinanceApprovalRecord.objects.get(pk=job.record_id)
    attachment = services.part_time_source_snapshot(
        record.pk, generation=record.approved_generation
    )["attachments"][0]
    stored = PartTimeAttachmentArchive.objects.create(
        record=record,
        occurrence_key=attachment["occurrence_key"],
        source_reference=attachment["source_reference"],
        generation=record.approved_generation,
        state="ARCHIVED",
        storage_name="part-time-approvals/done.bin",
        content_digest="a" * 64,
        byte_count=12,
    )
    PartTimeSettlementImport.objects.create(
        attachment=stored,
        generation=record.approved_generation,
        state="PARSED",
        match_state="SUCCEEDED",
    )
    original_updated_at = record.updated_at
    enqueued = []
    monkeypatch.setattr(archive, "_enqueue", lambda *args, **kwargs: enqueued.append(args))
    assert services.recover_part_time_attachments(limit=100) == 0
    assert enqueued == []
    record.refresh_from_db()
    assert record.updated_at == original_updated_at
    # Already-archived & matched record must not re-dispatch import/matching from archive task.
    monkeypatch.setattr(
        archive,
        "_import",
        lambda *args, **kwargs: pytest.fail("completed attachment re-dispatched import"),
    )
    with django_capture_on_commit_callbacks(execute=True):
        services.archive_part_time_attachment(
            record.pk, attachment["occurrence_key"], generation=record.approved_generation
        )
