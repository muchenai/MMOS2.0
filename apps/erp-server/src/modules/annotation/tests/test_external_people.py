"""Registry commands must not broaden project visibility or change output values."""

from datetime import date, timedelta

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import Client
from django.utils import timezone
from ninja.errors import HttpError
from ninja.testing import TestClient
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation import models, services
from modules.annotation.external_people_api import router
from modules.annotation.use_cases.output_deletion import verify_output_source_deletions
from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.iam.models import FeishuIdentity


@pytest.fixture
def registry(sync_fixture):
    f = sync_fixture
    f.project.is_legacy = False
    f.project.project_origin = "HISTORICAL_IMPORT"
    f.project.save(update_fields=["is_legacy", "project_origin"])
    f.actor.user_permissions.add(
        Permission.objects.get(codename="view_project", content_type__app_label="annotation")
    )
    f.sync([f.row(工号="", 姓名="同名外包", 人员类型="外部")])
    return f


def manager(f):
    f.actor.user_permissions.add(
        Permission.objects.get(
            codename="manage_external_people", content_type__app_label="annotation"
        )
    )


def new_project(f, code="OTHER", *, pm=None):
    if pm is None:
        pm = Person.objects.create(employee_no=code, name=code)
    return models.Project.objects.create(
        project_code=code,
        project_name=code,
        customer=f.project.customer,
        pm=pm,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )


def test_registry_rejects_missing_actor(db):
    with pytest.raises(PermissionDenied):
        services.external_people(None)


def test_conflicting_current_projects_remain_visible_and_require_versioned_review(registry):
    f = registry
    manager(f)
    subject = models.ExternalWorkSubject.objects.get()
    subject.identity_status, subject.subject_type = "VERIFIED", "PART_TIME_PERSON"
    subject.save()
    other = new_project(f, code="CONFLICT", pm=f.project.pm)
    for project in (f.project, other):
        project.status = "OPERATING"
        project.save(update_fields=["status"])
        models.ProjectMember.objects.create(
            project=project,
            external_subject=subject,
            member_type="EXTERNAL",
            joined_at=timezone.now(),
            status="ACTIVE",
            project_role="MEMBER",
            work_type="标注",
            name_snapshot=subject.display_name,
        )
    page = services.external_people(f.actor, current_only=True)
    assert page["count"] == 1
    assert page["items"][0]["relation_review_state"] == "PENDING_REVIEW"
    assert page["items"][0]["can_resolve_project_conflict"]
    before = models.ProjectOutputFact.objects.count()
    result = services.resolve_external_project_conflict(
        f.actor,
        subject.pk,
        {
            "version": subject.version,
            "project_id": f.project.pk,
            "reason": "已核对原始产出，保留原项目",
        },
    )
    assert result["relation_review_state"] == "NORMAL"
    assert (
        models.ProjectMember.objects.filter(external_subject=subject, status="ACTIVE").count() == 1
    )
    assert (
        models.ProjectMember.objects.filter(external_subject=subject, status="EXITED").count() == 1
    )
    assert models.ProjectOutputFact.objects.count() == before
    with pytest.raises(HttpError) as stale:
        services.resolve_external_project_conflict(
            f.actor,
            subject.pk,
            {"version": subject.version, "project_id": other.pk, "reason": "旧页面提交"},
        )
    assert stale.value.status_code == 409


def test_project_summary_counts_people_and_associations_separately(registry):
    f = registry
    first = f.project
    second = new_project(f, code="SUMMARY", pm=first.pm)
    person = first.pm
    person.special_plans = ["晨星计划"]
    person.save(update_fields=["special_plans"])
    for project in (first, second):
        project.status = "OPERATING"
        project.save(update_fields=["status"])
        models.ProjectMember.objects.create(
            project=project,
            person=person,
            member_type="INTERNAL",
            status="ACTIVE",
            joined_at=timezone.now(),
            project_role="MEMBER",
            work_type="标注",
            name_snapshot=person.name,
        )
    result = services.project_personnel_summary(
        f.actor, search=person.name, special_plan="晨星计划"
    )
    assert result["count"] == 2 and result["people_count"] == 1
    assert {row["project_id"] for row in result["items"]} == {first.pk, second.pk}
    assert services.project_personnel_summary(f.actor, special_plan="无此计划")["count"] == 0


def test_roster_reads_output_work_types_and_dates_from_the_same_revision(registry):
    from django.db import connection

    f = registry
    link = models.ProjectOutputParticipation.objects.get(project=f.project)
    update_after_read = False
    updated = False

    def update_between_selects(execute, sql, params, many, context):
        nonlocal update_after_read, updated
        if sql.lstrip().startswith("SELECT"):
            if update_after_read:
                update_after_read = False
                updated = True
                models.ProjectOutputParticipation.objects.filter(pk=link.pk).update(
                    work_types=[*link.work_types, "new work"],
                    last_work_date=link.last_work_date + timedelta(days=1),
                    relation_review_state="PENDING_REVIEW",
                )
            elif not updated and '"project_output_participation"."work_types"' in sql:
                update_after_read = True
        return execute(sql, params, many, context)

    with connection.execute_wrapper(update_between_selects):
        rows = services.project_personnel(f.actor, f.project.pk)
    assert updated
    row = next(row for row in rows if row["external_subject_id"] == link.external_subject_id)
    assert row["work_types"] == sorted(link.work_types)
    assert row["last_work_date"] == link.last_work_date
    assert row["relation_review_state"] == link.relation_review_state


