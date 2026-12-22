from dataclasses import replace
from datetime import date, datetime

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from modules.annotation import models, services
from modules.hr.models import Candidate, Person, PersonnelChange, Resignation


@pytest.fixture(autouse=True)
def roster_access(output_fixture):
    output_fixture.project.is_legacy = False
    output_fixture.project.project_origin = "HISTORICAL_IMPORT"
    output_fixture.project.save(update_fields=["is_legacy", "project_origin"])
    output_fixture.actor.user_permissions.add(
        Permission.objects.get(codename="view_project", content_type__app_label="annotation")
    )


def test_sync_adds_output_people_and_creates_current_internal_membership(sync_fixture):
    f = sync_fixture
    person = Person.objects.create(employee_no="OUTPUT-PERSON", name="产出人员")
    row = f.row(工号=person.employee_no, 姓名="表格旧名字", 产出量="0")
    job = f.sync([row, f.row()])
    assert job.status == "SUCCEEDED"
    roster = services.project_personnel(f.actor, f.project.pk)
    output = next((r for r in roster if r["employee_no"] == person.employee_no), None)
    assert output is not None, "persisted output employee must appear in project personnel"
    assert output["name"] == person.name
    assert output["roles"] == ["标注员"]
    assert output["sources"] == ["项目成员", "产出同步"]
    assert output["current_member"] is True
    assert output["work_types"] == ["标注"]
    assert output["first_work_date"] == date(2026, 10, 10)
    assert output["last_work_date"] == date(2026, 10, 10)
    owner = next(r for r in roster if r["employee_no"] == f.person.employee_no)
    assert owner["roles"] == ["PM", "标注员"]
    assert owner["sources"] == ["职责配置", "项目成员", "产出同步"]
    member = models.ProjectMember.objects.get(project=f.project, person=person)
    assert member.status == "ACTIVE"
    assert member.project_role == "ANNOTATOR"
    assert member.work_type == "标注"

    repeated = f.sync([row, f.row()])
    assert repeated.updated_count == 0
    links = models.ProjectOutputParticipation.objects.filter(project=f.project, person=person)
    assert links.count() == 1
    assert links.get().first_job_id == job.pk
    assert links.get().last_job_id == repeated.pk
    # An absent person is historical participation, not an automatic exit.
    f.sync([f.row()])
    assert links.exists()


def test_quality_output_creates_a_qc_member_instead_of_a_qa_role(sync_fixture):
    f = sync_fixture
    person = Person.objects.create(employee_no="OUTPUT-QC-PERSON", name="质检人员")
    job = f.sync([f.row(工号=person.employee_no, 工作类型="质检"), f.row()])
    assert job.status == "SUCCEEDED"
    member = models.ProjectMember.objects.get(project=f.project, person=person)
    # 执行角色记为 QC；QA（质控组长）只来自显式指派，名单中不再与之同名。
    assert member.project_role == "QC"
    roster = services.project_personnel(f.actor, f.project.pk)
    row = next(r for r in roster if r["employee_no"] == person.employee_no)
    assert row["roles"] == ["质检员"]


def test_migration_renames_only_output_qa_member_roles(output_fixture):
    from importlib import import_module

    from django.apps import apps
    from django.db import connection

    migration = import_module("modules.annotation.migrations.0175_rename_output_member_qa_role")
    f = output_fixture
    people = [
        Person.objects.create(employee_no=f"QA-RENAME-{i}", name=f"改名{i}") for i in range(2)
    ]
    qa, annotator = (
        models.ProjectMember.objects.create(
            project=f.project,
            person=person,
            member_type="INTERNAL",
            project_role=role,
            status="ACTIVE",
            joined_at=timezone.now(),
            name_snapshot=person.name,
        )
        for person, role in zip(people, ("QA", "ANNOTATOR"), strict=True)
    )
    with connection.schema_editor() as editor:
        migration.rename_qa_to_qc(apps, editor)
    qa.refresh_from_db()
    annotator.refresh_from_db()
    assert (qa.project_role, annotator.project_role) == ("QC", "ANNOTATOR")
    with connection.schema_editor() as editor:
        migration.rename_qc_to_qa(apps, editor)
    qa.refresh_from_db()
    assert qa.project_role == "QA"


