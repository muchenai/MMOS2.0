from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Permission

from modules.annotation.use_cases.project_metrics import summarize_metrics


@pytest.fixture
def metrics_fixture(output_fixture):
    f = output_fixture
    f.actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    )
    f.project.is_legacy = False
    f.project.project_origin = "HISTORICAL_IMPORT"
    f.project.status = "OPERATING"
    f.project.save(update_fields=["is_legacy", "project_origin", "status"])
    return f


def row(pk, kind="DETAIL", person_type="内部", quantity="10", hours="2", work_type="标注"):
    return SimpleNamespace(
        pk=pk,
        record_kind=kind,
        person_type=person_type,
        output_quantity=Decimal(quantity) if quantity is not None else None,
        attendance_hours=Decimal(hours) if hours is not None else None,
        effective_quantity=None,
        work_date=date(2026, 10, 1),
        subproject_identifier="",
        work_type=work_type,
    )


def test_summary_and_details_are_not_added_twice():
    data = summarize_metrics(
        [
            row(1, quantity="6"),
            row(2, person_type="外部", quantity="4"),
            row(3, kind="SUMMARY", quantity="10"),
        ]
    )
    assert data["metrics"]["total_output"]["value"] == "10"
    assert data["metrics"]["internal_output"]["value"] == "6"
    assert data["metrics"]["external_output"]["value"] == "4"
    assert data["metrics"]["efficiency"]["value"] == "2.500000"


def test_blank_hours_are_zero_and_zero_denominator_does_not_produce_efficiency():
    data = summarize_metrics([row(1, hours=None)])
    assert data["metrics"]["internal_hours"]["value"] == "0"
    assert data["metrics"]["efficiency"]["value"] is None


def test_real_zero_quantity_is_displayed_as_zero():
    data = summarize_metrics([row(1, quantity="0")])
    assert data["metrics"]["total_output"]["value"] == "0"
    assert data["metrics"]["efficiency"]["value"] == "0.000000"


def test_mixed_types_disable_efficiency_and_summary_mismatch_is_explained():
    data = summarize_metrics(
        [row(1), row(2, work_type="审核"), row(3, kind="SUMMARY", quantity="50", work_type="")]
    )
    assert data["metrics"]["efficiency"]["reason"] == "MIXED_WORK_TYPES"
    assert "SUMMARY_MISMATCH" in data["warnings"]


def test_empty_rows_show_no_data_not_zero():
    assert all(item["value"] is None for item in summarize_metrics([])["metrics"].values())


def test_metrics_use_current_source_month_and_confirmed_rows(metrics_fixture):
    from modules.annotation import services
    from modules.annotation.models import ProjectOutputFact, ProjectOutputSyncJob

    f = metrics_fixture
    config = f.configure()
    job = ProjectOutputSyncJob.objects.create(
        project=f.project,
        actor=f.actor,
        status="SUCCEEDED",
        date_from=date(2026, 10, 1),
        date_to=date(2026, 10, 31),
        source_version=1,
        logical_source_id=config["logical_source_id"],
    )
    for key, day, source, status, quantity in [
        ("a", date(2026, 10, 1), config["logical_source_id"], "已确认", "10"),
        ("b", date(2026, 10, 2), config["logical_source_id"], "待确认", "20"),
        ("old-source", date(2026, 10, 1), "old", "已确认", "1000"),
        ("old-month", date(2026, 9, 1), config["logical_source_id"], "已确认", "1000"),
    ]:
        ProjectOutputFact.objects.create(
            project=f.project,
            last_job=job,
            logical_source_id=source,
            source_record_key=key,
            business_key=key,
            person_key=key,
            source_version=1,
            work_date=day,
            work_type="标注",
            person_type="内部",
            output_quantity=quantity,
            attendance_hours="2",
            confirmation_status=status,
        )
    result = services.project_metrics(
        f.actor, f.project.pk, month="2026-10", confirmation_status="已确认"
    )
    assert result["output"]["metrics"]["total_output"]["value"] == "10.000000"
    assert result["output"]["detail_count"] == 1
    assert result["output"]["coverage_from"] == date(2026, 10, 1)
    assert set(result["output"]["confirmation_statuses"]) == {"已确认", "待确认"}


