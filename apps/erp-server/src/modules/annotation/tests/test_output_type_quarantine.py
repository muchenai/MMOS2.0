from types import SimpleNamespace

import pytest

from modules.annotation import models
from modules.annotation.use_cases.output_person_type_registry import registry_snapshot
from modules.annotation.use_cases.output_person_types import classify_output_person


@pytest.mark.parametrize("person_type,category", [("misspelled", ""), ("外部", "Unknown")])
def test_unknown_source_type_is_quarantined_with_original_error(
    sync_fixture, person_type, category
):
    f = sync_fixture
    job = f.sync([f.row(人员类型=person_type, 外部人员类型=category), f.row(日期="2026-10-11")])
    assert job.status == "PARTIAL"
    assert models.ProjectOutputFact.objects.count() == 1
    error = job.row_errors.get()
    assert error.code == "person_type_unknown"
    assert error.raw_fields["人员类型"] == person_type
    assert error.job_id == job.pk


@pytest.mark.parametrize("value", ["", "   ", None])
def test_blank_type_uses_verified_employee(sync_fixture, value):
    f = sync_fixture
    assert f.sync([f.row(人员类型=value)]).status == "SUCCEEDED"
    assert models.ProjectOutputFact.objects.get().person_type_snapshot["source_kind"] == "internal"


def test_bad_type_preserves_old_fact_and_marks_operating_source_stale(sync_fixture):
    from modules.annotation.use_cases.operations.sources import fact_has_current_attempt

    f = sync_fixture
    original = f.sync([f.row()])
    fact = models.ProjectOutputFact.objects.get()
    before = fact.normalized_fields.copy()
    latest = f.sync([f.row(人员类型="Unknown"), f.row(日期="2026-10-11")])
    assert latest.status == "PARTIAL"
    fact.refresh_from_db()
    assert fact.last_job_id == original.pk
    assert fact.normalized_fields == before
    assert not fact_has_current_attempt(fact, latest)
    assert latest.deleted_count == 0


@pytest.mark.parametrize("master", ["INTERNAL", "EXTERNAL"])
def test_unknown_explicit_type_never_falls_back_to_master(sync_fixture, master):
    fact = SimpleNamespace(person_type="Unknown", person_id=1, normalized_fields={})
    classification = classify_output_person(fact, master, registry=registry_snapshot(), strict=True)
    assert classification.kind == "unknown"
    assert classification.reason == "TYPE_UNRESOLVED"


def test_base_rejected_row_cannot_be_deleted_by_absence_proof(sync_fixture, monkeypatch):
    from modules.integration import services as integration

    f = sync_fixture
    f.config.locator = dict(kind="BASE", document_id="base1", table_id="table1", view_id="view1")
    f.config.save()
    monkeypatch.setattr(
        integration,
        "verify_project_table_records",
        lambda *a: integration.ProjectTableDeletionEvidence((), ()),
    )
    f.sync([integration.ProjectTableRow("r1", f.row().values)])
    fact = models.ProjectOutputFact.objects.get()
    monkeypatch.setattr(
        integration,
        "verify_project_table_records",
        lambda *a: integration.ProjectTableDeletionEvidence(("r1",), ()),
    )
    latest = f.sync(
        [
            integration.ProjectTableRow("r1", f.row(人员类型="Unknown").values),
            integration.ProjectTableRow("r2", f.row(日期="2026-10-11").values),
        ]
    )
    assert latest.status == "PARTIAL"
    assert models.ProjectOutputFact.objects.filter(pk=fact.pk).exists()
    assert latest.deleted_count == 0
    assert latest.row_errors.get().raw_fields["人员类型"] == "Unknown"


def test_missing_type_column_uses_verified_employee(sync_fixture):
    from modules.integration import services as integration

    f = sync_fixture
    values = dict(f.row().values)
    values.pop("人员类型")
    assert f.sync([integration.ProjectTableRow("", values)]).status == "SUCCEEDED"
    assert models.ProjectOutputFact.objects.get().person_type_snapshot["source_kind"] == "internal"


def test_historical_classification_is_not_rewritten_by_strict_import_policy(sync_fixture):
    fact = SimpleNamespace(person_type="Unknown", person_id=1, normalized_fields={})
    assert classify_output_person(fact, "INTERNAL", registry=registry_snapshot()).kind == "internal"


@pytest.mark.parametrize(
    "person_type,category", [("外部", "Unknown"), ("Unknown", ""), ("Unknown", "兼职")]
)
def test_unregistered_external_type_cannot_create_normal_fact(sync_fixture, person_type, category):
    f = sync_fixture
    job = f.sync([f.row(工号="", 姓名="外部人员", 人员类型=person_type, 外部人员类型=category)])
    assert job.status == "FAILED"
    assert job.row_errors.get().code == "person_type_unknown"
    assert not models.ProjectOutputFact.objects.exists()


def test_base_missing_type_does_not_reuse_unknown_historical_type(sync_fixture, monkeypatch):
    from modules.integration import services as integration

    f = sync_fixture
    f.config.locator = dict(kind="BASE", document_id="base1", table_id="table1", view_id="view1")
    f.config.save()
    monkeypatch.setattr(
        integration,
        "verify_project_table_records",
        lambda *a: integration.ProjectTableDeletionEvidence((), ()),
    )
    f.sync([integration.ProjectTableRow("r1", f.row().values)])
    fact = models.ProjectOutputFact.objects.get()
    fact.person_type = "Unknown"
    fact.raw_fields["人员类型"] = "Unknown"
    fact.person_type_snapshot = {}
    fact.save()
    values = dict(f.row().values)
    values.pop("人员类型")
    latest = f.sync([integration.ProjectTableRow("r1", values)])
    assert latest.status == "SUCCEEDED"
    fact.refresh_from_db()
    assert fact.person_type_snapshot["source_kind"] == "internal"
