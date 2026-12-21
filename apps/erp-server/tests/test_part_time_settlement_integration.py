"""Persisted source, duplicate details, independent cost and shared cash lifecycle."""

import hashlib
import json
from dataclasses import replace
from decimal import Decimal
from functools import partial

import httpx
import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import InMemoryStorage
from django.db.models import Sum

import test_finance_approval_records as fixtures
import test_part_time_settlement_import as imports
from granular_helpers import grant_operation
from modules.annotation import services
from modules.annotation.models import (
    CashJournalEntry,
    Customer,
    ExternalWorkSubject,
    PartTimeApprovalCost,
    PartTimeSettlementLine,
    Project,
)
from modules.integration import services as integration
from modules.integration.feishu.finance_approval_attachments import (
    attachment_reference,
    download_attachment_bytes,
)
from modules.integration.feishu.finance_approval_client import FeishuFinanceApprovalClient
from modules.integration.models import FinanceApprovalReadJob, FinanceApprovalRecord
from modules.integration.use_cases import finance_approval_archive, finance_approval_downloads
from test_cash_allocation_changes import change
from test_finance_1030_cash import default_cash_account
from test_finance_1030_cash import finance as finance
from test_finance_approval_normalization import project_mapping, project_payment_source
from test_finance_source_fields import actor_for, fields
from test_finance_source_review import normalized_record
from test_part_time_settlement_identity import identity_keys as identity_keys
from test_part_time_settlement_parser import workbook

config = fixtures.config
configure = fixtures.configure
pytestmark = pytest.mark.django_db


def payment_with_files(settings, monkeypatch, files):
    approval_code = fixtures.DEFINITIONS["PROJECT_PAYMENT"]
    settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS = {
        "PROJECT_PAYMENT": {**project_mapping(), "approval_code": approval_code}
    }
    source = project_payment_source()
    controls = json.loads(source.form_json)
    controls[1]["value"] = [controls[1]["value"][0]]
    controls[2]["value"] = files
    source = replace(
        source, app_id=fixtures.APP, approval_code=approval_code, form_json=json.dumps(controls)
    )
    monkeypatch.setattr(FeishuFinanceApprovalClient, "fetch_instance", lambda *args: source)
    job = fixtures.observe(kind="PROJECT_PAYMENT", instance=source.instance_code)
    integration.process_finance_approval_read_job(job.pk)
    job.refresh_from_db()
    return job.record