def test_late_output_before_resignation_creates_historical_membership(sync_fixture):
    f = sync_fixture
    person = Person.objects.create(
        employee_no="OUTPUT-LEFT-PERSON",
        name="离职后补录人员",
        employment_status=Person.EmploymentStatus.LEFT,
    )
    effective_at = timezone.make_aware(datetime(2026, 10, 20, 0, 0))
    change = PersonnelChange.objects.create(
        person=person,
        change_type="RESIGNATION",
        effective_at=effective_at,
        status="APPLIED",
    )
    Resignation.objects.create(
        person=person,
        change=change,
        status="APPLIED",
        last_working_date=date(2026, 10, 19),
    )
    f.sync([f.row(工号=person.employee_no, 日期="2026-10-10")])
    member = models.ProjectMember.objects.get(project=f.project, person=person)
    assert member.status == "EXITED"
    assert member.exited_at == effective_at
    link = models.ProjectOutputParticipation.objects.get(project=f.project, person=person)
    assert link.relation_review_state == "HISTORICAL"


def test_output_on_or_after_resignation_is_pending_review_without_membership(sync_fixture):
    f = sync_fixture
    person = Person.objects.create(
        employee_no="OUTPUT-POST-EXIT",
        name="离职后产出待核对人员",
        employment_status=Person.EmploymentStatus.LEFT,
    )
    effective_at = timezone.make_aware(datetime(2026, 10, 14, 0, 0))
    change = PersonnelChange.objects.create(
        person=person,
        change_type="RESIGNATION",
        effective_at=effective_at,
        status="APPLIED",
    )
    Resignation.objects.create(
        person=person,
        change=change,
        status="APPLIED",
        last_working_date=date(2026, 10, 13),
    )

    f.sync([f.row(工号=person.employee_no, 日期="2026-10-14")])

    link = models.ProjectOutputParticipation.objects.get(project=f.project, person=person)
    assert link.relation_review_state == "PENDING_REVIEW"
    assert not models.ProjectMember.objects.filter(project=f.project, person=person).exists()


def test_training_candidates_are_shown_until_their_project_work_ends(output_fixture):
    f = output_fixture
    candidate = Candidate.objects.create(
        source_key="candidate-project-personnel",
        training_project=f.project,
        details={
            "name": "培训候选人",
            "role": "数据标注员",
            "arrival_date": "2026-11-20",
            "local_training": {"day_1": {"outcome": "passed"}},
        },
    )

    row = next(
        item
        for item in services.project_personnel(f.actor, f.project.pk)
        if item["key"] == f"candidate:{candidate.pk}"
    )
    assert row["member_type"] == "INTERNAL"
    assert row["name"] == "培训候选人"
    assert row["position"] == "数据标注员"
    assert row["current_member"] is True
    assert row["sources"] == ["候选人培训"]
    assert row["first_work_date"] == date(2026, 11, 20)

    candidate.details["local_training"]["day_2"] = {"outcome": "eliminated"}
    candidate.save(update_fields=["details", "updated_at"])
    ended = next(
        item
        for item in services.project_personnel(f.actor, f.project.pk)
        if item["key"] == f"candidate:{candidate.pk}"
    )
    assert ended["current_member"] is False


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


def test_summary_does_not_create_external_people(sync_fixture):
    f = sync_fixture
    job = f.sync(
        [
            f.row(人员类型="项目汇总"),
        ]
    )
    assert job.status == "SUCCEEDED"
    assert not models.ProjectOutputParticipation.objects.exists()


def test_external_name_creates_stable_source_identity_without_hr_or_members(sync_fixture):
    f = sync_fixture
    people_before = Person.objects.count()
    row = f.row(工号="", 人员类型="外部", 姓名=" 外部小王 ")
    first = f.sync([row])
    assert first.status == "SUCCEEDED"
    subject = models.ExternalWorkSubject.objects.get()
    assert subject.subject_code == f"EXT{subject.pk:010d}"
    assert subject.display_name == "外部小王"
    assert subject.identity_status == "UNVERIFIED"
    original_code = subject.subject_code
    fact = models.ProjectOutputFact.objects.get()
    original_keys = (fact.person_key, fact.business_key)
    assert fact.external_subject_id == subject.pk
    identity = models.ExternalSourceIdentity.objects.get()
    assert identity.source_name == "外部小王"
    assert fact.external_identity_id == identity.pk
    second = f.sync([row])
    assert second.status == "SUCCEEDED"
    assert models.ExternalWorkSubject.objects.count() == 1
    subject.refresh_from_db()
    fact.refresh_from_db()
    assert subject.subject_code == original_code
    assert (fact.person_key, fact.business_key) == original_keys
    link = models.ProjectOutputParticipation.objects.get()
    assert link.person_id is None
    assert link.external_subject_id == subject.pk
    assert link.first_job_id == first.pk
    assert link.last_job_id == second.pk
    assert Person.objects.count() == people_before
    assert not models.ProjectMember.objects.exists()
    roster = services.project_personnel(f.actor, f.project.pk)
    external = next(row for row in roster if row["external_subject_id"] == subject.pk)
    assert external["employee_no"] == original_code
    assert external["member_type"] == "EXTERNAL"
    assert external["position"] == ""
    assert external["roles"] == []


