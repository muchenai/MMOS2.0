"""Persisted source, duplicate details, independent cost and shared cash lifecycle."""

from decimal import Decimal

import pytest
from django.db.models import Sum

import test_finance_approval_records as fixtures
import test_part_time_settlement_import as imports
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
from test_cash_allocation_changes import change
from test_finance_1030_cash import default_cash_account
from test_finance_1030_cash import finance as finance
from test_part_time_settlement_identity import identity_keys as identity_keys
from test_part_time_settlement_parser import workbook

config = fixtures.config
configure = fixtures.configure
pytestmark = pytest.mark.django_db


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