@pytest.mark.parametrize("days_old", [0, 16])
def test_conflict_resolution_needs_recent_accepted_output_to_activate_other_project(
    registry, days_old
):
    f = registry
    manager(f)
    subject = models.ExternalWorkSubject.objects.get()
    subject.identity_status, subject.subject_type = "VERIFIED", "PART_TIME_PERSON"
    subject.save()
    other = new_project(f, code="RECENT-BASIS", pm=f.project.pm)
    models.Project.objects.filter(pk__in=[f.project.pk, other.pk]).update(status="OPERATING")
    models.ProjectMember.objects.create(
        project=other,
        external_subject=subject,
        member_type="EXTERNAL",
        status="ACTIVE",
        joined_at=timezone.now(),
        project_role="MEMBER",
        work_type="标注",
        name_snapshot=subject.display_name,
    )
    models.ProjectOutputFact.objects.filter(project=f.project).update(
        work_date=timezone.localdate() - timedelta(days=days_old)
    )
    from modules.annotation.use_cases.external_output_identity import refresh_external_participation

    refresh_external_participation(f.project)
    assert models.ProjectOutputParticipation.objects.filter(
        project=f.project, external_subject=subject, relation_review_state="PENDING_REVIEW"
    ).exists()
    payload = {"version": subject.version, "project_id": f.project.pk, "reason": "核对实际产出项目"}
    if days_old > 15:
        with pytest.raises(HttpError, match="近期有效产出"):
            services.resolve_external_project_conflict(f.actor, subject.pk, payload)
        assert (
            models.ProjectMember.objects.get(external_subject=subject, status="ACTIVE").project_id
            == other.pk
        )
    else:
        services.resolve_external_project_conflict(f.actor, subject.pk, payload)
        assert (
            models.ProjectMember.objects.get(external_subject=subject, status="ACTIVE").project_id
            == f.project.pk
        )


def test_project_personnel_merges_string_candidate_link_and_marks_ambiguous_links(registry):
    from modules.hr.models import Candidate, PendingOnboarding

    f = registry
    person = f.project.pm
    candidate = Candidate.objects.create(
        training_project=f.project,
        details={"name": person.name, "local_training": {"day_2": {"outcome": "passed"}}},
    )
    PendingOnboarding.objects.create(
        person=person, details={"local_training_candidate_id": str(candidate.pk)}
    )
    rows = services.project_personnel(f.actor, f.project.pk)
    assert not any(row["key"] == f"candidate:{candidate.pk}" for row in rows)
    merged = next(row for row in rows if row["key"] == f"person:{person.pk}")
    assert merged["training_stage"] == "passed" and merged["candidate_id"] == candidate.pk
    candidate.details["local_training"]["day_2"]["outcome"] = "reserve"
    candidate.save(update_fields=["details"])
    updated = services.project_personnel(f.actor, f.project.pk)
    assert (
        next(row for row in updated if row["key"] == f"person:{person.pk}")["training_stage"]
        == "reserve"
    )
    PendingOnboarding.objects.create(details={"local_training_candidate_id": candidate.pk})
    rows = services.project_personnel(f.actor, f.project.pk)
    pending = next(row for row in rows if row["key"] == f"candidate:{candidate.pk}")
    assert pending["relation_review_state"] == "PENDING_REVIEW"
    assert not pending["can_assess_training"]


def test_protected_finance_identity_blocks_project_split(registry, settings):
    from cryptography.fernet import Fernet

    from modules.annotation.use_cases.part_time_settlement_identity import resolve_identity

    settings.PART_TIME_IDENTITY_ENCRYPTION_KEYS = {"test": Fernet.generate_key().decode()}
    settings.PART_TIME_IDENTITY_ACTIVE_KEY = "test"
    settings.PART_TIME_IDENTITY_LOOKUP_KEY = "synthetic-test-lookup-key-0000000000"
    f = registry
    manager(f)
    subject = models.ExternalWorkSubject.objects.get()
    resolve_identity(subject.display_name, "000000000000000000", complete=True, ambiguous=False)
    with pytest.raises(HttpError, match="人员已关联付款证件"):
        services.split_external_person(
            f.actor, subject.pk, {"version": subject.version, "reason": "确认拆分"}
        )


def test_list_filters_before_count_and_detail_excludes_secrets(registry):
    f = registry
    subject = models.ExternalWorkSubject.objects.get()
    subject.contact_info = "secret-contact"
    subject.save(update_fields=["contact_info"])
    before = (models.ExternalWorkSubject.objects.count(), BusinessOperation.objects.count())
    page = services.external_people(f.actor, search="同名", offset=0, limit=1)
    assert page["count"] == 1
    assert page["items"][0]["subject_code"].startswith("EXT")
    assert page["items"][0]["can_manage"] is False
    detail = services.external_person_detail(f.actor, subject.pk)
    assert set(detail) == {
        "id",
        "subject_code",
        "display_name",
        "identity_status",
        "version",
        "projects",
        "first_work_date",
        "last_work_date",
        "can_manage",
        "can_verify",
        "can_merge",
        "can_split",
        "relation_review_state",
        "can_resolve_project_conflict",
        "sources",
        "facts",
        "fact_count",
    }
    assert detail["fact_count"] == 1
    assert set(detail["facts"][0]) == {
        "id",
        "project_id",
        "project_code",
        "project_name",
        "work_date",
        "work_type",
        "source_record_key",
    }
    assert before == (models.ExternalWorkSubject.objects.count(), BusinessOperation.objects.count())
    assert services.external_people(f.actor, search="absent")["count"] == 0


def test_current_list_uses_membership_and_preserves_history(registry):
    f = registry
    subject = models.ExternalWorkSubject.objects.get()
    assert services.external_people(f.actor, current_only=True)["count"] == 0
    f.project.status = "OPERATING"
    f.project.save(update_fields=["status"])
    subject.subject_type = "PART_TIME_PERSON"
    subject.save(update_fields=["subject_type"])
    member = models.ProjectMember.objects.create(
        project=f.project,
        external_subject=subject,
        member_type="EXTERNAL",
        status="ACTIVE",
        joined_at=timezone.now(),
        name_snapshot=subject.display_name,
        work_type="ANNOTATION",
        project_role="MEMBER",
    )
    page = services.external_people(f.actor, current_only=True, project_id=f.project.pk)
    assert page["count"] == 1
    assert [row["project_id"] for row in page["items"][0]["projects"]] == [f.project.pk]
    for field, value in (("subject_type", "SUPPLIER_PERSON"), ("is_active", False)):
        previous = getattr(subject, field)
        setattr(subject, field, value)
        subject.save(update_fields=[field])
        assert services.external_people(f.actor, current_only=True)["count"] == 0
        assert services.external_person_detail(f.actor, subject.pk)["fact_count"] == 1
        setattr(subject, field, previous)
        subject.save(update_fields=[field])
    member.exited_at = timezone.now()
    member.save(update_fields=["exited_at"])
    assert services.external_people(f.actor, current_only=True)["count"] == 0
    assert services.external_people(f.actor)["items"][0]["subject_code"] == subject.subject_code
    assert services.external_person_detail(f.actor, subject.pk)["fact_count"] == 1


