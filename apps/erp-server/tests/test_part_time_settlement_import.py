import hashlib
from contextlib import suppress

import pytest

import test_finance_approval_records as fixtures
from test_finance_approval_records import facts, observe, source
from test_part_time_settlement_identity import identity_keys as identity_keys
from test_part_time_settlement_parser import underreported_dimensions, workbook

config = fixtures.config
configure = fixtures.configure
pytestmark = pytest.mark.django_db


def test_crashed_parse_attempts_are_bounded_without_exception_handler(
    config, monkeypatch, identity_keys
):
    from datetime import timedelta

    from django.utils import timezone

    from modules.annotation import services
    from modules.annotation.models import PartTimeSettlementImport
    from modules.annotation.use_cases import part_time_settlement_import as importer

    record = prepare(config, monkeypatch, copies=1)
    key = record.part_time_archives.get().occurrence_key
    calls = []

    def crash(*args, **kwargs):
        calls.append(1)
        raise SystemExit("synthetic worker death")

    monkeypatch.setattr("modules.integration.services.read_part_time_attachment", crash)
    initial = timezone.now()
    for attempt in range(6):
        monkeypatch.setattr(
            importer.timezone if hasattr(importer, "timezone") else timezone,
            "now",
            lambda n=attempt: initial + timedelta(minutes=10 * n),
        )
        with suppress(SystemExit):
            services.import_part_time_attachment(
                record.pk, key, generation=record.approved_generation
            )
    assert len(calls) == 4
    batch = PartTimeSettlementImport.objects.get()
    assert batch.attempts == 4
    assert batch.state == "EXHAUSTED"
    assert batch.error_code == "part_time_parse_exhausted"
    services.reset_part_time_import_failures(record.pk)
    batch.refresh_from_db()
    assert (batch.state, batch.attempts) == ("PENDING", 0)


def test_successful_parse_replay_and_matching_failure_have_separate_budgets(
    config, monkeypatch, identity_keys
):
    from modules.annotation import services
    from modules.annotation.models import PartTimeSettlementImport
    from modules.annotation.use_cases import part_time_settlement_import as importer

    record = prepare(config, monkeypatch, copies=1)
    key = record.part_time_archives.get().occurrence_key
    services.import_part_time_attachment(record.pk, key, generation=record.approved_generation)
    for _ in range(6):
        services.import_part_time_attachment(record.pk, key, generation=record.approved_generation)
    batch = PartTimeSettlementImport.objects.get()
    assert batch.attempts == 1
    original = importer.match_part_time_settlement_people

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic matching failure")

    monkeypatch.setattr(importer, "match_part_time_settlement_people", fail)
    monkeypatch.setattr(
        "modules.integration.services.read_part_time_attachment",
        lambda *a, **k: pytest.fail("successful file reparsed"),
    )
    services.import_part_time_attachment(record.pk, key, generation=record.approved_generation)
    batch.refresh_from_db()
    assert batch.state == "PARSED"
    assert batch.error_code == ""
    assert batch.match_error_code == "part_time_match_failed"
    assert (batch.match_attempts, batch.attempts) == (1, 1)
    assert batch.detail_total is not None
    monkeypatch.setattr(importer, "match_part_time_settlement_people", original)
    services.import_part_time_attachment(record.pk, key, generation=record.approved_generation)
    batch.refresh_from_db()
    assert batch.match_state == "SUCCEEDED"
    assert batch.match_attempts == 0


