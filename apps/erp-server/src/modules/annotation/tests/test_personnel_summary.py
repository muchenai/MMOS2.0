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

    today = timezone.localdate()
    job = models.ProjectOutputSyncJob.objects.create(
        project=f.project,
        actor=f.actor,
        date_from=today,
        date_to=today,
        source_version=1,
        logical_source_id="summary",
        status="SUCCEEDED",
    )
    models.ProjectOutputParticipation.objects.create(
        project=f.project,
        external_subject=subject,
        logical_source_id="summary",
        first_work_date=today,
        last_work_date=today,
        first_job=job,
        last_job=job,
        work_types=["QA"],
    )
    page = services.project_personnel_summary(
        f.actor, search="summary-ext external", work_types=["质检"]
    )
    assert [row["project_id"] for row in page["items"]] == [f.project.pk]
    with CaptureQueriesContext(connection) as queries:
        empty = services.project_personnel_summary(f.actor, search="no-such-person")
    assert empty["count"] == 0
    assert not any('FROM "project_output_participation"' in q["sql"] for q in queries)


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


def test_project_personnel_exposes_read_only_monthly_cost_label_without_hr_permission(
    output_fixture, client
):
    from datetime import date

    f = output_fixture
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "self")
    f.project.is_legacy = False
    f.project.project_origin = "HISTORICAL_IMPORT"
    f.project.save(update_fields=["is_legacy", "project_origin"])

    labeled_person = Person.objects.create(employee_no="COST-001", name="有级别成员")
    pending_person = Person.objects.create(employee_no="COST-002", name="待补级别成员")
    external = models.ExternalWorkSubject.objects.create(
        subject_code="COST-EXT", display_name="外部成员", subject_type="PART_TIME_PERSON"
    )
    for identity, kind in (
        ({"person": labeled_person}, "INTERNAL"),
        ({"person": pending_person}, "INTERNAL"),
        ({"external_subject": external}, "EXTERNAL"),
    ):
        models.ProjectMember.objects.create(
            project=f.project,
            member_type=kind,
            status="ACTIVE",
            joined_at=timezone.now(),
            project_role="ANNOTATOR",
            work_type="标注",
            name_snapshot=kind,
            **identity,
        )

    month = date(2026, 12, 1)
    hr.import_monthly_cost_label(
        person_id=labeled_person.pk,
        month=month,
        label="L3",
        delivery_line="通用评测交付线",
        source_record_id="rec-labeled",
    )
    hr.import_monthly_cost_label(
        person_id=pending_person.pk,
        month=month,
        label="",
        delivery_line="通用评测交付线",
        source_record_id="rec-pending",
    )

    from modules.iam.models import FeishuIdentity

    client.force_login(f.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=f.actor).pk
    session["iam_auth_version"] = f.actor.auth_version
    session.save()
    # 确认当前用户没有 HR 人员查看或成本标签维护权限，依然可以读取项目人员的只读成本级别。
    assert client.get(f"/api/v1/hr/people/{labeled_person.pk}").status_code == 403

    response = client.get(f"/api/v1/annotation-projects/projects/{f.project.pk}/personnel")
    assert response.status_code == 200
    by_key = {row["key"]: row for row in response.json()}
    assert by_key[f"person:{labeled_person.pk}"]["monthly_cost_label"] == {
        "month": month.isoformat(),
        "label": "L3",
        "pending": False,
    }
    assert by_key[f"person:{pending_person.pk}"]["monthly_cost_label"] == {
        "month": month.isoformat(),
        "label": "",
        "pending": True,
    }
    assert by_key[f"person:{f.person.pk}"]["monthly_cost_label"] == {
        "month": month.isoformat(),
        "label": "",
        "pending": False,
    }
    assert by_key[f"external:{external.pk}"]["monthly_cost_label"] is None
    assert by_key[f"external:{external.pk}"]["roster_is_part_time"] is True
    assert by_key[f"person:{labeled_person.pk}"]["roster_employment_type"] == "全职"
    assert by_key[f"person:{labeled_person.pk}"]["roster_cost"] is None
    assert "no-store" in response["Cache-Control"]
    role = models.ProjectRoleAssignment.objects.create(
        project=f.project, person=f.person, role="QA"
    )

    def cost():
        rows = client.get(f"/api/v1/annotation-projects/projects/{f.project.pk}/personnel").json()
        return next(r["roster_cost"] for r in rows if r["person_id"] == labeled_person.pk)

    assert cost() is None
    grant_operation(f.person, "annotation.delegate_project_member_cost", "self")
    assert cost() == {"month": "2026-12-01", "daily_rate": "517.50"}
    f.project.member_permission_defaults = {"QA": ["project_read"]}
    f.project.save(update_fields=["member_permission_defaults"])
    assert cost() is None
    role.role = "PA"
    role.save()
    assert cost()["daily_rate"] == "517.50"
    role.permission_overrides = {"cost": False}
    role.save()
    assert cost() is None
    role.delete()
    assert cost() is None

    summary = client.get(
        "/api/v1/annotation-projects/project-personnel", {"project_id": f.project.pk}
    )
    assert summary.status_code == 200
    summary_by_key = {row["key"]: row for row in summary.json()["items"]}
    assert summary_by_key[f"person:{labeled_person.pk}"]["monthly_cost_label"]["label"] == "L3"
    assert summary_by_key[f"person:{pending_person.pk}"]["monthly_cost_label"]["pending"] is True
    assert summary_by_key[f"external:{external.pk}"]["monthly_cost_label"] is None

    multi_summary = client.get(
        "/api/v1/annotation-projects/project-personnel",
        {
            "project_ids": [f.project.pk],
            "member_types": ["INTERNAL", "EXTERNAL"],
        },
    )
    assert multi_summary.status_code == 200
    assert {row["key"] for row in multi_summary.json()["items"]} >= {
        f"person:{labeled_person.pk}",
        f"external:{external.pk}",
    }

    internal_only = client.get(
        "/api/v1/annotation-projects/project-personnel",
        {
            "project_ids": [f.project.pk],
            "member_types": ["INTERNAL"],
        },
    )
    assert internal_only.status_code == 200
    assert all(row["member_type"] == "INTERNAL" for row in internal_only.json()["items"])

    hidden_multi = client.get(
        "/api/v1/annotation-projects/project-personnel",
        {"project_ids": [f.project.pk, f.project.pk + 99999]},
    )
    assert hidden_multi.status_code == 404