@pytest.mark.parametrize(
    "days,complete,coverage,ended",
    [(15, True, 15, False), (16, True, 15, True), (16, False, 15, False), (16, True, 14, False)],
)
def test_verified_sync_only_ends_external_members_after_15_days(
    registry, days, complete, coverage, ended
):
    f = registry
    now = timezone.now()
    today = timezone.localdate(now)
    f.project.status = "OPERATING"
    f.project.save(update_fields=["status"])
    subject = models.ExternalWorkSubject.objects.get()
    subject.identity_status = models.ExternalWorkSubject.IdentityStatus.VERIFIED
    subject.subject_type = models.ExternalWorkSubject.SubjectType.PART_TIME_PERSON
    subject.save(update_fields=["identity_status", "subject_type"])
    fact = models.ProjectOutputFact.objects.get(external_subject=subject)
    fact.work_date = today - timedelta(days=days)
    fact.save(update_fields=["work_date"])
    member = models.ProjectMember.objects.create(
        project=f.project,
        external_subject=subject,
        member_type="EXTERNAL",
        status="ACTIVE",
        joined_at=now - timedelta(days=30),
        name_snapshot=subject.display_name,
        work_type="ANNOTATION",
        project_role="MEMBER",
    )
    job = f.job()
    job.date_from = today - timedelta(days=coverage)
    job.date_to = today
    job.status = "SUCCEEDED"
    job.deletion_evidence = {
        "kind": "BASE",
        "scope": "SOURCE",
        "valid": True,
        "complete": complete,
        "absent_keys": [],
        "trial_only": False,
    }
    job.save(update_fields=["date_from", "date_to", "status", "deletion_evidence"])
    verify_output_source_deletions(job.pk)
    verify_output_source_deletions(job.pk)

    member.refresh_from_db()
    assert (member.exited_at is not None) is ended
    assert services.external_people(f.actor, current_only=True)["count"] == int(not ended)
    assert services.external_person_detail(f.actor, subject.pk)["fact_count"] == 1
    assert BusinessOperation.objects.filter(
        action="project.external_member_inactivity_ended", object_id=member.pk
    ).count() == int(ended)


@pytest.mark.parametrize("granular", [False, True])
def test_registry_page_queries_do_not_grow_with_people(registry, granular):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    f = registry
    manager(f)
    if granular:
        activate_granular_permissions()
        grant_operation(f.person, "annotation.view_project", "self")
        grant_operation(f.person, "annotation.view_external_people", "self")
        grant_operation(f.person, "annotation.verify_external_person", "all")
    with CaptureQueriesContext(connection) as first_queries:
        first = services.external_people(f.actor, limit=20)
    assert first["count"] == 1
    assert first["items"][0]["can_manage"] is True
    for index in range(19):
        subject = models.ExternalWorkSubject.objects.create(
            subject_code=f"PERF-{index:02}", display_name=f"External {index}"
        )
        models.ExternalSourceIdentity.objects.create(
            project=f.project,
            logical_source_id="page-test",
            source_name=subject.display_name,
            source_identity_key=f"person-{index}",
            external_subject=subject,
        )
    with CaptureQueriesContext(connection) as page_queries:
        page = services.external_people(f.actor, limit=20)
    assert page["count"] == len(page["items"]) == 20
    assert all(row["can_manage"] for row in page["items"])
    assert all(row["can_verify"] for row in page["items"])
    assert all(row["can_merge"] is (not granular) for row in page["items"])
    assert all(row["can_split"] is (not granular) for row in page["items"])
    assert len(page_queries) <= len(first_queries) + 1, (len(first_queries), len(page_queries))


def test_verify_requires_independent_permission_reason_and_version(registry):
    f = registry
    subject = models.ExternalWorkSubject.objects.get()
    with pytest.raises(PermissionDenied):
        services.verify_external_person(f.actor, subject.pk, dict(version=1, reason="确认"))
    manager(f)
    with pytest.raises(HttpError) as invalid:
        services.verify_external_person(f.actor, subject.pk, dict(version=1, reason="  "))
    assert invalid.value.status_code == 422
    verified = services.verify_external_person(f.actor, subject.pk, dict(version=1, reason="确认"))
    assert (verified["identity_status"], verified["version"]) == ("VERIFIED", 2)
    subject.refresh_from_db()
    assert subject.subject_type == models.ExternalWorkSubject.SubjectType.PART_TIME_PERSON
    assert services.external_people(f.actor, current_only=True)["count"] == 1
    with pytest.raises(HttpError) as stale:
        services.verify_external_person(f.actor, subject.pk, dict(version=1, reason="确认"))
    assert stale.value.status_code == 409
    audit = BusinessOperation.objects.get(action="external_people.verified")
    assert audit.reason == "确认"
    assert audit.before == {
        "version": 1,
        "identity_status": "UNVERIFIED",
        "subject_type": "UNKNOWN_EXTERNAL_PERSON",
    }
    assert audit.after == {
        "version": 2,
        "identity_status": "VERIFIED",
        "subject_type": "PART_TIME_PERSON",
    }


def test_split_changes_only_selected_facts_and_sync_retains_override(registry):
    f = registry
    manager(f)
    f.sync(
        [
            f.row(工号="", 姓名="同名外包", 人员类型="外部", 日期="2026-10-10"),
            f.row(工号="", 姓名="同名外包", 人员类型="外部", 日期="2026-10-11"),
        ]
    )
    subject = models.ExternalWorkSubject.objects.get()
    facts = list(models.ProjectOutputFact.objects.order_by("work_date"))
    old_key, old_amount = facts[0].person_key, facts[0].output_quantity
    created = services.split_external_person(
        f.actor,
        subject.pk,
        dict(
            version=subject.version,
            fact_ids=[facts[0].pk],
            reason="已核对不同人员",
            display_name="同名乙",
        ),
    )
    assert created["identity_status"] == "UNVERIFIED"
    assert created["id"] != subject.pk
    facts[0].refresh_from_db()
    facts[1].refresh_from_db()
    assert facts[0].external_subject_id == created["id"]
    assert facts[1].external_subject_id == subject.pk
    assert (facts[0].person_key, facts[0].output_quantity) == (old_key, old_amount)
    f.sync(
        [
            f.row(工号="", 姓名="同名外包", 人员类型="外部", 日期="2026-10-10"),
            f.row(工号="", 姓名="同名外包", 人员类型="外部", 日期="2026-10-12"),
        ]
    )
    facts[0].refresh_from_db()
    assert facts[0].external_subject_id == created["id"]
    assert (
        models.ProjectOutputFact.objects.get(work_date=date(2026, 10, 12)).external_subject_id
        == subject.pk
    )