@pytest.mark.django_db(transaction=True, reset_sequences=True)
def test_pt28_records_22_and_24_retry_to_one_idempotent_settlement_line(
    config, settings, monkeypatch, identity_keys, finance
):
    from modules.integration.models import PartTimeAttachmentArchive

    field_id = "widget16487161419060001"
    url_a = "https://lf3-approval-sign.feishucdn.com/lark-approval-attachment/attachment/pt28/file.xlsx?sig=old"
    url_b = "https://lf6-approval-sign.feishucdn.com/lark-approval-attachment/attachment/pt28/file.xlsx?sig=new"
    reference = attachment_reference(url_a)
    attachment = {
        "name": "",
        "source_reference": reference,
        "source_field_id": field_id,
        "status": "CONTROLLED",
    }
    content = workbook([["测试人员", "000000000000000000", "1.23", ""]])
    source_by_instance = {}

    def live_source(instance_code, url):
        controls = json.loads(project_payment_source().form_json)
        attachment_control = next(
            control for control in controls if control.get("type") == "attachmentV2"
        )
        attachment_control["id"] = field_id
        attachment_control["value"] = [url]
        return replace(
            project_payment_source(),
            app_id=fixtures.APP,
            approval_code=fixtures.DEFINITIONS["PROJECT_PAYMENT"],
            instance_code=instance_code,
            form_json=json.dumps(controls),
        )

    def fetch_instance(_client, _approval_type, instance_code):
        return source_by_instance[instance_code]

    monkeypatch.setattr(FeishuFinanceApprovalClient, "fetch_instance", fetch_instance)
    monkeypatch.setattr(finance_approval_archive, "default_storage", InMemoryStorage())
    monkeypatch.setattr(
        finance_approval_archive, "download_attachment_bytes", lambda _value: content
    )
    monkeypatch.setattr(finance_approval_archive, "_enqueue", lambda *_args: None)
    monkeypatch.setattr(finance_approval_archive, "_import", lambda *_args: None)

    for index in range(21):
        FinanceApprovalRecord.objects.create(
            config=config,
            app_id=fixtures.APP,
            tenant_key=fixtures.TENANT,
            approval_type="PROJECT_PAYMENT",
            source_approval_code=fixtures.DEFINITIONS["PROJECT_PAYMENT"],
            source_instance_code=f"pt28-dummy-{index}",
        )

    fixtures.source(
        monkeypatch,
        fixtures.facts(
            attachments=[],
            source_completeness={"amount": True, "application": True, "attachments": False},
            application={"reason": "测试费用", "source_end_time": 1000},
        ),
    )
    job22 = fixtures.observe(kind="PROJECT_PAYMENT", instance="pt28-22", event_id="pt28-event-22")
    assert job22.record.pk == 22
    integration.process_finance_approval_read_job(job22.pk)
    row22 = FinanceApprovalRecord.objects.get(pk=22)

    fixtures.source(
        monkeypatch,
        fixtures.facts(
            attachments=[attachment],
            application={"reason": "测试费用", "source_end_time": 2000},
        ),
    )
    retry22 = integration.retry_finance_approval_read(
        finance, row22.pk, {"version": row22.version, "idempotency_key": "pt28-22-retry"}
    )
    integration.process_finance_approval_read_job(retry22["id"])
    row22.refresh_from_db()
    assert row22.read_status == "READ"
    assert row22.approved_snapshot["attachments"]

    FinanceApprovalRecord.objects.create(
        config=config,
        app_id=fixtures.APP,
        tenant_key=fixtures.TENANT,
        approval_type="PROJECT_PAYMENT",
        source_approval_code=fixtures.DEFINITIONS["PROJECT_PAYMENT"],
        source_instance_code="pt28-dummy-23",
    )
    fixtures.source(monkeypatch, fixtures.facts(attachments=[attachment]))
    job24 = fixtures.observe(kind="PROJECT_PAYMENT", instance="pt28-24", event_id="pt28-event-24")
    assert job24.record.pk == 24
    integration.process_finance_approval_read_job(job24.pk)
    row24 = FinanceApprovalRecord.objects.get(pk=24)

    source_by_instance.update(
        {
            "pt28-22": live_source("pt28-22", url_b),
            "pt28-24": live_source("pt28-24", url_b),
        }
    )
    for row in (row22, row24):
        generation = row.approved_generation
        integration.queue_part_time_attachments(row.pk, generation=generation)
        key = f"{row.pk}:attachment:1"
        integration.archive_part_time_attachment(row.pk, key, generation=generation)
        services.import_part_time_attachment(row.pk, key, generation=generation)
        integration.archive_part_time_attachment(row.pk, key, generation=generation)
        services.import_part_time_attachment(row.pk, key, generation=generation)

    assert (
        PartTimeSettlementLine.objects.filter(import_batch__attachment__record_id=22).count() == 1
    )
    assert (
        PartTimeSettlementLine.objects.filter(import_batch__attachment__record_id=24).count() == 1
    )
    lines = list(
        PartTimeSettlementLine.objects.filter(
            import_batch__attachment__record_id__in=(22, 24)
        ).values_list("import_batch__attachment__record_id", "row_number", "amount")
    )
    assert sorted(lines) == [(22, 2, Decimal("1.23")), (24, 2, Decimal("1.23"))]
    assert (
        PartTimeAttachmentArchive.objects.filter(record_id__in=(22, 24), state="ARCHIVED").count()
        == 2
    )


