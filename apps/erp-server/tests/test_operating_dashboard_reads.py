"""Real reads must scale by source batches and preserve every preview result."""

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from granular_helpers import create_ready_actor
from modules.annotation.models import (
    Customer,
    OperatingCustomerMonthDays,
    OperatingWeeklyReport,
    Project,
    ProjectOutputConfiguration,
    ProjectOutputError,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    ProjectQuote,
    ProjectTrial,
    ProjectTrialResultRevision,
)
from modules.annotation.use_cases.operations import dashboard
from modules.annotation.use_cases.operations.periods import DateRange
from modules.annotation.use_cases.operations.sources import calculate_report
from modules.organization.models import CompanyCalendarDay, Organization
from modules.payroll.models import PositionCostVersion

pytestmark = pytest.mark.django_db
TODAY = date(2026, 10, 30)
WEEKS = (date(2026, 10, 23), TODAY)


@pytest.fixture
def portfolio(settings, monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 10, 30, 6, tzinfo=UTC))
    actor, person = create_ready_actor(settings, suffix="dashboard-reads")
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    person.person_type = "INTERNAL"
    person.save(update_fields=["person_type"])
    customer = Customer.objects.create(customer_code="READ", customer_name="Read customer")
    company = Organization.objects.create(
        organization_code="READ", organization_name="Read company", organization_type="COMPANY"
    )
    person.company = company
    person.save(update_fields=["company"])
    person.position.company = company
    person.position.save(update_fields=["company"])
    PositionCostVersion.objects.create(
        position=person.position,
        position_name=person.position.position_name,
        effective_month=date(2026, 10, 1),
        daily_cost=Decimal("200"),
    )
    for week in WEEKS:
        for offset in range(7):
            CompanyCalendarDay.objects.create(
                company=company,
                day=week + timedelta(days=offset),
                is_working_day=offset < 5,
                updated_by=actor,
            )
    projects = []
    for index in range(5):
        project = Project.objects.create(
            project_code=f"READ-{index}",
            project_name=f"Read project {index}",
            status="OPERATING",
            customer=customer,
            pm=person,
            is_legacy=False,
            project_origin="HISTORICAL_IMPORT",
        )
        projects.append(project)
        config = ProjectOutputConfiguration.objects.create(
            project=project,
            logical_source_id=f"read-source-{index}",
            source_status="CONFIGURED",
            updated_by=actor,
        )
        trial = ProjectTrial.objects.create(project=project)
        revision = ProjectTrialResultRevision.objects.create(
            trial=trial, revision=1, result="SUCCESS", recorded_by=actor, recorded_at=timezone.now()
        )
        ProjectQuote.objects.create(
            project=project,
            is_legacy=False,
            status="SUCCEEDED",
            round=1,
            pricing_method="包时",
            unit_price=Decimal("10.60"),
            created_by=actor,
            submitted_by=actor,
            submitted_at=timezone.now(),
            trial_result_revision=revision,
        )
        for week in WEEKS:
            job = ProjectOutputSyncJob.objects.create(
                project=project,
                actor=actor,
                date_from=week,
                date_to=week + timedelta(days=6),
                logical_source_id=config.logical_source_id,
                source_version=config.version,
                status="SUCCEEDED",
            )
            ProjectOutputFact.objects.create(
                project=project,
                last_job=job,
                logical_source_id=config.logical_source_id,
                source_version=config.version,
                source_record_key=str(week),
                business_key=str(week),
                person_key=str(person.pk),
                person=person,
                person_name=person.name,
                person_type="INTERNAL",
                work_date=week,
                work_type="标注",
                attendance_hours=8,
                settlement_hours=8,
            )
    return actor, projects


def test_source_batch_reads_only_requested_project_week_pairs(portfolio):
    from modules.annotation.use_cases.operations.december_previews import unsubmitted_report
    from modules.annotation.use_cases.operations.source_reads import ReportSourceReads

    _, projects = portfolio
    reports = [
        unsubmitted_report(project, week) for project, week in zip(projects[:2], WEEKS, strict=True)
    ]
    reads = ReportSourceReads(reports)
    assert {(row.project_id, row.work_date) for facts in reads.facts.values() for row in facts} == {
        (projects[0].pk, WEEKS[0]),
        (projects[1].pk, WEEKS[1]),
    }
    for report in reports:
        assert calculate_report(report, source_reads=reads) == calculate_report(report)