def test_crashed_matching_is_bounded_and_retry_preserves_parsed_evidence(
    config, monkeypatch, identity_keys
):
    from datetime import timedelta

    from django.utils import timezone

    from modules.annotation import services
    from modules.annotation.models import PartTimeSettlementImport, PartTimeSettlementLine
    from modules.annotation.use_cases import part_time_settlement_import as importer

    record = prepare(config, monkeypatch, copies=1)
    key = record.part_time_archives.get().occurrence_key
    services.import_part_time_attachment(record.pk, key, generation=record.approved_generation)
    before = list(PartTimeSettlementLine.objects.values())
    calls = []

    def crash(*args, **kwargs):
        calls.append(1)
        raise SystemExit("synthetic match worker death")

    monkeypatch.setattr(importer, "match_part_time_settlement_people", crash)
    monkeypatch.setattr(
        "modules.integration.services.read_part_time_attachment",
        lambda *a, **k: pytest.fail("successful file reparsed"),
    )
    initial = timezone.now()
    for attempt in range(6):
        monkeypatch.setattr(
            importer.timezone, "now", lambda n=attempt: initial + timedelta(minutes=10 * n)
        )
        with suppress(SystemExit):
            services.import_part_time_attachment(
                record.pk, key, generation=record.approved_generation
            )
    assert len(calls) == 4
    batch = PartTimeSettlementImport.objects.get()
    assert (batch.state, batch.attempts, batch.match_state, batch.match_attempts) == (
        "PARSED",
        1,
        "EXHAUSTED",
        4,
    )
    assert batch.error_code == ""
    assert batch.match_error_code == "part_time_match_exhausted"
    services.reset_part_time_import_failures(record.pk)
    batch.refresh_from_db()
    assert (batch.state, batch.attempts, batch.match_state, batch.match_attempts) == (
        "PARSED",
        1,
        "PENDING",
        0,
    )
    assert list(PartTimeSettlementLine.objects.values()) == before


def test_underreported_xml_dimensions_cannot_fill_ambiguous_identity(
    config, monkeypatch, identity_keys
):
    from modules.annotation import services
    from modules.annotation.models import (
        PartTimeIdentity,
        PartTimeSettlementImport,
        PartTimeSettlementLine,
    )

    services.create_external_subject("合成")
    record = prepare(config, monkeypatch, copies=1)
    content = underreported_dimensions(
        workbook([["合成", "000000000000000000", 1], ["合成", "111111111111111111", 2]])
    )
    monkeypatch.setattr(
        "modules.integration.services.read_part_time_attachment", lambda *a, **k: content
    )
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    assert PartTimeSettlementLine.objects.count() == 2
    assert PartTimeSettlementImport.objects.get().detail_total == 3
    assert PartTimeIdentity.objects.count() == 0
    assert not PartTimeSettlementLine.objects.filter(subject__isnull=False).exists()


def prepare(config, monkeypatch, *, copies=2):
    from modules.integration import services
    from modules.integration.models import FinanceApprovalRecord, PartTimeAttachmentArchive

    data = workbook([["合成", "000000000000000000", "12.30", "备注"]])
    source(
        monkeypatch,
        facts(
            attachments=[
                {
                    "name": "固定.xlsx",
                    "source_reference": "file",
                    "source_field_id": "field",
                    "status": "CONTROLLED",
                }
            ]
            * copies
        ),
    )
    job = observe(kind="PROJECT_PAYMENT")
    services.process_finance_approval_read_job(job.pk)
    record = FinanceApprovalRecord.objects.get(pk=job.record_id)
    for index in range(copies):
        PartTimeAttachmentArchive.objects.update_or_create(
            record=record,
            occurrence_key=f"{record.pk}:attachment:{index + 1}",
            defaults={
                "source_reference": "file",
                "generation": record.approved_generation,
                "state": "ARCHIVED",
                "storage_name": f"test-{index}",
                "content_digest": hashlib.sha256(data).hexdigest(),
                "byte_count": len(data),
            },
        )
    monkeypatch.setattr(
        "modules.integration.services.read_part_time_attachment", lambda *a, **k: data
    )
    return record


def test_two_identical_files_retain_two_rows_and_retry_reuses_identity(
    config, monkeypatch, identity_keys
):
    from modules.annotation import services
    from modules.annotation.models import PartTimeIdentity, PartTimeSettlementLine

    record = prepare(config, monkeypatch)
    for _ in range(2):
        for archive in record.part_time_archives.all():
            services.import_part_time_attachment(
                record.pk, archive.occurrence_key, generation=record.approved_generation
            )
    assert PartTimeSettlementLine.objects.count() == 2
    assert PartTimeIdentity.objects.count() == 1
    assert PartTimeSettlementLine.objects.filter(match_status="MATCHED").count() == 2
    record.approved_generation += 1
    record.save(update_fields=["approved_generation"])
    for archive in record.part_time_archives.all():
        services.import_part_time_attachment(
            record.pk, archive.occurrence_key, generation=record.approved_generation
        )
    assert PartTimeSettlementLine.objects.count() == 2