def test_link_preserves_history_and_rejects_invisible_target(registry):
    f = registry
    manager(f)
    source = models.ExternalWorkSubject.objects.get()
    f.config.logical_source_id = "second"
    f.config.save(update_fields=["logical_source_id"])
    f.sync([f.row(工号="", 姓名="另一名称", 人员类型="外部", 日期="2026-10-11")])
    target = models.ExternalWorkSubject.objects.exclude(pk=source.pk).get()
    result = services.link_external_person(
        f.actor,
        source.pk,
        dict(
            version=source.version,
            target_subject_id=target.pk,
            target_version=target.version,
            reason="同人确认",
        ),
    )
    assert result["id"] == target.pk
    source.refresh_from_db()
    assert source.identity_status == "MERGED" and source.merged_into_id == target.pk
    assert not models.ProjectOutputFact.objects.filter(external_subject=source).exists()
    assert models.ProjectOutputParticipation.objects.filter(external_subject=source).exists()
    assert models.ProjectOutputParticipation.objects.filter(external_subject=target).count() == 2


def test_partial_visibility_never_exposes_or_manages_hidden_projects(registry):
    f = registry
    manager(f)
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "self")
    grant_operation(f.person, "annotation.view_external_people", "self")
    grant_operation(f.person, "annotation.verify_external_person", "all")
    subject = models.ExternalWorkSubject.objects.get()
    hidden = new_project(f)
    models.ExternalSourceIdentity.objects.create(
        project=hidden,
        logical_source_id="hidden",
        source_name="秘密姓名",
        external_subject=subject,
    )
    page = services.external_people(f.actor)
    assert page["count"] == 1
    assert page["items"][0]["can_manage"] is False
    assert [p["project_id"] for p in page["items"][0]["projects"]] == [f.project.pk]
    detail = services.external_person_detail(f.actor, subject.pk)
    assert [s["project_id"] for s in detail["sources"]] == [f.project.pk]
    with pytest.raises(PermissionDenied):
        services.verify_external_person(f.actor, subject.pk, dict(version=1, reason="确认"))
    with pytest.raises(Http404):
        services.external_people(f.actor, project_id=hidden.pk)


def test_reconcile_preview_is_bound_to_actor_project_and_fact_digest(registry):
    f = registry
    models.ProjectOutputFact.objects.update(external_subject=None, external_identity=None)
    models.ProjectOutputParticipation.objects.all().delete()
    models.ExternalSourceIdentity.objects.all().delete()
    models.ExternalWorkSubject.objects.all().delete()
    preview = services.reconcile_external_people(f.actor, f.project.pk, dict(apply=False))
    assert (preview["created"], preview["linked"], preview["applied"]) == (1, 1, False)
    assert not models.ExternalWorkSubject.objects.exists()
    with pytest.raises(HttpError) as missing:
        services.reconcile_external_people(f.actor, f.project.pk, dict(apply=True))
    assert missing.value.status_code == 409
    models.ProjectOutputFact.objects.update(person_name="已变更")
    with pytest.raises(HttpError) as stale:
        services.reconcile_external_people(
            f.actor, f.project.pk, dict(apply=True, preview_token=preview["preview_token"])
        )
    assert stale.value.status_code == 409
    fresh = services.reconcile_external_people(f.actor, f.project.pk, dict(apply=False))
    applied = services.reconcile_external_people(
        f.actor, f.project.pk, dict(apply=True, preview_token=fresh["preview_token"])
    )
    assert applied["created"] == applied["linked"] == 1
    assert models.ExternalWorkSubject.objects.get().display_name == "已变更"


def test_fact_detail_is_bounded_and_api_paginates_safe_fields(registry):
    f = registry
    fact = models.ProjectOutputFact.objects.get()
    for index in range(54):
        fact.pk = None
        fact.source_record_key = f"additional-{index}"
        fact.save(force_insert=True)
    subject = models.ExternalWorkSubject.objects.get()
    detail = services.external_person_detail(f.actor, subject.pk)
    assert detail["fact_count"] == 55
    assert len(detail["facts"]) == 50
    client = TestClient(router)
    response = client.get(f"/external-people/{subject.pk}/facts?offset=50&limit=5", auth=f.actor)
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 55 and len(body["items"]) == 5
    assert body["items"][0]["project_code"] == "OUT-1"
    assert client.get("/external-people?limit=0", auth=f.actor).status_code == 422


@pytest.mark.parametrize("fact_ids", [[], [999999], [1, 1], [0]])
def test_invalid_split_does_not_create_or_rebind(registry, fact_ids):
    f = registry
    manager(f)
    subject = models.ExternalWorkSubject.objects.get()
    with pytest.raises(HttpError) as invalid:
        services.split_external_person(
            f.actor,
            subject.pk,
            dict(
                version=subject.version,
                fact_ids=fact_ids,
                reason="核对",
                display_name="拆分人员",
            ),
        )
    assert invalid.value.status_code == 422
    assert models.ExternalWorkSubject.objects.count() == 1
    assert models.ProjectOutputFact.objects.get().external_subject_id == subject.pk


def test_split_resets_verified_source_boundary(registry):
    f = registry
    manager(f)
    subject = models.ExternalWorkSubject.objects.get()
    subject.identity_status = "VERIFIED"
    subject.subject_type = models.ExternalWorkSubject.SubjectType.PART_TIME_PERSON
    subject.save(update_fields=["identity_status", "subject_type"])
    result = services.split_external_person(
        f.actor,
        subject.pk,
        dict(
            version=subject.version,
            fact_ids=[models.ProjectOutputFact.objects.get().pk],
            reason="同名不同人",
            display_name="拆分人员",
        ),
    )
    subject.refresh_from_db()
    assert subject.identity_status == result["identity_status"] == "UNVERIFIED"
    assert subject.subject_type == models.ExternalWorkSubject.SubjectType.UNKNOWN_EXTERNAL_PERSON