def test_summary_reuses_project_weeks_across_all_four_windows(portfolio, monkeypatch):
    # Repeated calculation across windows is the regression; instrument real work.
    actor, projects = portfolio
    calculated = Counter()

    def counted(report, **kwargs):
        calculated[report.project_id, report.week_start] += 1
        return calculate_report(report, **kwargs)

    monkeypatch.setattr(dashboard, "calculate_report", counted)
    with CaptureQueriesContext(connection) as queries:
        result = dashboard.summary(actor, selected_date=TODAY)
    assert result["project_count"] == 5
    assert result["unconfirmed_week_count"] == 5
    assert result["totals"]["value"]["value"] == "400"
    assert result["totals"]["cost"]["value"] == "1000"
    assert result["totals"]["profit"]["value"] == "-600"
    assert result["quick"]["day"]["value"]["value"] == "400"
    assert result["quick"]["week"]["cost"]["value"] == "1000"
    assert result["quick"]["month"]["value"]["value"] == "800"
    assert result["quick"]["month"]["cost"]["value"] == "2000"
    assert calculated == Counter({(p.pk, week): 1 for p in projects for week in WEEKS})
    assert len(queries) <= 50


@pytest.mark.parametrize("granularity", ["day", "week", "month"])
@pytest.mark.parametrize(
    "selection",
    [
        {"kind": "week", "selected_date": TODAY},
        {"kind": "week", "selected_date": WEEKS[0]},
        {"kind": "day", "selected_date": TODAY},
        {"kind": "month", "selected_date": TODAY},
        {"kind": "custom", "selected_date": WEEKS[0], "custom_end": TODAY},
    ],
)
def test_dashboard_read_preserves_each_independent_panel(portfolio, granularity, selection):
    actor, projects = portfolio
    # The trend follows the top-level PM/project selection unless narrowed further.
    common = {**selection, "project_ids": str(projects[0].pk)}
    expected = {
        "summary": dashboard.summary(actor, **common),
        "periods": dashboard.comparison_periods(actor, **common),
        "trend": dashboard.trend(actor, **common, granularity=granularity),
        "comparison": dashboard.comparison(actor, **common, mode="negative"),
        "margin_comparison": dashboard.comparison(
            actor, **common, mode="custom", selected_project_ids=str(projects[0].pk)
        ),
    }
    actual = dashboard.dashboard_read(
        actor,
        **common,
        granularity=granularity,
        mode="negative",
        margin_mode="custom",
        margin_selected_project_ids=str(projects[0].pk),
    )
    assert actual == expected


def test_only_full_week_preview_builds_calculation_detail(portfolio, monkeypatch):
    from modules.annotation.services import operating_week_preview
    from modules.annotation.use_cases.operations import calculation_detail

    actor, projects = portfolio
    project = projects[0]
    preview = operating_week_preview(actor, project.pk, TODAY)
    rows = preview["calculation_detail"]["rows"]
    assert [(row["date"], row["cost"]) for row in rows] == [(TODAY.isoformat(), "200")]

    def unexpected_detail(*args, **kwargs):
        pytest.fail("Dashboard previews must not build weekly report calculation details")

    monkeypatch.setattr(calculation_detail, "build_calculation_detail", unexpected_detail)
    data = dashboard.dashboard_read(actor, selected_date=TODAY, project_ids=str(project.pk))
    assert data["summary"]["totals"]["cost"]["value"] == preview["total_cost"] == "200"


