from types import SimpleNamespace

import pytest

from modules.annotation import models
from modules.annotation.use_cases.output_person_type_registry import registry_snapshot
from modules.annotation.use_cases.output_person_types import classify_output_person
from modules.hr.models import Person


@pytest.mark.parametrize(
    "extra",
    [
        {"工号": "", "人员类型": "misspelled", "外部人员类型": ""},
        {"人员类型": "外部", "外部人员类型": "Unknown"},
        {"人员类型": "全职", "外部人员类型": "Unknown"},
    ],
)
def test_unknown_source_type_is_quarantined_with_original_error(sync_fixture, extra):
    f = sync_fixture
    job = f.sync([f.row(**extra), f.row(日期="2026-10-11")])
    assert job.status == "PARTIAL"
    assert models.ProjectOutputFact.objects.count() == 1
    error = job.row_errors.get()
    assert error.code == "person_type_unknown"
    assert error.raw_fields["人员类型"] == extra["人员类型"]
    assert error.job_id == job.pk


@pytest.mark.parametrize("source_type", ["全职", "线上实习生", "线下实习生"])
def test_non_external_type_with_employee_no_and_name_resolves_as_internal(
    sync_fixture, source_type
):
    from modules.annotation.use_cases.output_type_rejections import rejected_type_issues

    f = sync_fixture
    # Simulate an earlier historical rejection on the same record before resync.
    rejected_job = f.sync([f.row(人员类型="外部", 外部人员类型="Unknown")])
    assert rejected_job.status == "FAILED"
    assert rejected_job.row_errors.get().code == "person_type_unknown"

    job = f.sync([f.row(人员类型=source_type)])
    assert job.status == "SUCCEEDED"
    assert job.error_count == 0
    fact = models.ProjectOutputFact.objects.get()
    assert fact.person_id == f.person.pk
    assert fact.person_type == source_type
    assert fact.raw_fields["人员类型"] == source_type
    assert fact.person_type_snapshot["source_kind"] == "internal"
    assert fact.person_type_snapshot["reason"] == ""
    assert (
        rejected_type_issues(
            models.ProjectOutputError.objects.select_related("job").all(),
            list(models.ProjectOutputFact.objects.select_related("last_job").all()),
            fact.work_date,
            fact.work_date,
            jobs=list(models.ProjectOutputSyncJob.objects.all()),
        )
        == []
    )


def test_non_external_type_with_unmatched_employee_no_and_name_reports_person_not_found(
    sync_fixture,
):
    f = sync_fixture
    job = f.sync([f.row(工号="MCE99999999", 姓名="未入库内部", 人员类型="全职")])
    assert job.status == "FAILED"
    assert job.row_errors.get().code == "person_not_found"
    assert not models.ProjectOutputFact.objects.exists()


def test_non_external_type_with_external_hr_master_reports_identity_conflict(sync_fixture):
    f = sync_fixture
    external_person = Person.objects.create(
        employee_no="EXT-MASTER-1", name="主库外部人员", person_type="EXTERNAL"
    )
    job = f.sync(
        [f.row(工号=external_person.employee_no, 姓名=external_person.name, 人员类型="全职")]
    )
    assert job.status == "FAILED"
    assert job.row_errors.get().code == "identity_type_conflict"
    assert not models.ProjectOutputFact.objects.exists()


def test_non_external_type_with_registered_external_category_and_internal_employee_conflicts(
    sync_fixture,
):
    f = sync_fixture
    job = f.sync([f.row(人员类型="全职", 外部人员类型="兼职")])
    assert job.status == "FAILED"
    assert job.row_errors.get().code == "identity_type_conflict"
    assert not models.ProjectOutputFact.objects.exists()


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
    latest = f.sync([f.row(人员类型="外部", 外部人员类型="Unknown"), f.row(日期="2026-10-11")])
    assert latest.status == "PARTIAL"
    fact.refresh_from_db()
    assert fact.last_job_id == original.pk
    assert fact.normalized_fields == before
    assert not fact_has_current_attempt(fact, latest)
    assert latest.deleted_count == 0


@pytest.mark.parametrize("master", ["INTERNAL", "EXTERNAL"])
def test_unknown_explicit_type_without_employee_and_name_never_falls_back_to_master(
    sync_fixture, master
):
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
            integration.ProjectTableRow(
                "r1", f.row(人员类型="外部", 外部人员类型="Unknown").values
            ),
            integration.ProjectTableRow("r2", f.row(日期="2026-10-11").values),
        ]
    )
    assert latest.status == "PARTIAL"
    assert models.ProjectOutputFact.objects.filter(pk=fact.pk).exists()
    assert latest.deleted_count == 0
    assert latest.row_errors.get().raw_fields["外部人员类型"] == "Unknown"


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