def test_link_refuses_hidden_target_and_stale_target(registry):
    from modules.annotation.use_cases.external_output_identity import create_external_subject

    f = registry
    manager(f)
    source = models.ExternalWorkSubject.objects.get()
    hidden = new_project(f)
    target = create_external_subject("不可见人员")
    models.ExternalSourceIdentity.objects.create(
        project=hidden,
        logical_source_id="hidden",
        source_name="不可见人员",
        external_subject=target,
    )
    with pytest.raises(PermissionDenied):
        services.link_external_person(
            f.actor,
            source.pk,
            dict(
                version=1,
                target_subject_id=target.pk,
                target_version=1,
                reason="核对",
            ),
        )
    with pytest.raises(HttpError) as same:
        services.link_external_person(
            f.actor,
            source.pk,
            dict(
                version=1,
                target_subject_id=source.pk,
                target_version=1,
                reason="核对",
            ),
        )
    assert same.value.status_code == 422
    hidden.pm = f.person
    hidden.save(update_fields=["pm"])
    with pytest.raises(HttpError) as stale:
        services.link_external_person(
            f.actor,
            source.pk,
            dict(
                version=1,
                target_subject_id=target.pk,
                target_version=999,
                reason="核对",
            ),
        )
    assert stale.value.status_code == 409
    source.refresh_from_db()
    assert source.identity_status == "UNVERIFIED"


def test_reconcile_refuses_other_actor_project_and_tampered_preview(registry, settings):
    f = registry
    preview = services.reconcile_external_people(f.actor, f.project.pk, dict(apply=False))
    other, _ = create_ready_actor(settings, suffix="other-reconcile")
    other.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="annotation",
            codename__in=["view_project", "manage_all_projects", "sync_project_output"],
        )
    )
    for actor, project_id, token in [
        (other, f.project.pk, preview["preview_token"]),
        (f.actor, new_project(f, code="OWN", pm=f.person).pk, preview["preview_token"]),
        (f.actor, f.project.pk, preview["preview_token"] + "tampered"),
    ]:
        with pytest.raises(HttpError) as invalid:
            services.reconcile_external_people(
                actor, project_id, dict(apply=True, preview_token=token)
            )
        assert invalid.value.status_code == 409


def test_reconcile_capability_only_needs_project_read_and_checks_sync(registry):
    f = registry
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "self")
    assert services.external_people_reconcile_capabilities(f.actor, f.project.pk) == {
        "can_reconcile": False,
        "can_submit_part_time_exception": True,
    }
    grant_operation(f.person, "annotation.sync_project_output", "self")
    assert services.external_people_reconcile_capabilities(f.actor, f.project.pk) == {
        "can_reconcile": True,
        "can_submit_part_time_exception": True,
    }


def test_reconcile_capability_allows_project_members_without_granting_reconcile(registry, settings):
    f = registry
    activate_granular_permissions()
    qa, qa_person = create_ready_actor(settings, suffix="reconcile-cap-qa")
    pa, pa_person = create_ready_actor(settings, suffix="reconcile-cap-pa")
    member_only, member_only_person = create_ready_actor(settings, suffix="reconcile-cap-member")
    grant_operation(qa_person, "annotation.view_project", "self")
    grant_operation(pa_person, "annotation.view_project", "self")
    grant_operation(pa_person, "annotation.sync_project_output", "self")
    f.project.role_assignments.create(role="QA", person=qa_person)
    f.project.role_assignments.create(role="PA", person=pa_person)
    f.project.role_assignments.create(role="QA", person=member_only_person)
    other = new_project(f, code="OUT-OF-SCOPE", pm=f.project.pm)

    assert services.external_people_reconcile_capabilities(qa, f.project.pk) == {
        "can_reconcile": False,
        "can_submit_part_time_exception": False,
    }
    assert services.external_people_reconcile_capabilities(pa, f.project.pk) == {
        "can_reconcile": False,
        "can_submit_part_time_exception": False,
    }
    assert services.external_people_reconcile_capabilities(member_only, f.project.pk) == {
        "can_reconcile": False,
        "can_submit_part_time_exception": False,
    }
    # Reconcile execution still requires direct project visibility, matching can_reconcile=False.
    with pytest.raises(Http404):
        services.reconcile_external_people(pa, f.project.pk, {"apply": False})

    for member in (qa, pa, member_only):
        with pytest.raises(Http404):
            services.external_people_reconcile_capabilities(member, other.pk)

    grant_operation(qa_person, "annotation.view_project", "all", effect="deny")
    with pytest.raises((PermissionDenied, Http404)):
        services.external_people_reconcile_capabilities(qa, f.project.pk)