@pytest.mark.parametrize("issue_project,issue_day", [(1, WEEKS[0]), (0, TODAY), (0, WEEKS[0])])
def test_dashboard_read_keeps_source_issue_counts_in_panel_scope(
    portfolio, monkeypatch, issue_project, issue_day
):
    actor, projects = portfolio
    project = projects[issue_project]
    ProjectOutputFact.objects.filter(project=project, work_date=issue_day).delete()
    ProjectOutputSyncJob.objects.filter(project=project, date_from=issue_day).update(
        status="FAILED"
    )
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 11, 4, 6, tzinfo=UTC))
    args = {"selected_date": WEEKS[0], "project_ids": str(projects[0].pk)}
    expected_summary = dashboard.summary(actor, **args)
    expected_periods = dashboard.comparison_periods(actor, **args)
    actual = dashboard.dashboard_read(actor, **args)
    assert actual["summary"] == expected_summary
    assert actual["periods"] == expected_periods


def test_dashboard_read_calculates_each_project_week_once_with_bounded_queries(
    portfolio,
    monkeypatch,
):
    actor, projects = portfolio
    calculated = Counter()

    def counted(report, **kwargs):
        calculated[report.project_id, report.week_start] += 1
        return calculate_report(report, **kwargs)

    monkeypatch.setattr(dashboard, "calculate_report", counted)
    with CaptureQueriesContext(connection) as queries:
        result = dashboard.dashboard_read(actor, selected_date=TODAY)
    assert result["summary"]["totals"]["cost"]["value"] == "1000"
    assert result["trend"]["project_ids"] == [project.pk for project in projects]
    assert result["comparison"] == result["margin_comparison"]
    assert calculated == Counter({(p.pk, week): 1 for p in projects for week in WEEKS})
    assert len(queries) <= 55
    assert not any(
        'FROM "project_output_error"' in q["sql"] and '"diagnostic_detail"' in q["sql"]
        for q in queries
    )
    assert not any(q["sql"].lstrip().startswith(("INSERT", "UPDATE", "DELETE")) for q in queries)


def test_scope_refresh_calculates_only_project_weeks_in_top_scope(portfolio, monkeypatch):
    actor, projects = portfolio
    calculated = set()

    def counted(report, **kwargs):
        calculated.add(report.project_id)
        return calculate_report(report, **kwargs)

    monkeypatch.setattr(dashboard, "calculate_report", counted)
    result = dashboard.dashboard_read(
        actor, selected_date=TODAY, project_ids=str(projects[0].pk), include_trend=False
    )
    assert result["trend"] is None
    assert result["summary"]["totals"]["cost"]["value"] == "200"
    assert calculated == {projects[0].pk}


def test_dashboard_read_refreshes_sources_and_rejects_revoked_project(portfolio):
    from ninja.errors import HttpError

    actor, projects = portfolio
    args = {"selected_date": TODAY, "project_ids": str(projects[0].pk)}
    first = dashboard.dashboard_read(actor, **args)
    assert first["summary"]["totals"]["cost"]["value"] == "200"
    ProjectOutputFact.objects.filter(project=projects[0], work_date=TODAY).update(
        attendance_hours=4
    )
    assert dashboard.dashboard_read(actor, **args)["summary"]["totals"]["cost"]["value"] == "100"
    actor.is_superuser = False
    actor.save(update_fields=["is_superuser"])
    with pytest.raises(HttpError) as denied:
        dashboard.dashboard_read(actor, **args)
    assert denied.value.status_code == 403


@pytest.mark.parametrize(
    "field",
    ["project_ids", "trend_project_ids", "selected_project_ids", "margin_selected_project_ids"],
)
def test_dashboard_read_checks_every_panel_scope_before_calculation(portfolio, field):
    from ninja.errors import HttpError

    actor, _ = portfolio
    with pytest.raises(HttpError) as denied:
        dashboard.dashboard_read(actor, mode="custom", margin_mode="custom", **{field: "999999"})
    assert denied.value.status_code == 403


