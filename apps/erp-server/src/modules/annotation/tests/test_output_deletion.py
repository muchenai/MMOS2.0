from decimal import Decimal

from modules.annotation import models, services
from modules.integration.dto.project_tables import OUTPUT_COLUMNS


def test_failed_or_partial_source_read_never_deletes_saved_facts(sync_fixture):
    f = sync_fixture
    f.sync([f.row()])
    j = f.sync([], complete=False)
    services.verify_output_source_deletions(j.pk)
    assert models.ProjectOutputFact.objects.get().output_quantity == Decimal("10")
    assert not models.ProjectOutputDeletionLog.objects.exists()


def test_confirmed_deletion_removes_fact_and_revisions(sync_fixture):
    f = sync_fixture
    f.sync([f.row()])
    j = f.sync([], headers=tuple(OUTPUT_COLUMNS))
    assert j.deleted_count == 1
    assert not models.ProjectOutputFact.objects.exists()
    assert not models.ProjectOutputRevision.objects.exists()
    log = models.ProjectOutputDeletionLog.objects.get()
    assert log.actor_id == f.actor.pk and log.count == 1


def test_duplicate_rows_block_deletion_evidence(sync_fixture):
    f = sync_fixture
    f.sync([f.row()])
    j = f.sync([f.row(姓名="OTHER"), f.row(姓名="OTHER")])
    assert j.deleted_count == 0
    assert models.ProjectOutputFact.objects.exists()


def test_replaced_source_never_deletes_retired_facts(sync_fixture):
    f = sync_fixture
    f.sync([f.row()])
    models.ProjectOutputConfiguration.objects.filter(pk=f.config.pk).update(logical_source_id="new")
    j = f.job()
    j.status = "SUCCEEDED"
    j.save()
    services.verify_output_source_deletions(j.pk)
    assert models.ProjectOutputFact.objects.exists()


def test_recent_job_cannot_delete_historical_fact(sync_fixture):
    from datetime import date

    f = sync_fixture
    f.sync([f.row()])
    models.ProjectOutputFact.objects.update(work_date=date(2026, 9, 1))
    j = f.sync([], headers=tuple(OUTPUT_COLUMNS))
    assert j.deleted_count == 0
    assert models.ProjectOutputFact.objects.exists()


def base_source(f):
    f.config.locator = dict(kind="BASE", document_id="base1", table_id="table1", view_id="view1")
    f.config.save()


def test_base_forbidden_id_preserves_fact(sync_fixture, monkeypatch):
    from modules.integration import services as integration

    f = sync_fixture
    base_source(f)
    monkeypatch.setattr(
        integration,
        "verify_project_table_records",
        lambda *a: integration.ProjectTableDeletionEvidence((), ("r1",)),
    )
    f.sync([integration.ProjectTableRow("r1", f.row().values)])
    j = f.sync([], headers=tuple(OUTPUT_COLUMNS))
    assert models.ProjectOutputFact.objects.exists()
    assert j.deleted_count == 0 and j.deletion_status == "PENDING_VERIFICATION"


def test_base_absent_id_purges_associated_errors_and_revisions(sync_fixture, monkeypatch):
    from modules.integration import services as integration

    f = sync_fixture
    base_source(f)
    monkeypatch.setattr(
        integration,
        "verify_project_table_records",
        lambda *a: integration.ProjectTableDeletionEvidence((), ()),
    )
    f.sync([integration.ProjectTableRow("r1", f.row().values)])
    f.sync([integration.ProjectTableRow("r1", f.row(产出量="bad").values)])
    assert models.ProjectOutputError.objects.count() == 1
    monkeypatch.setattr(
        integration,
        "verify_project_table_records",
        lambda *a: integration.ProjectTableDeletionEvidence(("r1",), ()),
    )
    j = f.sync([], headers=tuple(OUTPUT_COLUMNS))
    assert j.deleted_count == 1
    assert not models.ProjectOutputFact.objects.exists()
    assert not models.ProjectOutputRevision.objects.exists()
    assert not models.ProjectOutputError.objects.exists()


def test_missing_sheet_revision_preserves_facts(sync_fixture, monkeypatch):
    from modules.annotation.use_cases import output_sources
    from modules.integration import services as integration

    f = sync_fixture
    f.sync([f.row()])
    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *a, **kw: integration.ProjectTableSnapshot(
            tuple(f.row().values), (), True, "SOURCE", ()
        ),
    )
    j = f.job()
    services.execute_output_sync(j.pk)
    assert models.ProjectOutputFact.objects.exists()
