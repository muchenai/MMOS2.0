from datetime import timedelta

import pytest
from django.utils import timezone

from modules.annotation import models
from modules.annotation.use_cases import output_person_type_settings as settings_service
from modules.annotation.use_cases.output_person_type_registry import registry_snapshot
from modules.iam.models import User
from modules.integration.dto.project_tables import OUTPUT_COLUMNS

pytestmark = pytest.mark.django_db


def custom_type():
    actor = User.objects.create(username="type-admin", is_superuser=True)
    return settings_service.create_output_person_type(
        actor, name="新团队", aliases=["Custom"], registry_version=registry_snapshot()["version"]
    ), actor


def test_custom_alias_sync_freezes_registry_identity_and_billing(sync_fixture):
    item, actor = custom_type()
    f = sync_fixture
    row = f.row(工号="", 姓名="外部A", 人员类型=" Custom ")
    first = f.sync([row])
    assert first.status == "SUCCEEDED"
    fact = models.ProjectOutputFact.objects.get()
    key, subject = fact.person_key, fact.external_subject_id
    assert fact.person_type == "Custom"
    assert fact.raw_fields["人员类型"] == " Custom "
    assert fact.person_type_snapshot["billing_key"] == item["billing_key"]
    assert first.frozen_source["person_type_registry"]["version"] == registry_snapshot()["version"]
    settings_service.update_output_person_type(
        actor,
        item["id"],
        name="新名称",
        aliases=item["aliases"],
        enabled=False,
        notes="",
        version=item["version"],
        registry_version=registry_snapshot()["version"],
    )
    second = f.sync([row, f.row(工号="", 姓名="新人员", 人员类型="Custom")])
    assert second.status == "PARTIAL"
    fact.refresh_from_db()
    assert (fact.person_key, fact.external_subject_id) == (key, subject)
    assert fact.person_type_snapshot["type_name"] == "新团队"
    assert models.ProjectOutputFact.objects.count() == 1


def test_preview_confirms_snapshots_without_replacing_saved_report(sync_fixture):
    from modules.annotation.use_cases import output_person_type_reclassification as reclass

    item, actor = custom_type()
    f = sync_fixture
    assert (
        f.sync([f.row(工号="", 姓名="外部A", 人员类型="外部", 外部人员类型="Custom")]).status
        == "SUCCEEDED"
    )
    fact = models.ProjectOutputFact.objects.get()
    fact.person_type_snapshot = {}
    fact.save()
    preview = reclass.preview_output_person_type_reclassification(actor, project_id=f.project.pk)
    assert preview["changed_count"] == 1
    from uuid import uuid4

    key = uuid4()
    applied = reclass.confirm_output_person_type_reclassification(
        actor, preview["id"], idempotency_key=key
    )
    assert applied["updated_count"] == 1
    assert (
        reclass.confirm_output_person_type_reclassification(
            actor, preview["id"], idempotency_key=key
        )
        == applied
    )
    fact.refresh_from_db()
    assert fact.person_type_snapshot["billing_key"] == item["billing_key"]


@pytest.mark.parametrize(
    "change", ["registry", "fact", "source", "mapping", "expired", "active_job"]
)
def test_confirm_rejects_stale_preview_atomically(sync_fixture, change):
    from uuid import uuid4

    from django.utils import timezone
    from ninja.errors import HttpError

    from modules.annotation.use_cases import output_person_type_reclassification as reclass

    item, actor = custom_type()
    f = sync_fixture
    f.sync([f.row(工号="", 姓名="外部A", 人员类型="Custom")])
    fact = models.ProjectOutputFact.objects.get()
    fact.person_type_snapshot = {}
    fact.save()
    preview = reclass.preview_output_person_type_reclassification(actor, project_id=f.project.pk)
    before_revisions = models.ProjectOutputRevision.objects.count()
    if change == "registry":
        settings_service.update_output_person_type(
            actor,
            item["id"],
            name="新名",
            aliases=[],
            enabled=True,
            notes="",
            version=item["version"],
            registry_version=registry_snapshot()["version"],
        )
    elif change == "fact":
        models.ProjectOutputFact.objects.filter(pk=fact.pk).update(person_name="changed")
    elif change == "source":
        models.ProjectOutputConfiguration.objects.filter(project=f.project).update(version=99)
    elif change == "mapping":
        models.ExternalSourceIdentity.objects.filter(project=f.project).update(version=99)
    elif change == "expired":
        models.OutputPersonTypeReclassification.objects.filter(pk=preview["id"]).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
    else:
        f.job()
    with pytest.raises(HttpError) as failure:
        reclass.confirm_output_person_type_reclassification(
            actor, preview["id"], idempotency_key=uuid4()
        )
    assert failure.value.status_code == 409
    fact.refresh_from_db()
    assert fact.person_type_snapshot == {}
    assert models.ProjectOutputRevision.objects.count() == before_revisions