def test_revoked_user_and_manage_denial_block_registry_commands(registry):
    f = registry
    manager(f)
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "all")
    grant_operation(f.person, "annotation.manage_external_people", "all")
    grant_operation(f.person, "annotation.manage_external_people", "all", effect="deny")
    subject = models.ExternalWorkSubject.objects.get()
    with pytest.raises(PermissionDenied):
        services.verify_external_person(f.actor, subject.pk, dict(version=1, reason="核对"))
    type(f.actor).objects.filter(pk=f.actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        services.external_people(f.actor)


def test_audit_failure_rolls_back_verify(registry, monkeypatch):
    from modules.annotation.use_cases import external_people as domain

    f = registry
    manager(f)
    subject = models.ExternalWorkSubject.objects.get()

    def fail(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(domain, "record_business_operation", fail)
    with pytest.raises(RuntimeError):
        services.verify_external_person(f.actor, subject.pk, dict(version=1, reason="确认"))
    subject.refresh_from_db()
    assert subject.identity_status == "UNVERIFIED" and subject.version == 1
    assert subject.subject_type == models.ExternalWorkSubject.SubjectType.UNKNOWN_EXTERNAL_PERSON
    assert not models.ProjectMember.objects.filter(external_subject=subject).exists()


def test_link_cannot_claim_orphan_legacy_subject(registry):
    from modules.annotation.use_cases.external_output_identity import create_external_subject

    f = registry
    manager(f)
    source = models.ExternalWorkSubject.objects.get()
    orphan = create_external_subject("无可见来源")
    with pytest.raises(PermissionDenied):
        services.link_external_person(
            f.actor,
            source.pk,
            dict(
                version=source.version,
                target_subject_id=orphan.pk,
                target_version=orphan.version,
                reason="核对",
            ),
        )


def test_hidden_legacy_membership_prevents_global_subject_maintenance(registry):
    f = registry
    manager(f)
    subject = models.ExternalWorkSubject.objects.get()
    models.ProjectMember.objects.create(
        project=new_project(f),
        member_type="EXTERNAL",
        external_subject=subject,
        joined_at=timezone.now(),
        project_role="旧任职",
        work_type="标注",
        status="ACTIVE",
        name_snapshot=subject.display_name,
    )
    assert services.external_person_detail(f.actor, subject.pk)["can_manage"] is False
    with pytest.raises(PermissionDenied):
        services.verify_external_person(f.actor, subject.pk, dict(version=1, reason="核对"))


@pytest.mark.parametrize(
    "command,extra",
    [
        ("verify_external_person", {}),
        ("split_external_person", {"fact_ids": [1], "display_name": None}),
    ],
)
def test_public_commands_reject_null_reason(registry, command, extra):
    f = registry
    manager(f)
    subject = models.ExternalWorkSubject.objects.get()
    with pytest.raises(HttpError) as invalid:
        getattr(services, command)(f.actor, subject.pk, dict(version=1, reason=None, **extra))
    assert invalid.value.status_code == 422


@pytest.mark.parametrize(
    "command", ["verify_external_person", "link_external_person", "split_external_person"]
)
def test_configured_subject_is_read_only_for_all_registry_commands(registry, command):
    f = registry
    manager(f)
    subject = models.ExternalWorkSubject.objects.get()
    models.ProjectMember.objects.create(
        project=f.project,
        member_type="EXTERNAL",
        external_subject=subject,
        joined_at=timezone.now(),
        project_role="旧任职",
        work_type="标注",
        status="ACTIVE",
        name_snapshot=subject.display_name,
    )
    from modules.annotation.use_cases.external_output_identity import create_external_subject

    target = create_external_subject("目标")
    models.ExternalSourceIdentity.objects.create(
        project=f.project,
        logical_source_id="target",
        source_name="目标",
        external_subject=target,
    )
    assert services.external_person_detail(f.actor, subject.pk)["can_manage"] is False
    with pytest.raises(HttpError) as readonly:
        getattr(services, command)(
            f.actor,
            subject.pk,
            dict(
                version=1,
                target_subject_id=target.pk,
                target_version=1,
                reason="确认",
                fact_ids=[models.ProjectOutputFact.objects.get().pk],
                display_name="拆分",
            ),
        )
    assert readonly.value.status_code == 409
    subject.refresh_from_db()
    assert subject.identity_status == "UNVERIFIED" and subject.version == 1
    assert models.ProjectMember.objects.get().external_subject_id == subject.pk


@pytest.mark.django_db(transaction=True)
def test_concurrent_management_accepts_only_one_version(registry):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections

    f = registry
    manager(f)
    subject = models.ExternalWorkSubject.objects.get()
    barrier = Barrier(2)

    def verify():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            result = services.verify_external_person(
                f.actor, subject.pk, dict(version=1, reason="核对")
            )
            return result["version"]
        except HttpError as exc:
            return exc.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: verify(), range(2)))
    assert sorted(results) == [2, 409]
    assert BusinessOperation.objects.filter(action="external_people.verified").count() == 1


@pytest.mark.parametrize(
    "changed",
    [
        {"normalized_fields": {"外部人员类型": "内部"}},
        {"output_quantity": "100.000000"},
        {"raw_fields": {"外部人员类型": "供应商"}},
    ],
)
def test_reconcile_digest_covers_complete_fact_snapshot(registry, changed):
    f = registry
    preview = services.reconcile_external_people(f.actor, f.project.pk, dict(apply=False))
    models.ProjectOutputFact.objects.update(**changed)
    with pytest.raises(HttpError) as changed_error:
        services.reconcile_external_people(
            f.actor,
            f.project.pk,
            dict(
                apply=True,
                preview_token=preview["preview_token"],
            ),
        )
    assert changed_error.value.status_code == 409


def test_ambiguous_legacy_source_identity_reconcile_is_conflict_without_writes(registry):
    f = registry
    f.sync(
        [
            f.row(工号="VENDOR-A", 姓名="同名", 人员类型="外部"),
            f.row(工号="VENDOR-B", 姓名="同名", 人员类型="外部"),
        ]
    )
    identity = models.ExternalSourceIdentity.objects.order_by("pk").first()
    models.ProjectOutputFact.objects.update(
        external_identity=identity, external_subject=identity.external_subject
    )
    models.ExternalSourceIdentity.objects.exclude(pk=identity.pk).delete()
    models.ExternalSourceIdentity.objects.update(source_identity_key=None)
    before = list(models.ProjectOutputFact.objects.order_by("pk").values())
    before_audit = BusinessOperation.objects.count()
    with pytest.raises(HttpError) as ambiguous:
        services.reconcile_external_people(f.actor, f.project.pk, {"apply": False})
    assert ambiguous.value.status_code == 409
    assert "人工核对" in str(ambiguous.value)
    assert list(models.ProjectOutputFact.objects.order_by("pk").values()) == before
    assert models.ExternalSourceIdentity.objects.get().source_identity_key is None
    assert BusinessOperation.objects.count() == before_audit


def test_verify_http_contract_permission_validation_success_and_conflict(registry):
    f = registry
    subject = models.ExternalWorkSubject.objects.get()
    client = Client()
    client.force_login(f.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=f.actor).pk
    session["iam_auth_version"] = f.actor.auth_version
    session.save()
    path = f"/api/v1/annotation-projects/external-people/{subject.pk}/verify"
    payload = {"version": 1, "reason": "已核对"}
    assert client.post(path, data=payload, content_type="application/json").status_code == 403
    manager(f)
    assert (
        client.post(
            path, data={"version": 0, "reason": "核对"}, content_type="application/json"
        ).status_code
        == 422
    )
    result = client.post(path, data=payload, content_type="application/json")
    assert result.status_code == 200
    assert result.json()["identity_status"] == "VERIFIED"
    assert client.post(path, data=payload, content_type="application/json").status_code == 409