def test_signed_payment_attachment_is_archived_and_imported_once_through_retries(
    config, settings, monkeypatch, identity_keys, finance, caplog
):
    project = Project.objects.create(
        project_code="P-A",
        project_name="甲项目",
        customer=Customer.objects.create(customer_name="样例"),
    )
    signed = "https://files.feishu.cn/test-sheet?sig=test%2Fvalue%2B&tag=1&tag=2"
    row = payment_with_files(settings, monkeypatch, [signed + "#sheet-local"])
    assert row.read_status == "READ" and row.source_completeness["attachments"]
    content = workbook([["合成", "000000000000000000", "1.23"]])
    requests = []

    def respond(request):
        requests.append(request.url)
        return httpx.Response(200, content=content)

    monkeypatch.setattr(finance_approval_archive, "default_storage", InMemoryStorage())
    monkeypatch.setattr(
        finance_approval_archive,
        "download_attachment_bytes",
        partial(download_attachment_bytes, transport=httpx.MockTransport(respond)),
    )
    key = f"{row.pk}:attachment:1"
    generation = row.approved_generation
    for attempt in range(2):
        if attempt:
            retry = integration.retry_finance_approval_read(
                finance, row.pk, {"version": row.version, "idempotency_key": "signed-file-retry"}
            )
            integration.process_finance_approval_read_job(retry["id"])
            row.refresh_from_db()
            # A re-read downloads the file once more, only to verify the archived bytes
            # are unchanged (a swapped file behind the same link must not be trusted).
            assert [str(url) for url in requests] == [signed, signed]
        assert integration.queue_part_time_attachments(row.pk, generation=generation) == 1
        integration.archive_part_time_attachment(row.pk, key, generation=generation)
        services.import_part_time_attachment(row.pk, key, generation=generation)
        services.ensure_part_time_approval_cost(row.pk, generation=generation)
        if not attempt:
            assert [str(url) for url in requests] == [signed]
    assert row.read_jobs.filter(state="SUCCEEDED").count() == 2
    # Archiving still downloads once: the second archive call reuses the stored file.
    assert [str(url) for url in requests] == [signed, signed]
    stored = row.part_time_archives.get()
    assert (stored.state, stored.attempts, stored.byte_count) == ("ARCHIVED", 1, len(content))
    line = PartTimeSettlementLine.objects.get()
    assert (line.import_batch.attachment_id, line.row_number, line.amount) == (
        stored.pk,
        2,
        Decimal("1.23"),
    )
    cost = PartTimeApprovalCost.objects.get()
    assert (cost.project_id, cost.amount) == (project.pk, Decimal("80.10"))
    detail = services.part_time_settlement_detail(finance, row.pk)
    assert detail["attachment_read_status"] == "READ"
    assert detail["attachments"][0]["status"] == "CONTROLLED"
    response = integration.part_time_settlement_attachment(finance, row.pk, 0)
    assert b"".join(response.streaming_content) == content
    assert response["Cache-Control"] == "no-store, private"
    assert response["X-Content-Type-Options"] == "nosniff"
    evidence = repr(
        (
            row.attachments,
            row.approved_snapshot,
            list(row.read_jobs.values("result_snapshot")),
            detail,
            caplog.text,
        )
    )
    assert all(
        value not in evidence
        for value in ("files.feishu.cn", "test%2Fvalue", "sheet-local", "000000000000000000")
    )


def test_incomplete_manifest_status_respects_attachment_read_permission(
    config, settings, monkeypatch
):
    row = payment_with_files(settings, monkeypatch, ["https://invalid.example/file#sheet"])
    assert row.read_status == "READ" and row.approved_amount == Decimal("80.10")
    assert row.source_completeness["attachments"] is False
    actor, person = actor_for(settings, config.company, "integration.view_finance_approval")
    fields(person, "finance_approval")
    detail = services.part_time_settlement_detail(actor, row.pk)
    assert detail["attachments"] == []
    assert detail["attachment_read_status"] == "UNAVAILABLE"
    assert services.part_time_settlements(actor, attachment_status="UNAVAILABLE")["total"] == 1
    grant_operation(person, "iam.fin_finance_approval_attachments_view", effect="deny")
    assert services.part_time_settlement_detail(actor, row.pk)["attachment_read_status"] is None
    with pytest.raises(PermissionDenied):
        services.part_time_settlements(actor, attachment_status="UNAVAILABLE")
    with pytest.raises(PermissionDenied):
        integration.part_time_settlement_attachment(actor, row.pk, 0)


def test_refetched_signed_original_requires_current_export_permission(
    config, settings, monkeypatch
):
    record, source = normalized_record(settings, config, project=True)
    controls = json.loads(source.form_json)
    controls[-1]["value"][0] = "https://files.feishu.cn/review-original?sig=fresh%2Bvalue#sheet"
    source = replace(source, form_json=json.dumps(controls))
    monkeypatch.setattr(FeishuFinanceApprovalClient, "fetch_instance", lambda *args: source)
    actor, person = actor_for(settings, config.company, "integration.view_finance_approval")
    fields(person, "finance_approval")
    requests = []

    def respond(request):
        requests.append(str(request.url))
        return httpx.Response(200, content=b"controlled-test-file")

    monkeypatch.setattr(
        finance_approval_downloads,
        "download_attachment_bytes",
        partial(download_attachment_bytes, transport=httpx.MockTransport(respond)),
    )
    response = integration.finance_approval_attachment(actor, record.pk, 0)
    assert b"".join(response.streaming_content) == b"controlled-test-file"
    grant_operation(person, "iam.fin_finance_approval_attachments_export", effect="deny")
    with pytest.raises(PermissionDenied):
        integration.finance_approval_attachment(actor, record.pk, 0)
    assert requests == ["https://files.feishu.cn/review-original?sig=fresh%2Bvalue"]