def test_dashboard_read_trend_follows_top_pm_and_rejects_out_of_scope_selection(portfolio):
    from ninja.errors import HttpError

    from modules.hr.models import Person

    actor, projects = portfolio
    other_pm = Person.objects.create(employee_no="PM-TREND-2", name="趋势经理乙")
    projects[1].pm = other_pm
    projects[1].save(update_fields=["pm"])

    scoped = dashboard.dashboard_read(actor, selected_date=TODAY, pm_id=other_pm.pk)
    expected_trend = dashboard.trend(actor, kind="week", selected_date=TODAY, pm_id=other_pm.pk)
    assert scoped["trend"] == expected_trend
    assert scoped["trend"]["project_ids"] == [projects[1].pk]
    today_point = next(p for p in scoped["trend"]["points"] if p["start"] == TODAY)
    assert today_point["metrics"]["cost"]["value"] == "200"

    subset = dashboard.dashboard_read(
        actor, selected_date=TODAY, pm_id=other_pm.pk, trend_project_ids=str(projects[1].pk)
    )
    assert subset["trend"] == expected_trend

    with pytest.raises(HttpError) as rejected:
        dashboard.dashboard_read(
            actor, selected_date=TODAY, pm_id=other_pm.pk, trend_project_ids=str(projects[0].pk)
        )
    assert rejected.value.status_code == 422


@pytest.mark.parametrize("status", ["SUCCEEDED", "PENDING", "FAILED"])
@pytest.mark.parametrize("selected_date", [TODAY, WEEKS[0]])
def test_dashboard_read_preserves_saved_and_incomplete_results(portfolio, status, selected_date):
    actor, projects = portfolio
    report = OperatingWeeklyReport.objects.create(
        project=projects[0],
        week_start=selected_date,
        first_submitted_at=timezone.now(),
        checked_quantity="0",
        subsidy="0",
        extra_cost="0",
        created_by=actor,
        idempotency_key="dashboard-saved",
        request_digest="dashboard-saved",
    )
    report.result = calculate_report(report)
    report.calculation_status = status
    report.calculation_version = report.desired_version
    report.save()
    args = {"selected_date": selected_date, "project_ids": str(projects[0].pk)}
    result = dashboard.dashboard_read(
        actor, **args, trend_project_ids=str(projects[0].pk), mode="custom", margin_mode="custom"
    )
    assert result["summary"] == dashboard.summary(actor, **args)
    assert result["trend"] == dashboard.trend(actor, kind="week", **args)
    assert result["comparison"] == dashboard.comparison(actor, **args, mode="custom")
    assert result["periods"] == dashboard.comparison_periods(actor, **args)
    complete = status == "SUCCEEDED" or status == "FAILED" and selected_date != TODAY
    expected = "0" if complete else None
    metric = result["summary"]["totals"]["value"]
    assert metric["value"] == expected
    assert metric["subtotal"] == (None if status == "PENDING" else "0")
    assert result["comparison"]["items"][0]["value"] == expected
    if status == "PENDING":
        assert result["summary"]["incomplete_project_count"] == 1


def test_dashboard_read_http_contract_and_fresh_login_revocation(portfolio, client):
    from modules.iam.models import FeishuIdentity, LoginGrant

    actor, projects = portfolio
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    path = "/api/v1/annotation-projects/operations/dashboard/read"
    query = {
        "selected_date": TODAY.isoformat(),
        "project_ids": str(projects[0].pk),
        "trend_project_ids": "",
        "granularity": "week",
        "mode": "negative",
        "margin_mode": "custom",
        "margin_selected_project_ids": str(projects[0].pk),
    }
    response = client.get(path, query)
    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"]["totals"]["cost"]["value"] == "200"
    assert payload["trend"]["project_ids"] == []
    assert payload["comparison"]["mode"] == "negative"
    assert payload["margin_comparison"]["project_ids"] == [projects[0].pk]
    LoginGrant.objects.filter(user=actor).update(is_active=False)
    assert client.get(path, query).status_code in {401, 403}