def test_preview_unknown_external_category_is_conflict_not_success(sync_fixture):
    from modules.annotation.use_cases import output_person_type_reclassification as reclass

    _, actor = custom_type()
    f = sync_fixture
    assert (
        f.sync([f.row(工号="", 姓名="外部A", 人员类型="外部", 外部人员类型="兼职")]).status
        == "SUCCEEDED"
    )
    # Simulate retained historical evidence; new imports quarantine this value.
    fact = models.ProjectOutputFact.objects.get()
    fact.normalized_fields["外部人员类型"] = "Unknown"
    fact.raw_fields["外部人员类型"] = "Unknown"
    fact.person_type_snapshot = {}
    fact.save()
    preview = reclass.preview_output_person_type_reclassification(actor, project_id=f.project.pk)
    assert preview["conflict_count"] == 1
    assert preview["changed_count"] == 0
    assert preview["items"][0]["can_apply"] is False


def test_confirmation_reconciliation_failure_rolls_back_snapshots_and_revisions(
    sync_fixture, monkeypatch
):
    from uuid import uuid4

    from modules.annotation.use_cases import output_person_type_reclassification as reclass

    _, actor = custom_type()
    f = sync_fixture
    f.sync([f.row(工号="", 姓名="外部A", 人员类型="Custom")])
    fact = models.ProjectOutputFact.objects.get()
    fact.person_type_snapshot = {}
    fact.save()
    preview = reclass.preview_output_person_type_reclassification(actor, project_id=f.project.pk)
    revisions = models.ProjectOutputRevision.objects.count()

    def failure(*args, **kwargs):
        raise ValueError("reconciliation failed")

    monkeypatch.setattr(
        "modules.annotation.use_cases.external_output_identity.merge_external_output_participation",
        failure,
    )
    with pytest.raises(ValueError):
        reclass.confirm_output_person_type_reclassification(
            actor, preview["id"], idempotency_key=uuid4()
        )
    fact.refresh_from_db()
    assert fact.person_type_snapshot == {}
    assert models.ProjectOutputRevision.objects.count() == revisions
    assert models.OutputPersonTypeReclassification.objects.get(pk=preview["id"]).status == "PREVIEW"


def test_preview_requires_configuration_and_independent_output_scope(sync_fixture, settings):
    from django.core.exceptions import PermissionDenied
    from tests.granular_helpers import grant_operation

    from modules.annotation.use_cases import output_person_type_reclassification as reclass

    f = sync_fixture
    with pytest.raises(PermissionDenied):
        reclass.preview_output_person_type_reclassification(f.actor, project_id=f.project.pk)
    grant_operation(f.person, "annotation.configure_output_person_types")
    assert (
        reclass.output_person_type_reclassification_projects(f.actor)["items"][0]["id"]
        == f.project.pk
    )
    grant_operation(f.person, "annotation.view_project_output", "all", effect="deny")
    assert reclass.output_person_type_reclassification_projects(f.actor)["total"] == 0
    with pytest.raises(PermissionDenied):
        reclass.preview_output_person_type_reclassification(f.actor, project_id=f.project.pk)


def test_preview_is_bounded_and_details_truncated(sync_fixture):
    from copy import copy

    from ninja.errors import HttpError

    from modules.annotation.use_cases import output_person_type_reclassification as reclass

    _, actor = custom_type()
    f = sync_fixture
    f.sync([f.row(工号="", 姓名="外部A", 人员类型="Custom")])
    original = models.ProjectOutputFact.objects.get()
    clones = []
    for index in range(100):
        clone = copy(original)
        clone.pk = None
        clone.source_record_key = f"clone-{index}"
        clones.append(clone)
    models.ProjectOutputFact.objects.bulk_create(clones)
    preview = reclass.preview_output_person_type_reclassification(actor, project_id=f.project.pk)
    assert preview["total_count"] == 101
    assert len(preview["items"]) == 100 and preview["items_truncated"]
    clones = []
    for index in range(9900):
        clone = copy(original)
        clone.pk = None
        clone.source_record_key = f"large-{index}"
        clones.append(clone)
    models.ProjectOutputFact.objects.bulk_create(clones, batch_size=500)
    with pytest.raises(HttpError) as failure:
        reclass.preview_output_person_type_reclassification(actor, project_id=f.project.pk)
    assert failure.value.status_code == 422