def test_complete_empty_manifest_stays_distinct_from_unavailable(
    config, settings, monkeypatch, finance
):
    row = payment_with_files(settings, monkeypatch, [])
    assert row.source_completeness["attachments"] is True
    assert (
        services.part_time_settlement_detail(finance, row.pk)["attachment_read_status"] == "PENDING"
    )
    assert services.part_time_settlements(finance, attachment_status="UNAVAILABLE")["total"] == 0


def test_legacy_reference_mismatch_rejects_changed_attachment_content(
    config, settings, monkeypatch
):
    original_content = b"original-content"
    changed_content = b"changed-content"
    row = imports.prepare(config, monkeypatch, copies=1)
    archive = row.part_time_archives.get()
    legacy_reference = "urlsha256-legacy-reference"
    storage = InMemoryStorage()
    storage.save("replaced.xlsx", ContentFile(original_content))
    monkeypatch.setattr(finance_approval_archive, "default_storage", storage)
    archive.source_reference = legacy_reference
    archive.state = "ARCHIVED"
    archive.storage_name = "replaced.xlsx"
    archive.content_digest = hashlib.sha256(original_content).hexdigest()
    archive.byte_count = len(original_content)
    archive.save()
    monkeypatch.setattr(finance_approval_archive, "_download", lambda *_args: changed_content)

    integration.archive_part_time_attachment(
        row.pk, archive.occurrence_key, generation=row.approved_generation
    )
    archive.refresh_from_db()
    assert archive.state == "FAILED"
    assert archive.error_code == "part_time_attachment_changed"


def test_reread_same_attachment_reference_rejects_changed_content_without_replacing_archive(
    config, monkeypatch, finance
):
    row = imports.prepare(config, monkeypatch, copies=1)
    archive = row.part_time_archives.get()
    before_snapshot = row.approved_snapshot
    before_digest = archive.content_digest
    archive.state = "FAILED"
    archive.save(update_fields=["state"])
    monkeypatch.setattr(finance_approval_archive, "_download", lambda *_args: b"changed-content")
    fixtures.source(
        monkeypatch,
        fixtures.facts(
            attachments=[
                {
                    "name": "固定.xlsx",
                    "source_reference": "file",
                    "source_field_id": "field",
                    "status": "CONTROLLED",
                }
            ]
        ),
    )
    retry = integration.retry_finance_approval_read(
        finance, row.pk, {"version": row.version, "idempotency_key": "same-reference-changed"}
    )
    integration.process_finance_approval_read_job(retry["id"])
    row.refresh_from_db()
    job = FinanceApprovalReadJob.objects.get(pk=retry["id"])
    archive.refresh_from_db()

    assert job.state == "FAILED"
    assert job.error_code == "part_time_attachment_changed"
    assert row.failure_reason == "发佣附件已变更，请财务核对"
    assert row.approved_snapshot == before_snapshot
    assert archive.content_digest == before_digest


def test_retry_replaces_residual_file_without_digest_before_publishing_archive(config, monkeypatch):
    old_content = b"old-residual-content"
    new_content = b"new-source-content"
    row = imports.prepare(config, monkeypatch, copies=1)
    archive = row.part_time_archives.get()
    storage = InMemoryStorage()
    storage.save("residual.xlsx", ContentFile(old_content))
    monkeypatch.setattr(finance_approval_archive, "default_storage", storage)
    archive.state = "PENDING"
    archive.storage_name = "residual.xlsx"
    archive.content_digest = ""
    archive.save(update_fields=["state", "storage_name", "content_digest"])
    monkeypatch.setattr(finance_approval_archive, "_download", lambda *_args: new_content)

    integration.archive_part_time_attachment(
        row.pk,
        archive.occurrence_key,
        generation=row.approved_generation,
        verify_source=True,
    )
    archive.refresh_from_db()

    assert archive.state == "ARCHIVED"
    assert archive.content_digest == hashlib.sha256(new_content).hexdigest()
    assert archive.storage_name != "residual.xlsx"
    with storage.open(archive.storage_name, "rb") as handle:
        assert handle.read() == new_content
    with storage.open("residual.xlsx", "rb") as handle:
        assert handle.read() == old_content
    assert (
        finance_approval_archive.read_part_time_attachment(
            row.pk, archive.occurrence_key, generation=row.approved_generation
        )
        == new_content
    )