def test_external_same_name_is_scoped_to_logical_source(sync_fixture):
    f = sync_fixture
    row = f.row(工号="", 人员类型="外部", 姓名="同名")
    f.sync([row])
    f.config.logical_source_id = "other-source"
    f.config.save(update_fields=["logical_source_id"])
    f.sync([row])
    assert models.ExternalWorkSubject.objects.count() == 2
    assert models.ProjectOutputParticipation.objects.count() == 2


def test_external_invalid_rows_and_known_hr_do_not_create_subjects(sync_fixture):
    f = sync_fixture
    external_hr = Person.objects.create(
        employee_no="KNOWN-EXT", name="已知外部", person_type="EXTERNAL"
    )
    f.sync(
        [
            f.row(工号=external_hr.employee_no, 人员类型="外部"),
            f.row(工号="", 人员类型="外部", 姓名="坏数据", 产出量="bad"),
            f.row(工号="", 人员类型="项目汇总", 姓名="汇总"),
            f.row(工号="", 人员类型="外部", 姓名="项目外", 项目名称="other"),
        ]
    )
    assert not models.ExternalWorkSubject.objects.exists()
    assert list(models.ProjectOutputParticipation.objects.values_list("person_id", flat=True)) == [
        external_hr.pk
    ]


def test_external_publication_failure_rolls_back_identity(sync_fixture, monkeypatch):
    from modules.annotation.use_cases import project_output_activity

    def fail(_job):
        raise RuntimeError("publication failure")

    monkeypatch.setattr(project_output_activity, "enqueue_project_output_check", fail)
    f = sync_fixture
    job = f.sync([f.row(工号="", 人员类型="外部", 姓名="回滚")])
    assert job.status == "QUEUED"
    assert not models.ExternalWorkSubject.objects.exists()
    assert not models.ProjectOutputFact.objects.exists()
    assert not models.ProjectOutputParticipation.objects.exists()


def test_shared_classifier_external_categories_are_accepted(sync_fixture, django_user_model):
    from modules.annotation.use_cases.output_person_type_registry import registry_snapshot

    admin = django_user_model.objects.create_superuser(username="supplier-category-admin")
    services.create_output_person_type(
        admin, name="供应商", aliases=[], registry_version=registry_snapshot()["version"]
    )
    f = sync_fixture
    result = f.sync(
        [
            f.row(工号="", 人员类型="兼职", 姓名="分类外部"),
            f.row(工号="", 人员类型="供应商", 姓名="供应商外部", 日期="2026-10-11"),
            f.row(人员类型="供应商", 日期="2026-10-12"),
        ]
    )
    assert result.status == "PARTIAL"
    assert set(models.ExternalWorkSubject.objects.values_list("display_name", flat=True)) == {
        "分类外部",
        "供应商外部",
    }
    assert models.ProjectOutputFact.objects.count() == 2


def test_resync_preserves_selected_fact_split_and_source_name_change_rebinds(sync_fixture):
    from modules.annotation.use_cases.external_output_identity import (
        create_external_subject,
        refresh_external_participation,
    )

    f = sync_fixture
    f.config.locator = {**f.config.locator, "kind": "BASE"}
    f.config.save(update_fields=["locator"])
    row = replace(f.row(工号="", 人员类型="外部", 姓名="原名"), record_key="stable-row")
    assert f.sync([row]).status == "SUCCEEDED"
    fact = models.ProjectOutputFact.objects.get()
    original_identity = fact.external_identity_id
    original_subject = fact.external_subject_id
    selected = create_external_subject("人工拆分")
    fact.external_subject = selected
    fact.save(update_fields=["external_subject"])
    refresh_external_participation(f.project)
    assert f.sync([row]).status == "SUCCEEDED"
    fact.refresh_from_db()
    assert fact.external_subject_id == selected.pk
    assert fact.external_identity_id == original_identity
    renamed = replace(row, values={**row.values, "姓名": "新名"})
    assert f.sync([renamed]).status == "SUCCEEDED"
    fact.refresh_from_db()
    assert fact.external_identity_id != original_identity
    assert fact.external_subject_id not in {selected.pk, original_subject}
    assert fact.external_subject.display_name == "新名"
    assert models.ProjectOutputFact.objects.count() == 1
    # Missing/currently rebound facts do not erase observed participation history.
    assert models.ProjectOutputParticipation.objects.filter(
        external_subject_id=original_subject
    ).exists()
    assert models.ProjectOutputParticipation.objects.filter(external_subject=selected).exists()