def test_reclassification_invalidates_exact_weeks_and_preserves_saved_results(sync_fixture):
    from copy import copy
    from datetime import date
    from uuid import uuid4

    from modules.annotation.use_cases import output_person_type_reclassification as reclass

    _, actor = custom_type()
    f = sync_fixture
    f.sync([f.row(工号="", 姓名="外部A", 人员类型="Custom")])
    fact = models.ProjectOutputFact.objects.get()
    fact.person_type_snapshot = {}
    fact.save()
    later = copy(fact)
    later.pk = None
    later.source_record_key = "later"
    later.work_date = date(2026, 10, 24)
    later.save()
    reports = [
        models.OperatingWeeklyReport.objects.create(
            project=f.project,
            week_start=date(2026, 10, day),
            created_by=actor,
            first_submitted_at=timezone.now(),
            idempotency_key=f"week-{day}",
            request_digest=f"week-{day}",
            result={"profit": "50"},
            calculation_version=1,
            calculation_status="SUCCEEDED",
        )
        for day in [9, 16, 23]
    ]
    preview = reclass.preview_output_person_type_reclassification(actor, project_id=f.project.pk)
    assert preview["affected_report_count"] == 2
    applied = reclass.confirm_output_person_type_reclassification(
        actor, preview["id"], idempotency_key=uuid4()
    )
    assert applied["affected_report_count"] == 2
    for report in reports:
        report.refresh_from_db()
        assert report.result == {"profit": "50"}
    assert [report.desired_version for report in reports] == [2, 1, 2]
    assert models.OperatingReportCalculationSnapshot.objects.count() == 0


@pytest.mark.parametrize("change", ["created", "edited"])
def test_report_impact_changes_make_preview_stale(sync_fixture, change):
    from datetime import date
    from uuid import uuid4

    from ninja.errors import HttpError

    from modules.annotation.use_cases import output_person_type_reclassification as reclass

    _, actor = custom_type()
    f = sync_fixture
    f.sync([f.row(工号="", 姓名="外部A", 人员类型="Custom")])
    models.ProjectOutputFact.objects.update(person_type_snapshot={})

    def report():
        return models.OperatingWeeklyReport.objects.create(
            project=f.project,
            week_start=date(2026, 10, 9),
            created_by=actor,
            first_submitted_at=timezone.now(),
            idempotency_key="impact",
            request_digest="impact",
        )

    existing = report() if change == "edited" else None
    preview = reclass.preview_output_person_type_reclassification(actor, project_id=f.project.pk)
    if existing:
        models.OperatingWeeklyReport.objects.filter(pk=existing.pk).update(version=2)
    else:
        report()
    with pytest.raises(HttpError) as failure:
        reclass.confirm_output_person_type_reclassification(
            actor, preview["id"], idempotency_key=uuid4()
        )
    assert failure.value.status_code == 409


def test_job_registry_is_captured_before_io_and_reused_on_retry(sync_fixture, monkeypatch):
    from modules.annotation.use_cases import output_sync
    from modules.integration import services as integration
    from modules.integration.dto.project_tables import ProjectTableSnapshot

    item, actor = custom_type()
    f = sync_fixture
    job = f.job()
    version = registry_snapshot()["version"]
    calls = []

    def read(current, **kwargs):
        current.refresh_from_db()
        calls.append(current.frozen_source["person_type_registry"]["version"])
        if len(calls) == 1:
            settings_service.update_output_person_type(
                actor,
                item["id"],
                name=item["name"],
                aliases=item["aliases"],
                enabled=False,
                notes="",
                version=item["version"],
                registry_version=version,
            )
            raise integration.ProjectTableSourceError("feishu_unavailable")
        row = f.row(工号="", 姓名="重试外部A", 人员类型="Custom")
        return ProjectTableSnapshot(
            tuple(OUTPUT_COLUMNS), (row,), True, "SOURCE", (), deletion_verified=True
        )

    monkeypatch.setattr(output_sync, "read_source", read)
    assert output_sync.execute_output_sync(job.pk)["status"] == "QUEUED"
    assert output_sync.execute_output_sync(job.pk)["status"] == "SUCCEEDED"
    assert calls == [version, version]
    assert models.ProjectOutputFact.objects.get().person_type_snapshot["revision"] == version