def test_missing_keys_records_failure_without_plaintext_rows(config, monkeypatch, settings):
    from modules.annotation import services
    from modules.annotation.models import PartTimeSettlementImport, PartTimeSettlementLine

    settings.PART_TIME_IDENTITY_ENCRYPTION_KEYS = {}
    record = prepare(config, monkeypatch, copies=1)
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    assert PartTimeSettlementLine.objects.count() == 0
    assert PartTimeSettlementImport.objects.get().error_code == "identity_keys_unavailable"


def test_amount_invalid_observation_blocks_same_name_fill(config, monkeypatch, identity_keys):
    from modules.annotation import services
    from modules.annotation.models import PartTimeIdentity, PartTimeSettlementLine

    services.create_external_subject("合成")
    record = prepare(config, monkeypatch, copies=1)
    data = workbook(
        [["合成", "000000000000000000", "12.30", ""], ["合成", "111111111111111111", "bad", ""]]
    )
    monkeypatch.setattr(
        "modules.integration.services.read_part_time_attachment", lambda *a, **k: data
    )
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    assert PartTimeSettlementLine.objects.count() == 2
    assert PartTimeSettlementLine.objects.filter(amount__isnull=True).count() == 1
    assert PartTimeIdentity.objects.count() == 0
    assert PartTimeSettlementLine.objects.filter(subject__isnull=False).count() == 0


def test_partial_all_file_scan_blocks_name_fill_but_exact_can_proceed(
    config, monkeypatch, identity_keys
):
    from modules.annotation import services
    from modules.annotation.models import PartTimeIdentity, PartTimeSettlementLine

    services.create_external_subject("合成")
    record = prepare(config, monkeypatch)
    first = record.part_time_archives.order_by("pk").first()
    services.import_part_time_attachment(
        record.pk, first.occurrence_key, generation=record.approved_generation
    )
    assert PartTimeIdentity.objects.count() == 0
    assert PartTimeSettlementLine.objects.get().subject_id is None
    from modules.annotation.use_cases.part_time_settlement_identity import resolve_identity

    exact = resolve_identity("合成", "000000000000000000", complete=True, ambiguous=False)
    services.match_part_time_settlement_people(record.pk, generation=record.approved_generation)
    assert PartTimeSettlementLine.objects.get().subject_id == exact.pk


@pytest.mark.django_db(transaction=True)
def test_concurrent_imports_same_identity_different_names(config, monkeypatch, identity_keys):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections

    from modules.annotation import services
    from modules.annotation.models import PartTimeIdentity, PartTimeSettlementLine

    monkeypatch.setattr(
        "modules.integration.use_cases.finance_approval_archive._enqueue", lambda *args: None
    )
    record = prepare(config, monkeypatch)
    keys = list(record.part_time_archives.order_by("pk").values_list("occurrence_key", flat=True))
    files = {
        key: workbook([[name, "000000000000000000", "12.30", ""]])
        for key, name in zip(keys, ["合成甲", "合成乙"], strict=True)
    }
    monkeypatch.setattr(
        "modules.integration.services.read_part_time_attachment",
        lambda _, key, **kwargs: files[key],
    )
    barrier = Barrier(2)

    def run(key):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            services.import_part_time_attachment(
                record.pk, key, generation=record.approved_generation
            )
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        list(executor.map(run, keys))
    assert PartTimeSettlementLine.objects.count() == 2
    assert PartTimeIdentity.objects.count() == 1
    assert len(set(PartTimeSettlementLine.objects.values_list("subject_id", flat=True))) == 1
    assert not PartTimeSettlementLine.objects.filter(subject__isnull=True).exists()