@pytest.mark.parametrize("consumer", ["summary", "trend", "comparison", "comparison_periods"])
def test_source_read_queries_do_not_grow_per_project(portfolio, consumer):
    # Adding projects with the same position/week must add rows, not source queries.
    actor, projects = portfolio
    counts = []
    for chosen in (projects[:1], projects):
        with CaptureQueriesContext(connection) as queries:
            result = getattr(dashboard, consumer)(
                actor,
                kind="week",
                selected_date=WEEKS[0],
                project_ids=",".join(str(p.pk) for p in chosen),
            )
        assert result
        counts.append(len(queries))
    assert counts[1] - counts[0] <= 2, counts
    assert counts[1] <= 55, counts


def test_batched_previews_keep_full_standalone_calculation_and_lineage(portfolio):
    # Wrong per-project/per-week slicing changes amounts, exact fractions or lineage.
    _, projects = portfolio
    reports = dashboard._period_reports(projects, DateRange(WEEKS[0], TODAY))
    assert len(reports) == 10
    for report in reports:
        assert report.result == calculate_report(report)
        assert report.result["output_value"] == "80"
        assert report.result["total_cost"] == "200"
        assert report.result["details"]["value"]["exact"] == ["80", "1"]


def test_next_summary_reads_changed_source_using_same_actor(portfolio):
    # A source context accidentally retained on actor/process would return old amounts.
    actor, projects = portfolio
    args = {"selected_date": TODAY, "project_ids": str(projects[0].pk)}
    assert dashboard.summary(actor, **args)["totals"]["cost"]["value"] == "200"
    ProjectOutputFact.objects.filter(project=projects[0], work_date=TODAY).update(
        attendance_hours=4
    )
    assert dashboard.summary(actor, **args)["totals"]["cost"]["value"] == "100"


@pytest.mark.parametrize("state", ["UNKNOWN", "FAILED", "PARTIAL"])
def test_empty_source_reconciliation_is_excluded_but_explained(portfolio, state):
    actor, projects = portfolio
    project = projects[0]
    ProjectOutputFact.objects.filter(project=project).delete()
    ProjectOutputSyncJob.objects.filter(project=project).delete()
    if state != "UNKNOWN":
        config = ProjectOutputConfiguration.objects.get(project=project)
        job = ProjectOutputSyncJob.objects.create(
            project=project,
            actor=actor,
            date_from=TODAY,
            date_to=TODAY,
            source_version=config.version,
            logical_source_id=config.logical_source_id,
            status=state,
            error_count=int(state == "PARTIAL"),
        )
        if state == "PARTIAL":
            ProjectOutputError.objects.create(
                job=job, row_index=1, code="invalid_date", raw_fields={"日期": "unreadable"}
            )
    report = dashboard._period_reports([project], DateRange(TODAY, TODAY))[0]
    assert report.result == calculate_report(report)
    result = dashboard.summary(actor, selected_date=TODAY, project_ids=str(project.pk))
    assert result["project_count"] == 0
    assert result["unconfirmed_week_count"] == 0
    assert result["source_issue_project_count"] == 1
    assert result["totals"]["cost"]["value"] == "0"
    assert result["totals"]["cost"]["missing_project_count"] == 0
    assert "calculation:pending" not in result["issues"]
    assert (
        "source_state_unverified" if state == "UNKNOWN" else "incomplete:latest_output_sync"
    ) in dashboard._entry(report, DateRange(TODAY, TODAY))["issues"]


@pytest.mark.parametrize("error_day,complete", [("2026-10-30", False), ("2026-10-31", True)])
def test_partial_job_errors_keep_date_local_cutoff_semantics(portfolio, error_day, complete):
    _, projects = portfolio
    project = projects[0]
    job = ProjectOutputSyncJob.objects.get(project=project, date_from=TODAY)
    job.status, job.error_count = "PARTIAL", 1
    job.save(update_fields=["status", "error_count"])
    ProjectOutputError.objects.create(
        job=job, row_index=1, code="invalid_value", raw_fields={"日期": error_day}
    )
    report = dashboard._period_reports([project], DateRange(TODAY, TODAY))[0]
    assert report.result == calculate_report(report)
    assert report.result["cost_complete"] is complete
    assert report.result["total_cost"] == ("200" if complete else None)
    assert report.result["source_snapshot"]["cutoff"] == "2026-10-30"


