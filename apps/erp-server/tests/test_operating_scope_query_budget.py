"""Read projections batch eligibility without weakening pagination or permissions."""

from datetime import UTC, date, datetime, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests.test_operating_weekly_reports import add_actual_week_source
from tests.test_operating_weekly_reports import setup as weekly_setup

from modules.annotation import services
from modules.annotation.models import (
    OperatingWeeklyReport,
    Project,
    ProjectOutputConfiguration,
    ProjectWorkItem,
)
from modules.annotation.use_cases.operations.work_items import operating_issues

setup = weekly_setup
pytestmark = pytest.mark.django_db
WEEK = date(2026, 10, 23)


@pytest.fixture(autouse=True)
def fixed_now(monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 10, 30, 4, tzinfo=UTC))


def saved_report(actor, project, week):
    return OperatingWeeklyReport.objects.create(
        project=project,
        week_start=week,
        created_by=actor,
        first_submitted_at=timezone.now(),
        idempotency_key=f"scope-budget:{project.pk}:{week}",
        request_digest="scope-budget",
    )


def work_item(actor, project, week):
    add_actual_week_source(actor, project, day=week)
    return ProjectWorkItem.objects.create(
        project=project,
        assignee=project.pm,
        kind="OPERATING_RECONCILE",
        title="核对历史周经营数据",
        source_key=f"scope-budget:{project.pk}:{week}",
        evidence={"week_start": week.isoformat()},
    )


def history_reads(queries):
    return sum('FROM "project_status_history"' in item["sql"] for item in queries)


def test_report_list_scope_queries_stay_bounded_as_page_grows(setup):
    pm, _, other, _, _, project, foreign = setup
    saved_report(other, foreign, WEEK)
    first_report = saved_report(pm, project, WEEK)
    with CaptureQueriesContext(connection) as single_queries:
        first = services.operating_report_page(pm)
    assert [row["id"] for row in first["items"]] == [first_report.pk]

    for index in range(1, 5):
        saved_report(pm, project, WEEK - timedelta(weeks=index))
    with CaptureQueriesContext(connection) as page_queries:
        page = services.operating_report_page(pm)
    assert page["total"] == len(page["items"]) == 5
    assert {row["project_id"] for row in page["items"]} == {project.pk}
    for row in page["items"]:
        assert row["can_edit"] is True
        assert row["can_comment"] is False
        assert "已提交周报" in row["inclusion_reasons"]
        assert {issue["code"] for issue in row["scope_issues"]} == {"status_time_unknown"}
    paged = services.operating_report_page(pm, offset=2, limit=2)
    assert paged["total"] == 5
    assert [row["week_start"] for row in paged["items"]] == [
        WEEK - timedelta(weeks=2),
        WEEK - timedelta(weeks=3),
    ]
    print(f"report page SQL: {len(single_queries)} -> {len(page_queries)}")
    assert len(page_queries) <= len(single_queries) + 1
    assert history_reads(page_queries) == 1


def test_issue_list_scope_queries_stay_bounded_as_page_grows(setup):
    pm, _, other, _, _, project, foreign = setup
    work_item(other, foreign, WEEK)
    first_item = work_item(pm, project, WEEK)
    with CaptureQueriesContext(connection) as single_queries:
        first = operating_issues(pm)
    assert [row["id"] for row in first["items"]] == [first_item.pk]

    for index in range(1, 5):
        work_item(pm, project, WEEK - timedelta(weeks=index))
    with CaptureQueriesContext(connection) as page_queries:
        page = operating_issues(pm)
    assert page["count"] == len(page["items"]) == 5
    assert {row["project_id"] for row in page["items"]} == {project.pk}
    for row in page["items"]:
        assert row["can_create"] is True
        assert {issue["code"] for issue in row["issues"]} == {
            "HISTORICAL_UNSUBMITTED",
            "status_time_unknown",
        }
        assert row["target_url"] == (f"/workbench/projects/{project.pk}/weeks/{row['week_start']}")
    assert [row["id"] for row in operating_issues(pm, offset=2, limit=2)["items"]] == [
        row["id"] for row in page["items"][2:4]
    ]
    print(f"issue page SQL: {len(single_queries)} -> {len(page_queries)}")
    assert len(page_queries) <= len(single_queries) + 1
    assert history_reads(page_queries) == 1


@pytest.mark.parametrize("has_facts", [False, True], ids=["unverified", "unsubmitted"])
def test_explanations_reuse_eligibility_without_per_item_scope_queries(setup, has_facts):
    pm, person, _, _, _, project, _ = setup
    projects = [project]
    for index in range(1, 5):
        projects.append(
            Project.objects.create(
                project_code=f"SCOPE-{index}",
                project_name=f"范围项目{index}",
                customer=project.customer,
                pm=person,
                status="OPERATING",
                is_legacy=False,
                project_origin="HISTORICAL_IMPORT",
            )
        )
    week = date(2026, 10, 30)
    for selected in projects:
        if has_facts:
            add_actual_week_source(pm, selected, day=week)
        else:
            ProjectOutputConfiguration.objects.create(
                project=selected,
                updated_by=pm,
                logical_source_id=f"unverified-{selected.pk}",
                source_status="CONFIGURED",
            )
    query = {"kind": "week", "selected_date": week}
    with CaptureQueriesContext(connection) as single_queries:
        first = services.operating_explanations(pm, **query, limit=1)
    with CaptureQueriesContext(connection) as page_queries:
        page = services.operating_explanations(pm, **query, limit=5)
    assert first["total"] == page["total"] == len(page["items"]) == 5
    assert first["items"] == page["items"][:1]
    assert [row["project_id"] for row in page["items"]] == [row.pk for row in projects]
    for row in page["items"]:
        assert row["can_create"] is has_facts
        codes = {reason["code"] for reason in row["reasons"]}
        if has_facts:
            assert row["report_status"] == "UNSUBMITTED"
            assert "report:unsubmitted" in codes
        else:
            assert row["report_status"] == "RECONCILIATION_REQUIRED"
            assert "source_state_unverified" in codes
            assert "report:unsubmitted" not in codes
    print(f"explanation page SQL: {len(single_queries)} -> {len(page_queries)}")
    assert history_reads(single_queries) == history_reads(page_queries) == 1
    if not has_facts:
        assert len(page_queries) <= len(single_queries) + 1