@pytest.mark.parametrize("ambiguous", [False, True])
def test_source_details_cost_and_cash_remain_independent_through_retries_and_corrections(
    config, monkeypatch, identity_keys, finance, ambiguous
):
    project = Project.objects.create(
        project_code="CHAIN",
        project_name="Chain",
        customer=Customer.objects.create(customer_name="Synthetic"),
    )
    monkeypatch.setattr(
        imports,
        "facts",
        lambda **kw: fixtures.facts(
            "10000", project_code=project.project_code, project_name=project.project_name, **kw
        ),
    )
    row = imports.prepare(config, monkeypatch)
    content = workbook([["合成", "000000000000000000", "4500"]])
    monkeypatch.setattr(integration, "read_part_time_attachment", lambda *a, **k: content)
    if ambiguous:
        services.create_external_subject("合成")
        services.create_external_subject("合成")
    for _ in range(2):
        for archive in row.part_time_archives.all():
            services.import_part_time_attachment(
                row.pk, archive.occurrence_key, generation=row.approved_generation
            )
        services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    assert PartTimeSettlementLine.objects.count() == 2
    assert PartTimeSettlementLine.objects.aggregate(total=Sum("amount"))["total"] == 9000
    assert ExternalWorkSubject.objects.count() == (2 if ambiguous else 1)
    assert PartTimeApprovalCost.objects.get().amount == 10000
    assert CashJournalEntry.objects.count() == 0
    source_before = integration.part_time_source_snapshot(
        row.pk, generation=row.approved_generation
    )
    command = dict(
        bank_account_id=default_cash_account().pk,
        business_date="2026-01-03",
        payer="Synthetic",
        summary="Synthetic bank fact",
        expense="10000",
        idempotency_key="chain-cash",
        allocations=[dict(finance_approval_id=row.pk, amount="6000")],
    )
    entry = services.cash_create_entry(finance, command)
    assert services.cash_create_entry(finance, command)["id"] == entry["id"]

    def projections(paid):
        old = integration.finance_approval_detail(finance, row.pk)
        new = services.part_time_settlement_detail(finance, row.pk)
        assert old["id"] == new["id"] == row.pk
        assert old["paid_amount"] == new["paid_amount"] == f"{paid:.2f}"
        assert old["unpaid_amount"] == new["unpaid_amount"] == f"{10000 - paid:.2f}"
        assert services.part_time_cost_projection([row.pk])[row.pk]["amount"] == "10000.00"

    projections(6000)
    if ambiguous:
        line = PartTimeSettlementLine.objects.first()
        assert line.subject_id is None
        services.link_part_time_settlement_person(
            finance,
            line.pk,
            dict(
                subject_id=None,
                confirmed=True,
                confirmation_result="Synthetic confirmed distinct person",
                version=line.version,
                idempotency_key="chain-person",
            ),
        )
        projections(6000)
        assert (
            integration.part_time_source_snapshot(row.pk, generation=row.approved_generation)
            == source_before
        )
    reduced = change(finance, entry, row)
    projections(4000)
    appended = services.cash_append_allocations(
        finance,
        entry["id"],
        dict(
            version=reduced["version"],
            idempotency_key="chain-append",
            allocations=[dict(finance_approval_id=row.pk, amount="2000")],
        ),
    )
    projections(6000)
    for allocation in list(appended["allocations"]):
        appended = services.cash_unlink_allocation(
            finance,
            entry["id"],
            allocation["id"],
            dict(
                version=appended["version"],
                idempotency_key=f"unlink-{allocation['id']}",
                reason="Synthetic correction",
            ),
        )
    projections(0)
    assert CashJournalEntry.objects.count() == 1
    saved = CashJournalEntry.objects.get()
    assert saved.expense == Decimal("10000") and saved.bank_account_id == command["bank_account_id"]
    assert PartTimeApprovalCost.objects.count() == 1
    assert PartTimeSettlementLine.objects.count() == 2
    assert (
        integration.part_time_source_snapshot(row.pk, generation=row.approved_generation)
        == source_before
    )