@pytest.mark.parametrize("status", ["SUCCEEDED", "FAILED", "PENDING"])
def test_saved_reports_keep_manual_zero_and_calculation_state(portfolio, status, monkeypatch):
    actor, projects = portfolio
    project = projects[0]
    saved = OperatingWeeklyReport.objects.create(
        project=project,
        week_start=TODAY,
        first_submitted_at=timezone.now(),
        checked_quantity="0",
        subsidy="0",
        extra_cost="0",
        created_by=actor,
        idempotency_key="read-saved-zero",
        request_digest="read-saved-zero",
    )
    saved.result = calculate_report(saved)
    saved.calculation_status, saved.calculation_version = status, saved.desired_version
    saved.save()
    result = dashboard.summary(actor, selected_date=TODAY, project_ids=str(project.pk))
    assert result["unconfirmed_week_count"] == 0
    assert result["totals"]["value"]["confirmed"] is True
    assert result["totals"]["value"]["value"] == ("0" if status == "SUCCEEDED" else None)
    assert result["totals"]["value"]["subtotal"] == (None if status == "PENDING" else "0")
    assert bool(result["totals"]["value"].get("stale_ranges")) == (status == "FAILED")
    saved.refresh_from_db()
    assert saved.checked_quantity == "0"
    assert saved.calculation_status == status
    if status != "SUCCEEDED":
        assert "calculation:" + status.lower() in result["issues"]
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 11, 4, 6, tzinfo=UTC))
    comparison = dashboard.comparison_periods(
        actor, selected_date=date(2026, 11, 4), project_ids=str(project.pk)
    )
    if status != "SUCCEEDED":
        expected = "failed" if status == "FAILED" else "calculating"
        assert all(metric["status"] == expected for metric in comparison["metrics"].values())


def test_next_read_rechecks_actor_disabled_and_project_scope(portfolio):
    from ninja.errors import HttpError

    from modules.iam.models import User

    actor, projects = portfolio
    assert dashboard.summary(actor, selected_date=TODAY)["project_count"] == 5
    actor.is_superuser = False
    actor.save(update_fields=["is_superuser"])
    assert dashboard.summary(actor, selected_date=TODAY)["project_count"] == 0
    User.objects.filter(pk=actor.pk).update(is_active=False)
    with pytest.raises(HttpError) as denied:
        dashboard.summary(actor, selected_date=TODAY, project_ids=str(projects[0].pk))
    assert denied.value.status_code == 403


def test_unsubmitted_page_reuses_source_and_scope_reads(portfolio):
    from modules.annotation.use_cases.operations.unsubmitted import operating_unsubmitted

    actor, _ = portfolio
    counts = []
    for size in (1, 5):
        with CaptureQueriesContext(connection) as queries:
            result = operating_unsubmitted(actor, limit=size)
        assert result["total"] == 5
        assert len(result["items"]) == size
        assert all(row["total_cost"] == "200" for row in result["items"])
        counts.append(len(queries))
    assert counts[1] - counts[0] <= 2, counts


@pytest.mark.parametrize("saved", [False, True])
def test_project_costs_reuse_sources_for_all_weeks_before_paging(portfolio, saved):
    from modules.annotation.use_cases.operations.project_costs import project_cost_profit

    actor, projects = portfolio
    project = projects[0]
    if saved:
        for week in WEEKS:
            report = OperatingWeeklyReport.objects.create(
                project=project,
                week_start=week,
                first_submitted_at=timezone.now(),
                checked_quantity="",
                subsidy="0",
                extra_cost="0",
                created_by=actor,
                idempotency_key=str(week),
                request_digest=str(week),
            )
            report.result = calculate_report(report)
            report.calculation_status, report.calculation_version = (
                "SUCCEEDED",
                report.desired_version,
            )
            report.save()
    counts = []
    for end, cost, row_count in ((date(2026, 10, 29), "200", 1), (TODAY, "400", 2)):
        with CaptureQueriesContext(connection) as queries:
            result = project_cost_profit(
                actor, project.pk, date_from=WEEKS[0], date_to=end, limit=1
            )
        assert result["totals"]["cost"]["value"] == cost
        assert result["components"]["internal_cost"]["value"] == cost
        assert result["row_count"] == row_count
        assert len(result["rows"]) == 1
        counts.append(len(queries))
    assert counts[1] - counts[0] <= 2, counts