def test_output_and_attendance_permissions_do_not_leak_each_other(metrics_fixture, monkeypatch):
    from modules.annotation.use_cases import project_metrics as domain

    f = metrics_fixture
    monkeypatch.setattr(domain, "output_project_allowed", lambda *a, **kw: False)
    monkeypatch.setattr(domain, "authorization", lambda actor: (actor, {}, f.person.pk))
    result = domain.project_metrics(f.actor, f.project.pk, month="2026-10")
    assert result["output"] is None and result["attendance"] is None


def test_attendance_counts_only_effective_rows(metrics_fixture, monkeypatch):
    from uuid import uuid4

    from django.utils import timezone

    from modules.annotation.models import (
        EffectiveMonthlyAttendance,
        MonthlyAttendanceRow,
        MonthlyAttendanceSubmission,
    )
    from modules.annotation.use_cases import project_metrics as domain

    f = metrics_fixture
    monkeypatch.setattr(domain, "output_project_allowed", lambda *a, **kw: False)
    monkeypatch.setattr(
        domain, "authorization", lambda actor: (actor, {domain.VIEW: "self"}, f.person.pk)
    )
    for number, days in enumerate(["8", "10"]):
        submission = MonthlyAttendanceSubmission.objects.create(
            project=f.project,
            month=date(2026, 10, 1),
            actor=f.actor,
            submitted_at=timezone.now(),
            source_kind="ONLINE",
            intent={},
            idempotency_key=uuid4(),
            read_status="SUCCEEDED",
        )
        candidate = MonthlyAttendanceRow.objects.create(
            submission=submission,
            ordinal=1,
            person_key="one",
            role="PM",
            values={"attendance_days": days},
        )
        if number == 1:
            EffectiveMonthlyAttendance.objects.create(
                project=f.project,
                month=date(2026, 10, 1),
                person_key="one",
                role="PM",
                row=candidate,
                values=candidate.values,
                effective_at=timezone.now(),
            )
    result = domain.project_metrics(f.actor, f.project.pk, month="2026-10")
    assert result["output"] is None
    assert result["attendance"]["total_days"]["value"] == "10"
    assert result["attendance"]["row_count"] == 1


def test_invalid_month_is_rejected(metrics_fixture):
    import pytest
    from ninja.errors import HttpError

    from modules.annotation import services

    with pytest.raises(HttpError) as error:
        services.project_metrics(metrics_fixture.actor, metrics_fixture.project.pk, month="2026-13")
    assert error.value.status_code == 422


def test_metrics_http_contract(metrics_fixture):
    from ninja.testing import TestClient

    from modules.annotation.output_api import router

    f = metrics_fixture
    response = TestClient(router).get(
        f"/projects/{f.project.pk}/metrics?month=2026-10", auth=f.actor
    )
    assert response.status_code == 200
    data = response.json()
    assert data["date_from"] == "2026-10-01"
    assert data["date_to"] == "2026-10-31"
    assert data["output"]["metrics"]["total_output"]["value"] is None
    assert data["output"]["source_status"] == "UNCONFIGURED"


def test_project_scope_cannot_be_bypassed_by_metrics(metrics_fixture):
    from django.http import Http404

    from modules.annotation import services
    from modules.annotation.models import Project
    from modules.hr.models import Person

    f = metrics_fixture
    outsider = Person.objects.create(name="Other", employee_no="METRIC-OTHER")
    project = Project.objects.create(
        project_code="METRIC-OTHER",
        project_name="Other",
        customer=f.project.customer,
        pm=outsider,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        status="OPERATING",
    )
    with pytest.raises(Http404):
        services.project_metrics(f.actor, project.pk, month="2026-10")
    with pytest.raises(Http404):
        services.project_person_type_issues(f.actor, project.pk, month="2026-10")


def test_zero_hours_and_unclassified_people_are_explicit():
    assert summarize_metrics([row(1, hours="0")])["metrics"]["efficiency"]["reason"] == "ZERO_HOURS"
    data = summarize_metrics([row(1, person_type="")])
    assert data["metrics"]["internal_output"]["value"] == "0"
    assert data["metrics"]["internal_output"]["partial"] is True
    assert "UNKNOWN_PERSON_TYPE" in data["warnings"]


@pytest.mark.parametrize("source_type", ["全职", "QA", "项目经理", "线上实习生", ""])
def test_metrics_use_bound_hr_identity_for_source_job_categories(source_type):
    fact = row(1, person_type=source_type)
    fact.person_id = 9
    fact.person = SimpleNamespace(person_type="INTERNAL")
    result = summarize_metrics([fact])
    assert result["warnings"] == []
    assert result["unknown_type_rows"] == result["unknown_type_people"] == 0
    assert result["metrics"]["internal_output"]["value"] == "10"
    assert result["metrics"]["external_output"]["value"] == "0"


