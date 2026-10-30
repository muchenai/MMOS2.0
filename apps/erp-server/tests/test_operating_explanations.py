from datetime import date
from types import SimpleNamespace

import pytest
from ninja.errors import HttpError
from tests import test_operating_weekly_reports as weekly_tests
from tests.test_operating_weekly_reports import payload

from modules.annotation import services
from modules.annotation.models import OperatingWeeklyReport
from modules.annotation.use_cases.operations import dashboard

setup = weekly_tests.setup


def test_unconfirmed_counts_distinguish_project_from_week():
    rows = [
        {"project_id": 1, "confirmed": False},
        {"project_id": 1, "confirmed": False},
        {"project_id": 2, "confirmed": True},
    ]
    assert dashboard.confirmation_counts(rows) == {
        "unconfirmed_project_count": 1,
        "unconfirmed_week_count": 2,
    }
    assert dashboard.confirmation_counts([])["unconfirmed_week_count"] == 0


def test_reason_projection_keeps_missing_details_explicit():
    from modules.annotation.use_cases.operations.explanations import explain_report

    report = SimpleNamespace(pk=None, week_start=date(2026, 10, 23), result={})
    entry = {
        "confirmed": False,
        "calculation_state": "success",
        "issues": [],
        "value_complete": True,
        "cost_complete": False,
        "profit_complete": False,
    }
    row = explain_report(report, entry)
    assert row["report_status"] == "UNSUBMITTED"
    assert row["affected_metrics"] == ["cost", "profit", "margin"]
    assert {item["code"] for item in row["reasons"]} == {"report:unsubmitted", "detail:unavailable"}


@pytest.mark.django_db
def test_explanation_scope_pagination_and_counts_match_summary(setup):
    pm, _, other, _, pmo, project, foreign = setup
    for actor, selected in [(pm, project), (other, foreign)]:
        saved = services.create_operating_report(actor, payload(selected))
        OperatingWeeklyReport.objects.filter(pk=saved["id"]).update(
            calculation_status="FAILED", result={}, error_code="test_failure"
        )
    start = OperatingWeeklyReport.objects.get(project=project).week_start
    query = dict(kind="week", selected_date=start)
    summary = services.operating_summary(pm, **query)
    result = services.operating_explanations(pm, **query, category="incomplete", limit=1)
    assert result["matching_project_count"] == summary["incomplete_project_count"] == 1
    assert result["total"] == 1
    assert result["items"][0]["project_id"] == project.pk
    assert result["items"][0]["report_status"] == "SUBMITTED"
    assert result["items"][0]["calculation_state"] == "failed"
    assert services.operating_explanations(pm, **query, offset=1)["items"] == []
    assert services.operating_explanations(pmo, **query)["total"] == 2
    from tests.test_operating_weekly_reports import http_client

    response = http_client(pm).get(
        "/api/v1/annotation-projects/operations/explanations",
        {"kind": "week", "selected_date": start.isoformat()},
    )
    assert response.status_code == 200, response.content
    assert response.json()["items"][0]["project_code"] == project.project_code
    with pytest.raises(HttpError) as denied:
        services.operating_explanations(pm, **query, project_ids=str(foreign.pk))
    assert denied.value.status_code == 403
    with pytest.raises(HttpError):
        services.operating_explanations(pm, **query, limit=101)


def test_pending_calculation_does_not_present_old_operand_errors_as_current():
    from modules.annotation.use_cases.operations.explanations import explain_report

    report = SimpleNamespace(
        pk=5,
        week_start=date(2026, 10, 23),
        result={
            "calculation_detail": {"issues": [{"code": "unknown:external_person_type"}]},
        },
    )
    entry = {
        "confirmed": True,
        "calculation_state": "pending",
        "issues": ["unknown:external_person_type", "calculation:pending"],
        "value_complete": False,
        "cost_complete": False,
        "profit_complete": False,
    }
    assert [row["code"] for row in explain_report(report, entry)["reasons"]] == [
        "calculation:pending"
    ]


@pytest.mark.django_db
def test_unsubmitted_source_preview_identifies_person_and_never_creates_report(setup):
    from modules.annotation.models import (
        ProjectOutputConfiguration,
        ProjectOutputFact,
        ProjectOutputSyncJob,
    )

    pm, _, _, _, _, project, _ = setup
    day = date(2026, 10, 28)
    ProjectOutputConfiguration.objects.create(
        project=project, updated_by=pm, logical_source_id="explanation", source_status="CONFIGURED"
    )
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=pm,
        status="PARTIAL",
        date_from=day,
        date_to=day,
        source_version=1,
        logical_source_id="explanation",
    )
    fact = ProjectOutputFact.objects.create(
        project=project,
        last_job=job,
        source_version=1,
        logical_source_id="explanation",
        source_record_key="row1",
        business_key="row1",
        person_key="external-1",
        employee_no="E002",
        person_name="合成人员",
        person_type="外部",
        work_type="标注",
        work_date=day,
        attendance_hours="4",
        normalized_fields={"外部人员类型": "外部"},
    )
    query = dict(kind="week", selected_date=day)
    summary = services.operating_summary(pm, **query)
    result = services.operating_explanations(pm, **query, category="unconfirmed")
    assert result["total"] == summary["unconfirmed_week_count"] == 1
    assert result["matching_project_count"] == summary["unconfirmed_project_count"] == 1
    item = result["items"][0]
    assert item["report_id"] is None
    assert any(
        record["id"] == fact.pk and record["employee_no"] == "E002"
        for reason in item["reasons"]
        for record in reason["records"]
    )
    assert not OperatingWeeklyReport.objects.exists()
    from django.contrib.auth.models import Permission

    pm.user_permissions.remove(
        Permission.objects.get(content_type__app_label="annotation", codename="change_project")
    )
    restricted = services.operating_explanations(pm, **query, category="unconfirmed")["items"][0]
    assert restricted["can_view_output"] is False
    assert not any(reason["records"] for reason in restricted["reasons"])
    assert not any(reason["can_view_job"] for reason in restricted["reasons"])
