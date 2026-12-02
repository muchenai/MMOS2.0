import pytest
from django.contrib.auth.models import Permission
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests.granular_helpers import activate_granular_permissions, grant_operation

from modules.annotation import models, services
from modules.hr import services as hr
from modules.hr.models import Candidate, OnboardingAnomaly, PendingOnboarding, Person
from modules.iam.services import read_scope


def test_personnel_summary_query_growth_and_page_order(output_fixture):
    f = output_fixture
    f.project.is_legacy = False
    f.project.project_origin = "HISTORICAL_IMPORT"
    f.project.save(update_fields=["is_legacy", "project_origin"])
    f.actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    )
    subject = models.ExternalWorkSubject.objects.create(
        subject_code="SUMMARY-EXT", display_name="External", subject_type="PART_TIME_PERSON"
    )
    project_ids = []
    query_counts = []
    for n in range(5):
        project = (
            f.project
            if not n
            else models.Project.objects.create(
                project_code=f"SUMMARY-{n}",
                project_name=f"Summary {n}",
                customer=f.project.customer,
                pm=f.person,
                status="OPERATING",
                is_legacy=False,
                project_origin="HISTORICAL_IMPORT",
            )
        )
        project_ids.append(project.pk)
        for identity, kind in (
            ({"person": f.person}, "INTERNAL"),
            ({"external_subject": subject}, "EXTERNAL"),
        ):
            models.ProjectMember.objects.create(
                project=project,
                member_type=kind,
                status="ACTIVE",
                joined_at=timezone.now(),
                project_role="MEMBER",
                work_type="标注",
                name_snapshot=kind,
                **identity,
            )
        if n not in (0, 4):
            continue
        with CaptureQueriesContext(connection) as queries, read_scope():
            page = services.project_personnel_summary(f.actor, offset=n * 2 + 1, limit=1)
        query_counts.append(len(queries))
        assert (page["count"], page["people_count"]) == (2 * (n + 1), 2)
        [item] = page["items"]
        assert (item["project_id"], item["key"]) == (project_ids[-1], f"external:{subject.pk}")
        assert item["relation_review_state"] == ("PENDING_REVIEW" if n else "NORMAL")
    assert query_counts[1] <= query_counts[0] + 1, query_counts


def test_summary_keeps_scope_and_filters_after_candidate_identity_merge(
    output_fixture, monkeypatch
):
    f = output_fixture
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "self")
    f.project.is_legacy = False
    f.project.project_origin = "HISTORICAL_IMPORT"
    f.project.save(update_fields=["is_legacy", "project_origin"])
    other = Person.objects.create(employee_no="OTHER-PM", name="Other")
    hidden = models.Project.objects.create(
        project_code="HIDDEN",
        project_name="Hidden",
        pm=other,
        customer=f.project.customer,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        status="OPERATING",
    )
    for project in (f.project, hidden):
        candidate = Candidate.objects.create(
            training_project=project, details={"name": "Candidate"}
        )
        case = PendingOnboarding.objects.create(
            person=f.person, details={"local_training_candidate_id": str(candidate.pk)}
        )
        OnboardingAnomaly.objects.create(
            onboarding=case,
            kind="CONTRACT_UNSIGNED",
            state="OPEN",
            recipient_role="HR",
            recipient_key="hr",
            reminder_date=timezone.localdate(),
        )
    read_visible_cases = hr.visible_project_onboarding_case_ids

    def resolve_before_page_projection(actor, case_ids):
        OnboardingAnomaly.objects.filter(onboarding_id__in=case_ids).update(state="RESOLVED")
        return read_visible_cases(actor, case_ids)

    monkeypatch.setattr(hr, "visible_project_onboarding_case_ids", resolve_before_page_projection)
    page = services.project_personnel_summary(
        f.actor,
        search=f.person.employee_no.lower(),
        training_stage="day_1",
        anomaly="CONTRACT_UNSIGNED",
    )
    assert (page["count"], page["people_count"]) == (1, 1)
    [row] = page["items"]
    assert (row["project_id"], row["key"], row["onboarding_id"]) == (
        f.project.pk,
        f"person:{f.person.pk}",
        None,
    )
    assert row["roles"] == ["PM"] and row["sources"] == ["职责配置", "候选人培训"]
    assert row["onboarding_anomalies"] == ["CONTRACT_UNSIGNED"]
    assert services.project_personnel_summary(f.actor, anomaly="CONTRACT_UNSIGNED")["count"] == 0
    with pytest.raises(Http404):
        services.project_personnel_summary(f.actor, project_id=hidden.pk)
    f.project.status = "CLOSED"
    f.project.save(update_fields=["status"])
    assert services.project_personnel_summary(f.actor, project_id=f.project.pk) == {
        "count": 0,
        "people_count": 0,
        "items": [],
    }