def test_external_reconcile_preview_has_no_writes_and_counts_one_source_identity(sync_fixture):
    from modules.annotation.use_cases.external_output_identity import (
        merge_external_output_participation,
    )

    f = sync_fixture
    f.sync(
        [
            f.row(工号="", 人员类型="外部", 姓名="同人"),
            f.row(工号="", 人员类型="外部", 姓名="同人", 日期="2026-10-11"),
        ]
    )
    models.ProjectOutputParticipation.objects.all().delete()
    models.ProjectOutputFact.objects.update(external_subject=None, external_identity=None)
    models.ExternalSourceIdentity.objects.all().delete()
    models.ExternalWorkSubject.objects.all().delete()
    preview = merge_external_output_participation(f.project)
    assert preview["created"] == 1
    assert preview["linked"] == 2
    assert not models.ExternalWorkSubject.objects.exists()
    assert not models.ExternalSourceIdentity.objects.exists()
    assert not models.ProjectOutputParticipation.objects.exists()
    applied = merge_external_output_participation(f.project, apply=True)
    assert applied["created"] == 1
    assert models.ExternalWorkSubject.objects.count() == 1
    assert models.ProjectOutputParticipation.objects.count() == 1


def test_external_source_record_reclassified_to_hr_clears_external_binding(sync_fixture):
    f = sync_fixture
    f.config.locator = {**f.config.locator, "kind": "BASE"}
    f.config.save(update_fields=["locator"])
    row = replace(f.row(工号="", 人员类型="外部", 姓名="旧外部"), record_key="stable-row")
    f.sync([row])
    original_subject = models.ExternalWorkSubject.objects.get()
    internal = replace(f.row(), record_key="stable-row")
    assert f.sync([internal]).status == "SUCCEEDED"
    fact = models.ProjectOutputFact.objects.get()
    assert fact.person_id == f.person.pk
    assert fact.external_subject_id is None
    assert fact.external_identity_id is None
    assert models.ProjectOutputParticipation.objects.filter(
        external_subject=original_subject
    ).exists()


def test_merged_external_subject_is_not_a_duplicate_roster_entry(sync_fixture):
    from modules.annotation.use_cases.external_output_identity import (
        create_external_subject,
        refresh_external_participation,
    )

    f = sync_fixture
    f.sync([f.row(工号="", 人员类型="外部", 姓名="来源档案")])
    original = models.ExternalWorkSubject.objects.get()
    target = create_external_subject("关联目标")
    original.identity_status = "MERGED"
    original.merged_into = target
    original.save(update_fields=["identity_status", "merged_into"])
    models.ProjectOutputFact.objects.update(external_subject=target)
    refresh_external_participation(f.project)
    rows = services.project_personnel(f.actor, f.project.pk)
    assert [row["external_subject_id"] for row in rows if row["external_subject_id"]] == [target.pk]


def test_preexisting_merged_configured_member_keeps_configured_role(sync_fixture):
    f = sync_fixture
    f.sync([f.row(工号="", 人员类型="外部", 姓名="历史配置人员")])
    subject = models.ExternalWorkSubject.objects.get()
    subject.identity_status = "MERGED"
    subject.save(update_fields=["identity_status"])
    models.ProjectMember.objects.create(
        project=f.project,
        member_type="EXTERNAL",
        external_subject=subject,
        project_role="QA",
        work_type="质检",
        joined_at=timezone.now(),
        status="ACTIVE",
        name_snapshot=subject.display_name,
    )
    rows = services.project_personnel(f.actor, f.project.pk)
    configured = next((row for row in rows if row["external_subject_id"] == subject.pk), None)
    assert configured is not None
    assert configured["roles"] == ["QA"]
    assert configured["sources"] == ["项目成员"]
    assert configured["current_member"] is False


