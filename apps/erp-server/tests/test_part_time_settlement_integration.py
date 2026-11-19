"""Persisted source, duplicate details, independent cost and shared cash lifecycle."""

import json
from dataclasses import replace
from decimal import Decimal
from functools import partial

import httpx
import pytest
from django.core.exceptions import PermissionDenied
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
from modules.integration.feishu.finance_approval_attachments import download_attachment_bytes
from modules.integration.feishu.finance_approval_client import FeishuFinanceApprovalClient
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
        assert integration.queue_part_time_attachments(row.pk, generation=generation) == 1
        integration.archive_part_time_attachment(row.pk, key, generation=generation)
        services.import_part_time_attachment(row.pk, key, generation=generation)
        services.ensure_part_time_approval_cost(row.pk, generation=generation)
    assert row.read_jobs.filter(state="SUCCEEDED").count() == 2
    assert [str(url) for url in requests] == [signed]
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
    assert "固定依据不一致" in detail["failure_reason"]
    assert row.read_jobs.get(pk=retry["id"]).error_code == "part_time_source_discrepancy"
    assert services.part_time_cost_projection([row.pk])[row.pk]["amount"] == "10000.00"
    assert CashJournalEntry.objects.get(pk=entry["id"]).expense == 6000
    assert PartTimeSettlementLine.objects.count() == 0