@pytest.mark.parametrize("operation", ["verify", "merge", "split"])
def test_granular_registry_actions_are_independent(registry, operation):
    from modules.annotation.use_cases.external_output_identity import create_external_subject

    f = registry
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "self")
    grant_operation(f.person, "annotation.view_external_people", "self")
    code = {
        "verify": "verify_external_person",
        "merge": "merge_external_people",
        "split": "split_external_person",
    }[operation]
    grant_operation(f.person, "annotation." + code)
    subject = models.ExternalWorkSubject.objects.get()
    target = create_external_subject("目标外包人员")
    models.ExternalSourceIdentity.objects.create(
        project=f.project,
        logical_source_id="other-source",
        source_name="目标外包人员",
        source_identity_key="other",
        external_subject=target,
    )
    fact = models.ProjectOutputFact.objects.first()
    detail = services.external_person_detail(f.actor, subject.pk)
    assert {key: detail["can_" + key] for key in ("verify", "merge", "split")} == {
        key: key == operation for key in ("verify", "merge", "split")
    }
    commands = {
        "verify": (services.verify_external_person, dict(version=subject.version, reason="核实")),
        "merge": (
            services.link_external_person,
            dict(
                version=subject.version,
                reason="核实",
                target_subject_id=target.pk,
                target_version=target.version,
            ),
        ),
        "split": (
            services.split_external_person,
            dict(
                version=subject.version,
                reason="核实",
                display_name="拆分外包人员",
                fact_ids=[fact.pk],
            ),
        ),
    }
    for key, (command, body) in commands.items():
        if key != operation:
            with pytest.raises(PermissionDenied):
                command(f.actor, subject.pk, body)
    subject.refresh_from_db()
    assert subject.version == 1
    command, body = commands[operation]
    result = command(f.actor, subject.pk, body)
    assert result["id"] == subject.pk if operation == "verify" else result["id"] != subject.pk


def test_explicit_external_read_denial_blocks_list_detail_facts_and_commands(registry):
    f = registry
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "all")
    grant_operation(f.person, "annotation.view_external_people", "all")
    grant_operation(f.person, "annotation.view_external_people", "all", effect="deny")
    for code in ("verify_external_person", "merge_external_people", "split_external_person"):
        grant_operation(f.person, "annotation." + code)
    subject = models.ExternalWorkSubject.objects.get()
    before = BusinessOperation.objects.count()
    for command, args in (
        (services.external_people, ()),
        (services.external_person_detail, (subject.pk,)),
        (services.external_person_facts, (subject.pk,)),
        (services.verify_external_person, (subject.pk, dict(version=1, reason="不应生效"))),
    ):
        with pytest.raises(PermissionDenied):
            command(f.actor, *args)
    subject.refresh_from_db()
    assert subject.version == 1 and subject.identity_status == "UNVERIFIED"
    assert BusinessOperation.objects.count() == before


def test_project_read_alone_no_longer_grants_granular_registry_read(registry):
    f = registry
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "all")
    with pytest.raises(PermissionDenied):
        services.external_people(f.actor)
    grant_operation(f.person, "annotation.view_external_people", "self")
    assert services.external_people(f.actor)["count"] == 1


def test_external_read_self_denial_filters_before_count_and_hides_direct_ids(registry):
    f = registry
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "all")
    grant_operation(f.person, "annotation.view_external_people", "all")
    grant_operation(f.person, "annotation.view_external_people", "self", effect="deny")
    subject = models.ExternalWorkSubject.objects.get()
    assert services.external_people(f.actor)["count"] == 0
    for command in (services.external_person_detail, services.external_person_facts):
        with pytest.raises(Http404):
            command(f.actor, subject.pk)


def test_verify_promotes_output_external_into_current_list_and_roster(registry):
    f = registry
    manager(f)
    subject = models.ExternalWorkSubject.objects.get()
    assert subject.subject_type == models.ExternalWorkSubject.SubjectType.UNKNOWN_EXTERNAL_PERSON
    assert services.external_people(f.actor, current_only=True)["count"] == 0
    assert services.external_people(f.actor, current_only=False)["count"] == 1
    before_roster = next(
        row
        for row in services.project_personnel(f.actor, f.project.pk)
        if row["external_subject_id"] == subject.pk
    )
    assert before_roster["current_member"] is False

    services.verify_external_person(f.actor, subject.pk, dict(version=1, reason="已核实产出人员"))

    subject.refresh_from_db()
    assert subject.identity_status == models.ExternalWorkSubject.IdentityStatus.VERIFIED
    assert subject.subject_type == models.ExternalWorkSubject.SubjectType.PART_TIME_PERSON
    current = services.external_people(f.actor, current_only=True)
    assert current["count"] == 1
    assert current["items"][0]["id"] == subject.pk
    assert [p["project_id"] for p in current["items"][0]["projects"]] == [f.project.pk]
    assert (
        services.external_people(f.actor, current_only=True, project_id=f.project.pk)["count"] == 1
    )
    after_roster = next(
        row
        for row in services.project_personnel(f.actor, f.project.pk)
        if row["external_subject_id"] == subject.pk
    )
    assert after_roster["current_member"] is True


def test_verify_on_terminal_project_updates_type_without_entering_current_list(registry):
    f = registry
    manager(f)
    f.project.status = "CLOSED"
    f.project.save(update_fields=["status"])
    subject = models.ExternalWorkSubject.objects.get()

    services.verify_external_person(f.actor, subject.pk, dict(version=1, reason="核实历史外部人员"))

    subject.refresh_from_db()
    assert subject.identity_status == models.ExternalWorkSubject.IdentityStatus.VERIFIED
    assert subject.subject_type == models.ExternalWorkSubject.SubjectType.PART_TIME_PERSON
    assert not models.ProjectMember.objects.filter(external_subject=subject).exists()
    assert services.external_people(f.actor, current_only=True)["count"] == 0
    assert services.external_people(f.actor, current_only=False)["count"] == 1


def test_verify_preserves_supplier_person_and_keeps_it_out_of_current_list(registry):
    f = registry
    manager(f)
    subject = models.ExternalWorkSubject.objects.get()
    subject.subject_type = models.ExternalWorkSubject.SubjectType.SUPPLIER_PERSON
    subject.save(update_fields=["subject_type"])

    services.verify_external_person(f.actor, subject.pk, dict(version=1, reason="核实供应商人员"))

    subject.refresh_from_db()
    assert subject.identity_status == models.ExternalWorkSubject.IdentityStatus.VERIFIED
    assert subject.subject_type == models.ExternalWorkSubject.SubjectType.SUPPLIER_PERSON
    assert services.external_people(f.actor, current_only=True)["count"] == 0