@pytest.mark.django_db(transaction=True)
def test_concurrent_external_reconcile_creates_only_one_source_identity(sync_fixture):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    from modules.annotation.use_cases.external_output_identity import (
        merge_external_output_participation,
    )

    f = sync_fixture
    f.sync([f.row(工号="", 人员类型="外部", 姓名="并发来源")])
    models.ProjectOutputParticipation.objects.all().delete()
    models.ProjectOutputFact.objects.update(external_subject=None, external_identity=None)
    models.ExternalSourceIdentity.objects.all().delete()
    models.ExternalWorkSubject.objects.all().delete()
    barrier = Barrier(2)

    def apply():
        try:
            barrier.wait(timeout=10)
            return merge_external_output_participation(f.project, apply=True)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: apply(), range(2)))
    assert sorted(result["created"] for result in results) == [0, 1]
    assert models.ExternalWorkSubject.objects.count() == 1
    assert models.ExternalSourceIdentity.objects.count() == 1
    assert models.ProjectOutputParticipation.objects.count() == 1


@pytest.mark.parametrize("kind", ["QA", "全职", "标注员", ""])
def test_unclassified_no_number_names_are_not_invented_as_external(sync_fixture, kind):
    f = sync_fixture
    result = f.sync([f.row(工号="", 人员类型=kind, 姓名="未分类")])
    assert result.status == "FAILED"
    assert not models.ExternalWorkSubject.objects.exists()
    assert not models.ProjectOutputFact.objects.exists()


def test_multiline_value_edit_preserves_split_override_by_rejecting_ambiguous_replacement(
    sync_fixture,
):
    from modules.annotation.use_cases.external_output_identity import create_external_subject

    f = sync_fixture
    rows = [
        f.row(工号="", 人员类型="外部", 姓名="同名外部", 产出量="10"),
        f.row(工号="", 人员类型="外部", 姓名="同名外部", 产出量="20"),
    ]
    assert f.sync(rows).status == "SUCCEEDED"
    selected = models.ProjectOutputFact.objects.get(output_quantity=10)
    manual = create_external_subject("已拆分人员")
    selected.external_subject = manual
    selected.save(update_fields=["external_subject"])
    before = list(models.ProjectOutputFact.objects.order_by("pk").values())
    old_revisions = models.ProjectOutputRevision.objects.count()
    edited = [f.row(工号="", 人员类型="外部", 姓名="同名外部", 产出量="11"), rows[1]]
    job = f.sync(edited)
    assert job.status == "FAILED"
    assert job.error_code == "external_identity_reconciliation_required"
    assert list(models.ProjectOutputFact.objects.order_by("pk").values()) == before
    assert models.ProjectOutputRevision.objects.count() == old_revisions
    assert not models.ProjectOutputDeletionLog.objects.exists()
    assert models.ExternalWorkSubject.objects.count() == 2


def test_allowed_external_multiline_retirement_archives_identity_association(sync_fixture):
    f = sync_fixture
    rows = [
        f.row(工号="", 人员类型="外部", 姓名="外部人员", 产出量="10"),
        f.row(工号="", 人员类型="外部", 姓名="外部人员", 产出量="20"),
    ]
    f.sync(rows)
    old = models.ProjectOutputFact.objects.get(output_quantity=10)
    edited = f.row(工号="", 人员类型="外部", 姓名="外部人员", 产出量="11")
    job = f.sync([edited, rows[1]])
    assert job.status == "SUCCEEDED"
    evidence = job.deletion_evidence["replaced_records"][0]
    assert evidence["id"] == old.pk
    assert evidence["external_identity_id"] == old.external_identity_id
    assert evidence["external_subject_id"] == old.external_subject_id
    assert (
        models.ProjectOutputFact.objects.get(output_quantity=11).external_subject_id
        == old.external_subject_id
    )


def test_unchanged_split_fingerprint_survives_other_multiline_row_edit(sync_fixture):
    from modules.annotation.use_cases.external_output_identity import create_external_subject

    f = sync_fixture
    rows = [
        f.row(工号="", 人员类型="外部", 姓名="同名外部", 产出量="10"),
        f.row(工号="", 人员类型="外部", 姓名="同名外部", 产出量="20"),
    ]
    f.sync(rows)
    selected = models.ProjectOutputFact.objects.get(output_quantity=10)
    manual = create_external_subject("已拆分人员")
    selected.external_subject = manual
    selected.save(update_fields=["external_subject"])
    edited = f.row(工号="", 人员类型="外部", 姓名="同名外部", 产出量="21")
    job = f.sync([rows[0], edited])
    assert job.status == "SUCCEEDED"
    selected.refresh_from_db()
    assert selected.external_subject_id == manual.pk
    assert models.ProjectOutputFact.objects.count() == 2