def test_source_batch_uses_captured_binding_when_configuration_changes_mid_read(portfolio):
    _, projects = portfolio
    project = projects[0]
    period = DateRange(TODAY, TODAY)
    expected = dashboard._period_reports([project], period)[0].result
    changed = False

    def rebind_before_quote(execute, sql, params, many, context):
        nonlocal changed
        if not changed and sql.lstrip().startswith("SELECT") and 'FROM "project_quote"' in sql:
            changed = True
            ProjectOutputConfiguration.objects.filter(project=project).update(
                logical_source_id="replacement-source", version=2
            )
        return execute(sql, params, many, context)

    with connection.execute_wrapper(rebind_before_quote):
        result = dashboard._period_reports([project], period)[0].result
    assert changed
    assert result == expected


def test_saved_monthly_sources_keep_shanghai_submission_month_and_stale_fingerprint(portfolio):
    from modules.annotation.use_cases.operations.project_costs import project_cost_profit

    actor, projects = portfolio
    project = projects[0]
    ProjectQuote.objects.filter(project=project).update(pricing_method="包月", unit_price=1000)
    for month, days in ((date(2026, 9, 1), 20), (date(2026, 10, 1), 16)):
        OperatingCustomerMonthDays.objects.create(
            project=project, month=month, required_days=days, updated_by=actor
        )
    report = OperatingWeeklyReport.objects.create(
        project=project,
        week_start=WEEKS[0],
        first_submitted_at=datetime(2026, 9, 30, 16, 30, tzinfo=UTC),
        checked_quantity="",
        subsidy="0",
        extra_cost="0",
        created_by=actor,
        idempotency_key="monthly-shanghai",
        request_digest="monthly-shanghai",
    )
    report.result = calculate_report(report)
    report.calculation_status = "SUCCEEDED"
    report.calculation_version = report.desired_version
    report.save()
    args = {"date_from": WEEKS[0], "date_to": date(2026, 10, 29)}
    result = project_cost_profit(actor, project.pk, **args)
    assert result["totals"]["value"]["value"] == "62.5"
    assert result["totals"]["cost"]["value"] == "200"
    OperatingCustomerMonthDays.objects.filter(project=project, month=date(2026, 10, 1)).update(
        required_days=20, version=2
    )
    result = project_cost_profit(actor, project.pk, **args)
    assert result["totals"]["value"]["value"] is None
    assert "calculation:pending" in {issue["code"] for issue in result["issues"]}


def test_batched_previews_keep_nonterminating_exact_fractions(portfolio):
    _, projects = portfolio
    ProjectQuote.objects.filter(project=projects[0]).update(unit_price=1)
    reports = dashboard._period_reports(projects[:1], DateRange(WEEKS[0], TODAY))
    for report in reports:
        assert report.result == calculate_report(report)
        assert report.result["details"]["value"]["exact"] == ["400", "53"]
        assert report.result["details"]["profit"]["exact"] == ["-10200", "53"]


def test_one_week_uses_distinct_position_cost_versions_across_month_boundary(
    portfolio, monkeypatch
):
    _, projects = portfolio
    project = projects[0]
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 11, 2, 6, tzinfo=UTC))
    PositionCostVersion.objects.create(
        position=project.pm.position,
        position_name=project.pm.position.position_name,
        effective_month=date(2026, 11, 1),
        daily_cost=400,
    )
    fact = ProjectOutputFact.objects.get(project=project, work_date=TODAY)
    fact.pk = None
    fact.source_record_key = fact.business_key = "next-month"
    fact.work_date = date(2026, 11, 1)
    fact.save()
    report = dashboard._period_reports([project], DateRange(TODAY, date(2026, 11, 5)))[0]
    assert report.result == calculate_report(report)
    assert report.result["total_cost"] == "600"
    assert report.result["daily"][0]["cost"] == "200"
    assert report.result["daily"][2]["cost"] == "400"


