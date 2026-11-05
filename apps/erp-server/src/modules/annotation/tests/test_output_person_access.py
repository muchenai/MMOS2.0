from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.annotation import models, services
from modules.audit.models import BusinessOperation
from modules.iam.models import User


def test_person_capability_requires_identity_and_summary_never_links(sync_fixture):
    f = sync_fixture
    f.sync([f.row(), f.row(人员类型="项目汇总", 工号="", 姓名="", 工作类型="")])
    page = services.output_records(f.actor, f.project.pk, {})
    detail = next(row for row in page["items"] if row["record_kind"] == "DETAIL")
    summary = next(row for row in page["items"] if row["record_kind"] == "SUMMARY")
    assert detail["can_view_person"] is True
    assert summary["can_view_person"] is False
    models.ProjectOutputFact.objects.filter(record_kind="DETAIL").update(person=None)
    page = services.output_records(f.actor, f.project.pk, {})
    assert not next(row for row in page["items"] if row["record_kind"] == "DETAIL")[
        "can_view_person"
    ]
    with pytest.raises(HttpError):
        services.output_person_records(f.actor, f.project.pk, detail["person_key"], {})


def test_external_mapping_without_employee_is_navigable_but_hash_alone_is_not(sync_fixture):
    f = sync_fixture
    f.sync([f.row(工号="", 姓名="外部甲", 人员类型="兼职")])
    fact = models.ProjectOutputFact.objects.get()
    assert fact.external_subject_id and fact.external_identity_id
    assert services.output_records(f.actor, f.project.pk, {})["items"][0]["can_view_person"]
    assert services.output_person_records(f.actor, f.project.pk, fact.person_key, {})["count"] == 1
    models.ProjectOutputFact.objects.update(external_identity=None)
    assert not services.output_records(f.actor, f.project.pk, {})["items"][0]["can_view_person"]
    with pytest.raises(HttpError):
        services.output_person_records(f.actor, f.project.pk, fact.person_key, {})


def test_manual_split_same_key_is_ambiguous_even_with_date_filter(sync_fixture):
    f = sync_fixture
    f.sync(
        [
            f.row(工号="", 姓名="同名", 人员类型="兼职"),
            f.row(工号="", 姓名="同名", 人员类型="兼职", 日期="2026-10-11"),
        ]
    )
    other = models.ExternalWorkSubject.objects.create(
        subject_code="SPLIT", display_name="同名", subject_type="PART_TIME_PERSON"
    )
    fact = models.ProjectOutputFact.objects.first()
    models.ProjectOutputFact.objects.filter(pk=fact.pk).update(external_subject=other)
    assert all(
        not row["can_view_person"]
        for row in services.output_records(f.actor, f.project.pk, {})["items"]
    )
    with pytest.raises(HttpError):
        services.output_person_records(
            f.actor, f.project.pk, fact.person_key, {"date_to": fact.work_date}
        )


def test_person_read_audits_success_and_denial_without_person_payload(sync_fixture):
    f = sync_fixture
    f.sync([f.row()])
    fact = models.ProjectOutputFact.objects.get()
    request = SimpleNamespace(request_id=uuid4())
    query = {"limit": 1, "offset": 0}
    services.output_person_records(f.actor, f.project.pk, fact.person_key, query, request=request)
    services.output_person_records(f.actor, f.project.pk, fact.person_key, query, request=request)
    events = BusinessOperation.objects.filter(object_type="project_output_person_read")
    assert events.count() == 1
    event = events.get()
    assert event.actor_id == f.actor.pk
    assert event.after["result_count"] == 1
    assert event.after["outcome"] == "succeeded"
    assert event.after["request_id"] == str(request.request_id)
    assert event.after["employee_no"] == f.person.employee_no
    assert event.created_at.utcoffset().total_seconds() == 0
    services.output_person_records(
        f.actor,
        f.project.pk,
        fact.person_key,
        {"offset": 1},
        request=SimpleNamespace(request_id=uuid4()),
    )
    assert events.count() == 2
    outsider = User.objects.create_user(username="person-read-denied")
    with pytest.raises(PermissionDenied):
        services.output_person_records(outsider, f.project.pk, fact.person_key, {})
    denied = events.order_by("-pk").first()
    assert denied.actor_id == outsider.pk
    assert denied.after["outcome"] == "denied"
    assert "employee_no" not in denied.after
    assert "person_key" not in denied.after
    assert "normalized_fields" not in str(event.after)


def test_person_read_current_source_and_explicit_historical_source_are_isolated(sync_fixture):
    f = sync_fixture
    f.sync([f.row()])
    fact = models.ProjectOutputFact.objects.get()
    models.ProjectOutputFact.objects.filter(pk=fact.pk).update(logical_source_id="historical")
    with pytest.raises(HttpError):
        services.output_person_records(f.actor, f.project.pk, fact.person_key, {})
    result = services.output_person_records(
        f.actor, f.project.pk, fact.person_key, {"logical_source_id": "historical"}
    )
    assert result["count"] == 1