def test_external_same_source_same_name_categories_keep_distinct_subjects(sync_fixture):
    f = sync_fixture
    job = f.sync(
        [
            f.row(工号="", 人员类型="兼职", 姓名="同名"),
            f.row(工号="", 人员类型="学校", 姓名="同名"),
        ]
    )
    assert job.status == "SUCCEEDED"
    assert models.ExternalWorkSubject.objects.count() == 2
    assert models.ExternalSourceIdentity.objects.count() == 2


def test_external_id_with_name_creates_profile_using_actual_identifier(sync_fixture):
    f = sync_fixture
    job = f.sync([f.row(工号="VENDOR-123", 人员类型="兼职", 姓名="外部供应商")])
    assert job.status == "SUCCEEDED"
    subject = models.ExternalWorkSubject.objects.get()
    assert subject.display_name == "外部供应商"
    assert models.ExternalSourceIdentity.objects.get().source_name == "外部供应商"


def test_external_explicit_id_rename_keeps_split_profile_and_source_provenance(sync_fixture):
    from modules.annotation.use_cases.external_output_identity import create_external_subject

    f = sync_fixture
    row = f.row(工号="VENDOR-123", 人员类型="兼职", 姓名="原始姓名")
    f.sync([row])
    fact = models.ProjectOutputFact.objects.get()
    identity_id = fact.external_identity_id
    manual = create_external_subject("人工拆分")
    fact.external_subject = manual
    fact.save(update_fields=["external_subject"])
    changed = f.row(工号="VENDOR-123", 人员类型="兼职", 姓名="更正姓名")
    assert f.sync([changed]).status == "SUCCEEDED"
    fact.refresh_from_db()
    assert fact.external_subject_id == manual.pk
    assert fact.external_identity_id == identity_id
    assert fact.external_identity.source_name == "原始姓名"


def test_unambiguous_legacy_source_map_is_claimed_without_changing_split(sync_fixture):
    from modules.annotation.use_cases.external_output_identity import (
        create_external_subject,
        merge_external_output_participation,
    )

    f = sync_fixture
    f.sync([f.row(工号="VENDOR-123", 人员类型="兼职", 姓名="来源姓名")])
    identity = models.ExternalSourceIdentity.objects.get()
    models.ExternalSourceIdentity.objects.filter(pk=identity.pk).update(source_identity_key=None)
    manual = create_external_subject("人工拆分")
    fact = models.ProjectOutputFact.objects.get()
    fact.external_subject = manual
    fact.save(update_fields=["external_subject"])
    preview = merge_external_output_participation(f.project)
    identity.refresh_from_db()
    assert preview["created"] == 0
    assert identity.source_identity_key is None
    assert identity.version == 1
    result = merge_external_output_participation(f.project, apply=True)
    identity.refresh_from_db()
    fact.refresh_from_db()
    assert result["created"] == 0
    assert identity.source_identity_key is not None
    assert identity.version == 2
    assert fact.external_subject_id == manual.pk
    assert fact.external_identity_id == identity.pk


def test_ambiguous_legacy_source_map_rejects_preview_and_application(sync_fixture):
    from modules.annotation.use_cases.external_output_identity import (
        merge_external_output_participation,
    )
    from modules.integration.services import ProjectTableSourceError

    f = sync_fixture
    f.sync(
        [
            f.row(工号="VENDOR-A", 人员类型="外部", 姓名="同名"),
            f.row(工号="VENDOR-B", 人员类型="外部", 姓名="同名"),
        ]
    )
    identity = models.ExternalSourceIdentity.objects.order_by("pk").first()
    models.ProjectOutputFact.objects.update(
        external_identity=identity,
        external_subject=identity.external_subject,
        person_key="shared-legacy-key",
    )
    models.ExternalSourceIdentity.objects.exclude(pk=identity.pk).delete()
    models.ExternalSourceIdentity.objects.update(source_identity_key=None)
    before = list(models.ProjectOutputFact.objects.order_by("pk").values())
    for apply in (False, True):
        with pytest.raises(
            ProjectTableSourceError, match="^external_identity_reconciliation_required$"
        ):
            merge_external_output_participation(f.project, apply=apply)
    assert list(models.ProjectOutputFact.objects.order_by("pk").values()) == before
    identity.refresh_from_db()
    assert identity.source_identity_key is None