@pytest.mark.parametrize("next_day_source", ["fact", "row_failure", "unread_job"])
def test_midnight_read_keeps_loaded_cutoff_and_next_request_reads_new_day(
    portfolio, monkeypatch, next_day_source
):
    actor, projects = portfolio
    project = projects[0]
    next_day = date(2026, 10, 31)
    if next_day_source == "fact":
        fact = ProjectOutputFact.objects.get(project=project, work_date=TODAY)
        fact.pk = None
        fact.source_record_key = fact.business_key = "midnight-next-day"
        fact.work_date = next_day
        fact.save()
    else:
        # A row failure read the source and blocks the day; a whole-read failure
        # read nothing, so the week's earlier import stays in effect (2.15.0 §8).
        config = ProjectOutputConfiguration.objects.get(project=project)
        ProjectOutputSyncJob.objects.create(
            project=project,
            actor=actor,
            date_from=next_day,
            date_to=next_day,
            logical_source_id=config.logical_source_id,
            source_version=config.version,
            status="FAILED",
            error_code="row_errors" if next_day_source == "row_failure" else "feishu_unavailable",
        )
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 10, 30, 15, 59, 59, tzinfo=UTC))
    crossed_midnight = False

    def cross_midnight_after_source_date(execute, sql, params, many, context):
        nonlocal crossed_midnight
        if (
            not crossed_midnight
            and sql.lstrip().startswith("SELECT")
            and 'FROM "project_quote"' in sql
        ):
            crossed_midnight = True
            monkeypatch.setattr(
                timezone, "now", lambda: datetime(2026, 10, 30, 16, 0, 1, tzinfo=UTC)
            )
        return execute(sql, params, many, context)

    period = DateRange(TODAY, date(2026, 11, 5))
    with connection.execute_wrapper(cross_midnight_after_source_date):
        report = dashboard._period_reports([project], period)[0]
    assert crossed_midnight
    assert report.result["total_cost"] == "200"
    assert report.result["source_snapshot"]["cutoff"] == "2026-10-30"
    entry = dashboard._entry(report, period)
    assert entry["calculation_state"] == "pending"
    assert entry["cost_complete"] is False
    assert "stale:business_date" in entry["issues"]

    fresh = dashboard._period_reports([project], period)[0]
    assert fresh.result["source_snapshot"]["cutoff"] == "2026-10-31"
    if next_day_source == "fact":
        assert fresh.result["total_cost"] == "400"
        assert dashboard._entry(fresh, period)["cost_complete"] is True
    elif next_day_source == "row_failure":
        assert fresh.result["total_cost"] is None
        assert "incomplete:output_date_coverage" in fresh.result["issues"]
    else:
        assert fresh.result["total_cost"] == "200"
        assert "incomplete:output_date_coverage" not in fresh.result["issues"]
        assert "retained:output_sync_failure" in fresh.result["warnings"]
        entry = dashboard._entry(fresh, period)
        assert entry["cost_complete"] is True
        assert "retained:output_sync_failure" in entry["issues"]


@pytest.mark.parametrize("has_facts", [False, True])
def test_comparison_source_failure_is_not_a_calculation_job(portfolio, monkeypatch, has_facts):
    actor, projects = portfolio
    project = projects[0]
    if not has_facts:
        ProjectOutputFact.objects.filter(project=project).delete()
    ProjectOutputSyncJob.objects.filter(project=project).update(status="FAILED")
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 11, 4, 6, tzinfo=UTC))
    result = dashboard.comparison_periods(actor, selected_date=date(2026, 11, 4))
    assert all(m["status"] != "calculating" for m in result["metrics"].values())
    assert result["excluded_source_project_count"] == (0 if has_facts else 1)
    if has_facts:
        assert result["metrics"]["value"]["status"] == "incomplete"
    else:
        assert result["current"]["cost"]["value"] == "800"
        assert result["previous"]["cost"]["value"] == "800"