def test_unknown_or_conflicting_people_do_not_hide_known_subtotals():
    known = row(1)
    conflict = row(2, person_type="外部")
    conflict.person_id = 10
    conflict.person = SimpleNamespace(person_type="INTERNAL")
    missing = row(3, person_type="未知")
    missing.person_key = "unknown-person"
    missing2 = row(4, person_type="未知")
    missing2.person_key = "unknown-person"
    external = row(5, person_type="兼职")
    result = summarize_metrics([known, conflict, missing, missing2, external])
    assert result["unknown_type_rows"] == 3
    assert result["unknown_type_people"] == 2
    assert result["metrics"]["internal_output"] == {
        "value": "10",
        "reason": "",
        "partial": True,
    }
    assert result["metrics"]["external_hours"]["value"] == "2"
    assert result["metrics"]["total_output"]["value"] == "50"


def test_issue_details_share_source_month_confirmation_and_authorization(
    metrics_fixture, monkeypatch
):
    from django.core.exceptions import PermissionDenied
    from ninja.testing import TestClient

    from modules.annotation import services
    from modules.annotation.models import ProjectOutputFact, ProjectOutputSyncJob
    from modules.annotation.output_api import router
    from modules.annotation.use_cases import project_metrics as domain

    f = metrics_fixture
    config = f.configure()
    source = config["logical_source_id"]
    job = ProjectOutputSyncJob.objects.create(
        project=f.project,
        actor=f.actor,
        status="SUCCEEDED",
        source_version=1,
        logical_source_id=source,
        date_from=date(2026, 10, 1),
        date_to=date(2026, 10, 31),
    )
    for key, day, src, status, source_type in [
        ("good", date(2026, 10, 1), source, "已确认", "全职"),
        ("conflict-a", date(2026, 10, 2), source, "已确认", "外部"),
        ("conflict-b", date(2026, 10, 3), source, "已确认", "外部"),
        ("pending", date(2026, 10, 1), source, "待确认", "外部"),
        ("old-month", date(2026, 9, 1), source, "已确认", "外部"),
        ("old-source", date(2026, 10, 1), "old", "已确认", "外部"),
    ]:
        ProjectOutputFact.objects.create(
            project=f.project,
            last_job=job,
            source_version=1,
            logical_source_id=src,
            source_record_key=key,
            business_key=key,
            person_key="same-employee",
            person=f.person,
            employee_no=f.person.employee_no,
            person_type=source_type,
            work_date=day,
            confirmation_status=status,
            output_quantity="10",
            attendance_hours="2",
        )
    query = {"month": "2026-10", "confirmation_status": "已确认"}
    result = services.project_metrics(f.actor, f.project.pk, **query)["output"]
    assert result["unknown_type_rows"] == 2 and result["unknown_type_people"] == 1
    assert result["metrics"]["internal_output"]["value"] == "10.000000"
    issues = services.project_person_type_issues(f.actor, f.project.pk, **query, offset=1, limit=1)
    assert issues["count"] == 2 and len(issues["items"]) == 1
    item = issues["items"][0]
    assert item["work_date"] == date(2026, 10, 3)
    assert item["reason"] == "IDENTITY_CONFLICT"
    assert item["source_person_type"] == "外部" and item["master_person_type"] == "INTERNAL"
    response = TestClient(router).get(
        f"/projects/{f.project.pk}/metrics/person-type-issues?month=2026-10&limit=1", auth=f.actor
    )
    assert response.status_code == 200 and response.json()["count"] == 3
    monkeypatch.setattr(domain, "output_project_allowed", lambda *a, **kw: False)
    with pytest.raises(PermissionDenied):
        services.project_person_type_issues(f.actor, f.project.pk, **query)


def test_overlapping_summaries_cannot_produce_a_total():
    first = row(1, kind="SUMMARY", work_type="")
    first.subproject_identifier = "child"
    second = row(2, kind="SUMMARY", work_type="标注")
    data = summarize_metrics([first, second])
    assert data["metrics"]["total_output"]["value"] is None
    assert data["metrics"]["total_output"]["reason"] == "overlapping_summary_scopes"