def test_orphan_legacy_source_map_is_not_claimed_from_name_alone(sync_fixture):
    from modules.annotation.use_cases.external_output_identity import (
        merge_external_output_participation,
    )

    f = sync_fixture
    f.sync([f.row(工号="", 人员类型="兼职", 姓名="来源姓名")])
    legacy = models.ExternalSourceIdentity.objects.get()
    models.ExternalSourceIdentity.objects.update(source_identity_key=None)
    models.ProjectOutputFact.objects.update(external_identity=None, external_subject=None)
    result = merge_external_output_participation(f.project, apply=True)
    assert result["created"] == 1
    assert models.ExternalSourceIdentity.objects.count() == 2
    assert models.ProjectOutputFact.objects.get().external_identity_id != legacy.pk
    legacy.refresh_from_db()
    assert legacy.source_identity_key is None


def test_reconcile_preview_expires_when_source_identity_key_changes(sync_fixture):
    from ninja.errors import HttpError

    f = sync_fixture
    f.sync([f.row(工号="VENDOR-123", 人员类型="兼职", 姓名="来源姓名")])
    preview = services.reconcile_external_people(f.actor, f.project.pk, {"apply": False})
    models.ExternalSourceIdentity.objects.update(source_identity_key="0" * 64)
    with pytest.raises(HttpError) as stale:
        services.reconcile_external_people(
            f.actor, f.project.pk, {"apply": True, "preview_token": preview["preview_token"]}
        )
    assert stale.value.status_code == 409


@pytest.mark.parametrize("change", ["identifier", "category", "name"])
@pytest.mark.parametrize("split", [False, True], ids=["source-default", "manual-split"])
def test_first_upgrade_base_identity_change_does_not_claim_old_null_map(
    sync_fixture, change, split
):
    from modules.annotation.use_cases.external_output_identity import create_external_subject

    f = sync_fixture
    f.config.locator = {**f.config.locator, "kind": "BASE"}
    f.config.save(update_fields=["locator"])
    values = {"工号": "VENDOR-A", "人员类型": "兼职", "姓名": "原始姓名"}
    if change == "name":
        values["工号"] = ""
    row = replace(f.row(**values), record_key="stable-row")
    assert f.sync([row]).status == "SUCCEEDED"
    old = models.ExternalSourceIdentity.objects.get()
    old_token = old.source_identity_key
    old_subject_id = old.external_subject_id
    models.ExternalSourceIdentity.objects.filter(pk=old.pk).update(source_identity_key=None)
    fact = models.ProjectOutputFact.objects.get()
    if split:
        manual = create_external_subject("人工拆分")
        fact.external_subject = manual
        fact.save(update_fields=["external_subject"])
    update = {
        "identifier": {"工号": "VENDOR-B"},
        "category": {"人员类型": "学校"},
        "name": {"姓名": "新姓名"},
    }[change]
    changed = replace(f.row(**(values | update)), record_key="stable-row")
    job = f.sync([changed])
    assert job.status == "SUCCEEDED"
    old.refresh_from_db()
    fact.refresh_from_db()
    assert old.source_identity_key == old_token
    assert old.external_subject_id == old_subject_id
    assert fact.external_identity_id != old.pk
    assert fact.external_subject_id != old_subject_id
    if split:
        assert fact.external_subject_id != manual.pk
    assert fact.external_identity.source_identity_key != old_token
    assert models.ProjectOutputFact.objects.count() == 1


def test_first_upgrade_rejects_ambiguous_base_preimage_before_ids_converge(sync_fixture):
    f = sync_fixture
    f.config.locator = {**f.config.locator, "kind": "BASE"}
    f.config.save(update_fields=["locator"])
    rows = [
        replace(f.row(工号="VENDOR-A", 人员类型="兼职", 姓名="同名"), record_key="r1"),
        replace(
            f.row(工号="VENDOR-B", 人员类型="兼职", 姓名="同名", 日期="2026-10-11"), record_key="r2"
        ),
    ]
    assert f.sync(rows).status == "SUCCEEDED"
    identity = models.ExternalSourceIdentity.objects.order_by("pk").first()
    models.ProjectOutputFact.objects.update(
        external_identity=identity, external_subject=identity.external_subject
    )
    models.ExternalSourceIdentity.objects.exclude(pk=identity.pk).delete()
    models.ExternalSourceIdentity.objects.update(source_identity_key=None)
    before = list(models.ProjectOutputFact.objects.order_by("pk").values())
    changed = replace(rows[0], values=rows[0].values | {"工号": "VENDOR-B"})
    job = f.sync([changed, rows[1]])
    assert job.status == "FAILED"
    assert job.error_code == "external_identity_reconciliation_required"
    assert list(models.ProjectOutputFact.objects.order_by("pk").values()) == before
    identity.refresh_from_db()
    assert identity.source_identity_key is None
    assert identity.version == 1