def test_verify_after_linking_two_operating_projects_detects_and_resolves_conflict(registry):
    f = registry
    manager(f)
    source = models.ExternalWorkSubject.objects.get()
    other = new_project(f, code="CONFLICT-VERIFY", pm=f.project.pm)
    other.status = "OPERATING"
    other.save(update_fields=["status"])
    today = timezone.localdate()
    models.ProjectOutputFact.objects.filter(project=f.project).update(work_date=today)
    target = models.ExternalWorkSubject.objects.create(
        subject_code="EXT-CONFLICT-2",
        subject_type=models.ExternalWorkSubject.SubjectType.UNKNOWN_EXTERNAL_PERSON,
        display_name=source.display_name,
        source_system="PROJECT_OUTPUT",
    )
    job = models.ProjectOutputSyncJob.objects.create(
        project=other,
        actor=f.actor,
        trigger="MANUAL",
        status="SUCCEEDED",
        source_version=1,
        logical_source_id="other-src",
        frozen_source={},
        date_from=today,
        date_to=today,
    )
    models.ExternalSourceIdentity.objects.create(
        project=other,
        logical_source_id="other-src",
        source_name=target.display_name,
        source_identity_key="other-key",
        external_subject=target,
    )
    models.ProjectOutputFact.objects.create(
        project=other,
        logical_source_id="other-src",
        source_version=1,
        source_record_key="other-fact",
        business_key="other-biz",
        work_date=today,
        person_name=target.display_name,
        person_type="兼职",
        work_type="标注",
        record_kind="DETAIL",
        external_subject=target,
        last_job=job,
    )
    models.ProjectOutputParticipation.objects.create(
        project=other,
        external_subject=target,
        logical_source_id="other-src",
        first_work_date=today,
        last_work_date=today,
        work_types=["标注"],
        first_job=job,
        last_job=job,
    )

    services.link_external_person(
        f.actor,
        source.pk,
        dict(
            version=source.version,
            target_subject_id=target.pk,
            target_version=target.version,
            reason="合并跨项目同人",
        ),
    )
    target.refresh_from_db()
    services.verify_external_person(
        f.actor, target.pk, dict(version=target.version, reason="核实跨项目外部人员")
    )

    current = services.external_people(f.actor, current_only=True)
    assert current["count"] == 1
    assert current["items"][0]["relation_review_state"] == "PENDING_REVIEW"
    assert current["items"][0]["can_resolve_project_conflict"] is True

    target.refresh_from_db()
    resolved = services.resolve_external_project_conflict(
        f.actor,
        target.pk,
        dict(version=target.version, project_id=other.pk, reason="确认在项项目"),
    )
    assert resolved["relation_review_state"] == "NORMAL"
    after = services.external_people(f.actor, current_only=True)
    assert after["count"] == 1
    assert [p["project_id"] for p in after["items"][0]["projects"]] == [other.pk]


def test_verified_output_external_ends_after_15_days_without_manual_subject_type(registry):
    f = registry
    manager(f)
    now = timezone.now()
    today = timezone.localdate(now)
    subject = models.ExternalWorkSubject.objects.get()
    services.verify_external_person(f.actor, subject.pk, dict(version=1, reason="核实兼职身份"))
    assert services.external_people(f.actor, current_only=True)["count"] == 1

    member = models.ProjectMember.objects.get(external_subject=subject, status="ACTIVE")
    member.joined_at = now - timedelta(days=30)
    member.save(update_fields=["joined_at"])
    models.ProjectOutputFact.objects.filter(external_subject=subject).update(
        work_date=today - timedelta(days=16)
    )
    job = f.job()
    job.date_from = today - timedelta(days=15)
    job.date_to = today
    job.status = "SUCCEEDED"
    job.deletion_evidence = {
        "kind": "BASE",
        "scope": "SOURCE",
        "valid": True,
        "complete": True,
        "absent_keys": [],
        "trial_only": False,
    }
    job.save(update_fields=["date_from", "date_to", "status", "deletion_evidence"])
    verify_output_source_deletions(job.pk)

    member.refresh_from_db()
    assert member.status == "INACTIVE" and member.exited_at is not None
    assert services.external_people(f.actor, current_only=True)["count"] == 0
    assert (
        BusinessOperation.objects.filter(
            action="project.external_member_inactivity_ended", object_id=member.pk
        ).count()
        == 1
    )


def test_legacy_verified_unknown_subject_is_visible_and_inactive_eligible(registry):
    f = registry
    now = timezone.now()
    today = timezone.localdate(now)
    subject = models.ExternalWorkSubject.objects.get()
    # Unverified UNKNOWN_EXTERNAL_PERSON with a membership stays excluded from current list.
    member = models.ProjectMember.objects.create(
        project=f.project,
        external_subject=subject,
        member_type="EXTERNAL",
        status="ACTIVE",
        joined_at=now - timedelta(days=30),
        project_role="MEMBER",
        work_type="标注",
        name_snapshot=subject.display_name,
    )
    assert services.external_people(f.actor, current_only=True)["count"] == 0

    # Pre-fix verified record still typed UNKNOWN_EXTERNAL_PERSON becomes visible and eligible.
    subject.identity_status = models.ExternalWorkSubject.IdentityStatus.VERIFIED
    subject.save(update_fields=["identity_status"])
    assert services.external_people(f.actor, current_only=True)["count"] == 1

    models.ProjectOutputFact.objects.filter(external_subject=subject).update(
        work_date=today - timedelta(days=16)
    )
    job = f.job()
    job.date_from = today - timedelta(days=15)
    job.date_to = today
    job.status = "SUCCEEDED"
    job.deletion_evidence = {
        "kind": "BASE",
        "scope": "SOURCE",
        "valid": True,
        "complete": True,
        "absent_keys": [],
        "trial_only": False,
    }
    job.save(update_fields=["date_from", "date_to", "status", "deletion_evidence"])
    verify_output_source_deletions(job.pk)

    member.refresh_from_db()
    assert member.status == "INACTIVE" and member.exited_at is not None
    assert services.external_people(f.actor, current_only=True)["count"] == 0
