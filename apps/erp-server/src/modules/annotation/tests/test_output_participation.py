from datetime import date

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied

from modules.annotation import models, services
from modules.hr.models import Person


@pytest.fixture(autouse=True)
def roster_access(output_fixture):
    output_fixture.project.is_legacy = False
    output_fixture.project.project_origin = "HISTORICAL_IMPORT"
    output_fixture.project.save(update_fields=["is_legacy", "project_origin"])
    output_fixture.actor.user_permissions.add(
        Permission.objects.get(codename="view_project", content_type__app_label="annotation")
    )


def test_sync_adds_output_people_without_creating_active_members(sync_fixture):
    f = sync_fixture
    person = Person.objects.create(employee_no="OUTPUT-PERSON", name="产出人员")
    row = f.row(工号=person.employee_no, 姓名="表格旧名字", 产出量="0")
    job = f.sync([row, f.row()])
    assert job.status == "SUCCEEDED"
    roster = services.project_personnel(f.actor, f.project.pk)
    output = next((r for r in roster if r["employee_no"] == person.employee_no), None)
    assert output is not None, "persisted output employee must appear in project personnel"
    assert output["name"] == person.name
    assert output["roles"] == []
    assert output["sources"] == ["产出同步"]
    assert output["work_types"] == ["标注"]
    assert output["first_work_date"] == date(2026, 10, 10)
    assert output["last_work_date"] == date(2026, 10, 10)
    owner = next(r for r in roster if r["employee_no"] == f.person.employee_no)
    assert owner["roles"] == ["PM"]
    assert owner["sources"] == ["职责配置", "产出同步"]
    assert not models.ProjectMember.objects.filter(project=f.project).exists()

    repeated = f.sync([row, f.row()])
    assert repeated.updated_count == 0
    links = models.ProjectOutputParticipation.objects.filter(project=f.project, person=person)
    assert links.count() == 1
    assert links.get().first_job_id == job.pk
    assert links.get().last_job_id == repeated.pk
    # An absent person is historical participation, not an automatic exit.
    f.sync([f.row()])
    assert links.exists()


def test_only_accepted_project_trial_detail_rows_link_people(sync_fixture):
    f = sync_fixture
    f.project.status = "TRIAL"
    f.project.save(update_fields=["status"])
    person = Person.objects.create(employee_no="TRIAL-PERSON", name="同名")
    excluded = Person.objects.create(employee_no="NOT-TRIAL", name="同名")
    job = f.sync(
        [
            f.row(工号=person.employee_no, 工作类型="试标"),
            f.row(工号=excluded.employee_no, 工作类型="标注"),
            f.row(工号="UNKNOWN", 姓名=person.name, 工作类型="试标"),
            f.row(工号=excluded.employee_no, 工作类型="试标", 项目名称="其他项目"),
            f.row(工号=excluded.employee_no, 工作类型="试标", 日期="2026-10-20"),
        ]
    )
    assert job.status == "PARTIAL"
    links = models.ProjectOutputParticipation.objects.filter(project=f.project)
    assert list(links.values_list("person_id", flat=True)) == [person.pk]


def test_backfill_preview_then_apply_is_idempotent_and_scoped(sync_fixture):
    f = sync_fixture
    person = Person.objects.create(employee_no="HISTORY-PERSON", name="历史参与人员")
    job = f.sync([f.row(工号=person.employee_no)])
    models.ProjectOutputParticipation.objects.all().delete()
    preview = services.reconcile_output_personnel(actor=f.actor, project_id=f.project.pk)
    assert preview["created"] == 1
    assert not preview["applied"]
    assert not models.ProjectOutputParticipation.objects.exists()
    applied = services.reconcile_output_personnel(
        actor=f.actor, project_id=f.project.pk, apply=True
    )
    assert applied["created"] == 1
    link = models.ProjectOutputParticipation.objects.get()
    assert (link.person_id, link.first_job_id) == (person.pk, job.pk)
    again = services.reconcile_output_personnel(actor=f.actor, project_id=f.project.pk, apply=True)
    assert again["created"] == again["updated"] == 0
    with pytest.raises(PermissionDenied):
        services.reconcile_output_personnel(actor=None, project_id=f.project.pk, apply=True)


def test_backfill_does_not_guess_names_or_overwrite_bound_identity(sync_fixture):
    f = sync_fixture
    f.sync([f.row()])
    models.ProjectOutputParticipation.objects.all().delete()
    fact = models.ProjectOutputFact.objects.get()
    other = Person.objects.create(employee_no="REASSIGNED", name=f.person.name)
    fact.employee_no = other.employee_no
    fact.save(update_fields=["employee_no"])
    preview = services.reconcile_output_personnel(actor=f.actor, project_id=f.project.pk)
    assert preview["created"] == 0
    assert preview["skipped"] == 1


def test_failure_rolls_back_participation_with_output_facts(sync_fixture, monkeypatch):
    from modules.annotation.use_cases import project_output_activity

    def fail(_job):
        raise RuntimeError("publication failure")

    monkeypatch.setattr(project_output_activity, "enqueue_project_output_check", fail)
    job = sync_fixture.sync([sync_fixture.row()])
    assert job.status == "QUEUED"  # Existing bounded retry policy retains the job.
    assert job.error_code == "sync_failed"
    assert not models.ProjectOutputFact.objects.exists()
    assert not models.ProjectOutputParticipation.objects.exists()


def test_summary_and_unidentified_external_rows_are_not_linked(sync_fixture):
    f = sync_fixture
    job = f.sync(
        [
            f.row(人员类型="项目汇总"),
            f.row(工号="", 人员类型="外部", 姓名="无编号外部人员"),
        ]
    )
    assert job.status == "SUCCEEDED"
    assert not models.ProjectOutputParticipation.objects.exists()


def test_date_and_work_type_merge_across_sources_keeps_single_roster_row(sync_fixture):
    f = sync_fixture
    first = f.sync([f.row(日期="2026-10-01", 工作类型="试标")])
    # A second source contributes history without erasing the first source.
    f.config.logical_source_id = "second-source"
    f.config.save(update_fields=["logical_source_id"])
    second = f.sync([f.row(日期="2026-10-14", 工作类型="质检")])
    assert second.status == first.status == "SUCCEEDED"
    rows = services.project_personnel(f.actor, f.project.pk)
    assert len(rows) == 1
    assert rows[0]["work_types"] == ["试标", "质检"]
    assert rows[0]["first_work_date"] == date(2026, 10, 1)
    assert rows[0]["last_work_date"] == date(2026, 10, 14)
    assert models.ProjectOutputParticipation.objects.count() == 2