def test_prepublication_claim_changes_only_existing_source_map_metadata(sync_fixture):
    from modules.annotation.use_cases.external_output_identity import (
        claim_legacy_source_identity_keys,
    )

    f = sync_fixture
    f.sync([f.row(工号="VENDOR-A", 人员类型="兼职", 姓名="来源姓名")])
    models.ExternalSourceIdentity.objects.update(source_identity_key=None)
    observed = [
        models.ExternalWorkSubject,
        models.ProjectOutputFact,
        models.ProjectOutputParticipation,
    ]
    snapshots = [list(model.objects.order_by("pk").values()) for model in observed]
    claim_legacy_source_identity_keys(f.project, logical_source_id=f.config.logical_source_id)
    assert [list(model.objects.order_by("pk").values()) for model in observed] == snapshots
    identity = models.ExternalSourceIdentity.objects.get()
    assert identity.source_identity_key is not None
    assert identity.version == 2


def test_first_upgrade_same_id_rename_keeps_manual_split_from_preimage(sync_fixture):
    from modules.annotation.use_cases.external_output_identity import create_external_subject

    f = sync_fixture
    f.config.locator = {**f.config.locator, "kind": "BASE"}
    f.config.save(update_fields=["locator"])
    row = replace(f.row(工号="VENDOR-A", 人员类型="兼职", 姓名="原始姓名"), record_key="r1")
    f.sync([row])
    identity = models.ExternalSourceIdentity.objects.get()
    token = identity.source_identity_key
    models.ExternalSourceIdentity.objects.update(source_identity_key=None)
    manual = create_external_subject("人工拆分")
    models.ProjectOutputFact.objects.update(external_subject=manual)
    changed = replace(row, values=row.values | {"姓名": "更正姓名"})
    assert f.sync([changed]).status == "SUCCEEDED"
    identity.refresh_from_db()
    fact = models.ProjectOutputFact.objects.get()
    assert identity.source_identity_key == token
    assert identity.source_name == "原始姓名"
    assert fact.external_identity_id == identity.pk
    assert fact.external_subject_id == manual.pk


def test_prepublication_claim_rolls_back_with_later_fact_publication_failure(
    sync_fixture, monkeypatch
):
    from modules.annotation.use_cases import project_output_activity

    f = sync_fixture
    f.config.locator = {**f.config.locator, "kind": "BASE"}
    f.config.save(update_fields=["locator"])
    row = replace(f.row(工号="VENDOR-A", 人员类型="兼职", 姓名="来源姓名"), record_key="r1")
    f.sync([row])
    models.ExternalSourceIdentity.objects.update(source_identity_key=None)
    before = list(models.ProjectOutputFact.objects.values())

    def fail(_job):
        raise RuntimeError("publication failure")

    monkeypatch.setattr(project_output_activity, "enqueue_project_output_check", fail)
    changed = replace(row, values=row.values | {"工号": "VENDOR-B"})
    job = f.sync([changed])
    assert job.status == "QUEUED"
    assert job.error_code == "sync_failed"
    assert list(models.ProjectOutputFact.objects.values()) == before
    identity = models.ExternalSourceIdentity.objects.get()
    assert identity.source_identity_key is None
    assert identity.version == 1
    assert models.ExternalWorkSubject.objects.count() == 1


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


def test_ended_project_member_remains_available_as_output_history(sync_fixture):
    f = sync_fixture
    person = Person.objects.create(employee_no="ROSTER-ENDED", name="退项员工")
    f.sync([f.row(工号=person.employee_no, 姓名=person.name)])
    member = models.ProjectMember.objects.get(project=f.project, person=person)

    def roster_entry():
        return next(
            row
            for row in services.project_personnel(f.actor, f.project.pk)
            if row["employee_no"] == person.employee_no
        )

    assert roster_entry()["current_member"] is True
    member.status, member.exited_at = "INACTIVE", timezone.now()
    member.save(update_fields=["status", "exited_at"])
    assert roster_entry()["current_member"] is False
    assert roster_entry()["sources"] == ["项目成员", "产出同步"]