def test_failed_attachment_and_missing_identity_keys_allow_cost_cash_and_source_discrepancy(
    config, monkeypatch, settings, finance
):
    project = Project.objects.create(
        project_code="FAIL-CHAIN",
        project_name="Failed detail",
        customer=Customer.objects.create(customer_name="Synthetic"),
    )
    monkeypatch.setattr(
        imports,
        "facts",
        lambda **kw: fixtures.facts(
            "10000", project_code=project.project_code, project_name=project.project_name, **kw
        ),
    )
    row = imports.prepare(config, monkeypatch, copies=1)
    archive = row.part_time_archives.get()
    archive.state = "FAILED"
    archive.error_code = "part_time_archive_failed"
    archive.save()
    settings.PART_TIME_IDENTITY_ENCRYPTION_KEYS = {}
    services.ensure_part_time_approval_cost(row.pk, generation=row.approved_generation)
    before = integration.part_time_source_snapshot(row.pk, generation=row.approved_generation)
    entry = services.cash_create_entry(
        finance,
        dict(
            bank_account_id=default_cash_account().pk,
            business_date="2026-01-03",
            payer="Synthetic",
            summary="Actual expense with failed attachment",
            expense="6000",
            idempotency_key="failed-file-cash",
            allocations=[dict(finance_approval_id=row.pk, amount="6000")],
        ),
    )
    fixtures.source(monkeypatch, fixtures.facts("99999", project_code="missing", attachments=[]))
    retry = integration.retry_finance_approval_read(
        finance, row.pk, dict(version=row.version, idempotency_key="changed-source")
    )
    integration.process_finance_approval_read_job(retry["id"])
    row.refresh_from_db()
    assert row.approved_amount == 10000 and row.project_id == project.pk
    assert (
        integration.part_time_source_snapshot(row.pk, generation=row.approved_generation)["digest"]
        == before["digest"]
    )
    detail = services.part_time_settlement_detail(finance, row.pk)
    assert detail["paid_amount"] == "6000.00" and detail["unpaid_amount"] == "4000.00"
    assert detail["approved_amount"] == "10000.00"
    assert detail["failure_reason"] == "飞书审批单与审批通过时不一致，已保留原金额、项目和附件"
    assert row.read_jobs.get(pk=retry["id"]).error_code == "part_time_source_discrepancy"
    assert services.part_time_cost_projection([row.pk])[row.pk]["amount"] == "10000.00"
    assert CashJournalEntry.objects.get(pk=entry["id"]).expense == 6000
    assert PartTimeSettlementLine.objects.count() == 0


def test_snapshot_comparison_keeps_amount_discrepancy_over_attachment_change(
    config, monkeypatch, finance
):
    # No stored archive, so content verification passes and freeze_approved_source compares.
    row = imports.prepare(config, monkeypatch, copies=1)
    archive = row.part_time_archives.get()
    archive.state, archive.storage_name, archive.content_digest = "FAILED", "", ""
    archive.save(update_fields=["state", "storage_name", "content_digest"])
    renamed = {
        "name": "另一份.xlsx",
        "source_reference": "file",
        "source_field_id": "field",
        "status": "CONTROLLED",
    }
    fixtures.source(monkeypatch, fixtures.facts("99999", attachments=[renamed]))
    retry = integration.retry_finance_approval_read(
        finance, row.pk, {"version": row.version, "idempotency_key": "amount-and-file"}
    )
    integration.process_finance_approval_read_job(retry["id"])
    row.refresh_from_db()
    job = FinanceApprovalReadJob.objects.get(pk=retry["id"])
    assert job.state == "FAILED"
    assert job.error_code == "part_time_source_discrepancy"
    assert row.failure_reason == "飞书审批单与审批通过时不一致，已保留原金额、项目和附件"


def test_reread_with_only_attachments_removed_keeps_the_attachment_reason(
    config, monkeypatch, finance
):
    # Same amount, project and application as approved; only the attachment list changes.
    row = imports.prepare(config, monkeypatch, copies=1)
    before_snapshot = row.approved_snapshot
    fixtures.source(monkeypatch, fixtures.facts(attachments=[]))
    retry = integration.retry_finance_approval_read(
        finance, row.pk, {"version": row.version, "idempotency_key": "attachments-only"}
    )
    integration.process_finance_approval_read_job(retry["id"])
    row.refresh_from_db()
    job = FinanceApprovalReadJob.objects.get(pk=retry["id"])
    assert job.state == "FAILED"
    assert job.error_code == "part_time_attachment_changed"
    assert row.failure_reason == "发佣附件已变更，请财务核对"
    assert row.approved_snapshot == before_snapshot