def test_stale_actor_demotion_denies_person_detail(sync_fixture):
    f = sync_fixture
    f.sync([f.row()])
    admin = User.objects.create_superuser(username="person-read-admin")
    key = models.ProjectOutputFact.objects.get().person_key
    assert services.output_person_records(admin, f.project.pk, key, {})["count"] == 1
    User.objects.filter(pk=admin.pk).update(is_superuser=False)
    with pytest.raises(PermissionDenied):
        services.output_person_records(admin, f.project.pk, key, {})


@pytest.mark.parametrize("broken", ["source", "project", "inactive", "merged"])
def test_external_mapping_must_match_scope_and_active_subject(sync_fixture, broken):
    f = sync_fixture
    f.sync([f.row(工号="", 姓名="外部甲", 人员类型="兼职")])
    fact = models.ProjectOutputFact.objects.get()
    if broken == "source":
        models.ExternalSourceIdentity.objects.filter(pk=fact.external_identity_id).update(
            logical_source_id="other"
        )
    elif broken == "project":
        other = models.Project.objects.create(
            project_code="OTHER-ID", project_name="Other", customer=f.project.customer
        )
        models.ExternalSourceIdentity.objects.filter(pk=fact.external_identity_id).update(
            project=other
        )
    else:
        models.ExternalWorkSubject.objects.filter(pk=fact.external_subject_id).update(
            **({"is_active": False} if broken == "inactive" else {"identity_status": "MERGED"})
        )
    assert not services.output_records(f.actor, f.project.pk, {})["items"][0]["can_view_person"]
    with pytest.raises(HttpError):
        services.output_person_records(f.actor, f.project.pk, fact.person_key, {})


def test_name_equality_does_not_merge_distinct_external_identities(sync_fixture):
    f = sync_fixture
    f.sync(
        [
            f.row(工号="EXT-A", 姓名="同名", 人员类型="兼职"),
            f.row(工号="EXT-B", 姓名="同名", 人员类型="兼职"),
        ]
    )
    page = services.output_records(f.actor, f.project.pk, {})
    assert len({row["person_key"] for row in page["items"]}) == 2
    for row in page["items"]:
        assert row["can_view_person"]
        assert (
            services.output_person_records(f.actor, f.project.pk, row["person_key"], {})["count"]
            == 1
        )


def test_person_http_requests_audit_independently_with_source_and_filter(sync_fixture):
    from ninja.testing import TestClient

    from modules.annotation.output_api import router

    f = sync_fixture
    f.sync([f.row()])
    fact = models.ProjectOutputFact.objects.get()
    client = TestClient(router)
    url = f"/projects/{f.project.pk}/output-people/{fact.person_key}/records"
    assert client.get(url + "?limit=1", auth=f.actor).status_code == 200
    assert client.get(url + "?limit=1&offset=1", auth=f.actor).status_code == 200
    events = BusinessOperation.objects.filter(object_type="project_output_person_read")
    assert events.count() == 2
    assert [e.after["offset"] for e in events.order_by("pk")] == [0, 1]
    assert events.first().after["logical_source_id"] == fact.logical_source_id


def test_person_identity_projection_deduplicates_history_without_loading_payload(
    sync_fixture, monkeypatch
):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.annotation.use_cases import output_person_access

    f = sync_fixture
    f.sync([f.row(), f.row(日期="2026-10-11")])
    original = models.ProjectOutputFact.objects.first()
    clones = []
    for index in range(40):
        clone = models.ProjectOutputFact.objects.get(pk=original.pk)
        clone.pk = None
        clone.source_record_key = f"history-{index}"
        clone.raw_fields = {"large": "x" * 10000}
        clone.normalized_fields = {"large": "y" * 10000}
        clones.append(clone)
    models.ProjectOutputFact.objects.bulk_create(clones)
    observed = []
    resolve = output_person_access.identity_of

    def track(evidence):
        observed.append(evidence)
        return resolve(evidence)

    monkeypatch.setattr(output_person_access, "identity_of", track)
    with CaptureQueriesContext(connection) as captured:
        result = output_person_access.person_access_for_rows([original])
    assert len(captured) == 1
    sql = captured[0]["sql"].lower()
    assert "select distinct" in sql
    assert "raw_fields" not in sql and "normalized_fields" not in sql
    assert len(observed) == 1
    assert result[(original.project_id, original.logical_source_id, original.person_key)][0]


def test_audit_request_dedup_preserves_distinct_queries(sync_fixture):
    f = sync_fixture
    f.sync([f.row()])
    key = models.ProjectOutputFact.objects.get().person_key
    request = SimpleNamespace(request_id=uuid4())
    services.output_person_records(f.actor, f.project.pk, key, {"offset": 0}, request=request)
    services.output_person_records(f.actor, f.project.pk, key, {"offset": 1}, request=request)
    assert BusinessOperation.objects.filter(object_type="project_output_person_read").count() == 2