def test_resync_preserves_manual_split_subject_and_raw_keys_after_type_rename(sync_fixture):
    item, actor = custom_type()
    f = sync_fixture
    row = f.row(工号="", 姓名="手工拆分A", 人员类型="Custom")
    f.sync([row])
    fact = models.ProjectOutputFact.objects.get()
    key = fact.person_key
    subject = models.ExternalWorkSubject.objects.create(
        subject_code="manual", display_name="手工主体"
    )
    fact.external_subject = subject
    fact.save()
    settings_service.update_output_person_type(
        actor,
        item["id"],
        name="新展示名称",
        aliases=item["aliases"],
        enabled=True,
        notes="",
        version=item["version"],
        registry_version=registry_snapshot()["version"],
    )
    assert f.sync([row]).status == "SUCCEEDED"
    fact.refresh_from_db()
    assert (fact.person_key, fact.external_subject_id) == (key, subject.pk)
    assert models.ExternalSourceIdentity.objects.count() == 1
    assert models.ProjectOutputFact.objects.count() == 1


def test_disabled_legacy_existing_record_retains_billing_but_new_row_is_rejected(sync_fixture):
    f = sync_fixture
    row = f.row(工号="", 姓名="历史兼职", 人员类型="兼职")
    f.sync([row])
    fact = models.ProjectOutputFact.objects.get()
    fact.person_type_snapshot = {}
    fact.save()
    actor = User.objects.create(username="legacy-type-admin", is_superuser=True)
    item = models.OutputPersonType.objects.get(billing_key="兼职")
    settings_service.update_output_person_type(
        actor,
        item.pk,
        name=item.name,
        aliases=[],
        enabled=False,
        notes="",
        version=item.version,
        registry_version=registry_snapshot()["version"],
    )
    job = f.sync([row, f.row(工号="", 姓名="新增兼职", 人员类型="兼职")])
    assert job.status == "PARTIAL"
    fact.refresh_from_db()
    assert fact.person_type_snapshot["billing_key"] == "兼职"
    assert models.ProjectOutputFact.objects.count() == 1


def test_current_employee_claim_is_conflict_and_preserves_external_subject(sync_fixture):
    from uuid import uuid4

    from modules.annotation.use_cases import output_person_type_reclassification as reclass
    from modules.hr.models import Person

    _, actor = custom_type()
    f = sync_fixture
    f.sync([f.row(工号="CLAIMED-ID", 姓名="原外部", 人员类型="Custom")])
    fact = models.ProjectOutputFact.objects.get()
    subject_id = fact.external_subject_id
    Person.objects.create(employee_no="CLAIMED-ID", name="新人员", person_type="INTERNAL")
    preview = reclass.preview_output_person_type_reclassification(actor, project_id=f.project.pk)
    assert preview["conflict_count"] == 1
    assert preview["items"][0]["reason"] == "IDENTITY_CONFLICT"
    reclass.confirm_output_person_type_reclassification(
        actor, preview["id"], idempotency_key=uuid4()
    )
    fact.refresh_from_db()
    assert fact.person_id is None and fact.external_subject_id == subject_id


def test_employee_claim_after_preview_is_stale(sync_fixture):
    from uuid import uuid4

    from ninja.errors import HttpError

    from modules.annotation.use_cases import output_person_type_reclassification as reclass
    from modules.hr.models import Person

    _, actor = custom_type()
    f = sync_fixture
    f.sync([f.row(工号="CLAIMED-LATER", 姓名="原外部", 人员类型="Custom")])
    preview = reclass.preview_output_person_type_reclassification(actor, project_id=f.project.pk)
    Person.objects.create(employee_no="CLAIMED-LATER", name="新人员", person_type="INTERNAL")
    with pytest.raises(HttpError) as failure:
        reclass.confirm_output_person_type_reclassification(
            actor, preview["id"], idempotency_key=uuid4()
        )
    assert failure.value.status_code == 409
