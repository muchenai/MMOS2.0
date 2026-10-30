from datetime import UTC, date, datetime, timedelta

import pytest
from django.utils import timezone
from tests import test_project_cost_profit as cost_tests

from modules.annotation import services
from modules.annotation.models import OperatingExternalRate, ProjectOutputFact, ProjectOutputSyncJob
from modules.annotation.use_cases.operations.dashboard import _period_reports
from modules.annotation.use_cases.operations.periods import DateRange
from modules.organization.models import CompanyCalendarDay

costs = cost_tests.costs
pytestmark = pytest.mark.django_db


@pytest.fixture
def live_week(costs, monkeypatch):
    actor, person, project, config, report = costs
    report.delete()
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 10, 30, 6, tzinfo=UTC))
    start = date(2026, 10, 30)
    project.started_on, project.ended_on = start, None
    project.save()
    ProjectOutputFact.objects.filter(project=project).update(work_date=start)
    ProjectOutputSyncJob.objects.filter(project=project).update(date_from=start, date_to=start)
    company = CompanyCalendarDay.objects.first().company
    for offset in range(7):
        CompanyCalendarDay.objects.create(
            company=company,
            day=start + timedelta(days=offset),
            is_working_day=offset < 5,
            updated_by=actor,
        )
    return actor, person, project, config


@pytest.mark.parametrize("kind", ["day", "week", "month", "custom"])
def test_current_month_cross_week_counts_only_existing_output(live_week, kind):
    actor, _, project, _ = live_week
    query = dict(kind=kind, selected_date=date(2026, 10, 30), project_ids=str(project.pk))
    if kind == "custom":
        query["custom_end"] = date(2026, 10, 31)
    summary = services.operating_summary(actor, **query)
    for key, amount in (("value", "160"), ("cost", "282"), ("profit", "-122")):
        assert summary["totals"][key]["complete"] is True
        assert summary["totals"][key]["value"] == amount
    assert summary["totals"]["margin"]["value"] == "-0.7625"
    explanation = services.operating_explanations(actor, **query)
    assert explanation["items"][0]["affected_metrics"] == []
    assert [r["code"] for r in explanation["items"][0]["reasons"]] == ["report:unsubmitted"]
    assert services.operating_explanations(actor, **query, category="incomplete")["total"] == 0


def test_future_daily_cost_components_are_zero_not_missing(live_week):
    from modules.annotation.use_cases.operations.dashboard import _entry, aggregate_entries
    from modules.annotation.use_cases.operations.sources import calculate_report

    _, _, project, _ = live_week
    report = _period_reports([project], DateRange(date(2026, 10, 30), date(2026, 11, 5)))[0]
    result = calculate_report(report, include_cost_detail=True)
    for row in result["daily"][1:]:
        assert (row["value"], row["cost"], row["profit"]) == ("0", "0", "0")
    for row in result["cost_detail"]["daily"][1:]:
        for part in row["components"].values():
            assert part["value"] == "0"
            assert part["complete"] is True
            assert part["issues"] == []
    empty_day = _entry(report, DateRange(date(2026, 10, 31), date(2026, 10, 31)))
    totals = aggregate_entries([empty_day])
    assert totals["value"]["value"] == "0"
    assert totals["margin"]["value"] is None and totals["margin"]["complete"]


def test_future_manual_allocations_are_not_erased_by_empty_output(live_week):
    from modules.annotation.use_cases.operations.sources import calculate_report

    _, _, project, _ = live_week
    report = _period_reports([project], DateRange(date(2026, 10, 30), date(2026, 11, 5)))[0]
    report.first_submitted_at = timezone.now()
    report.checked_quantity, report.subsidy, report.extra_cost = "16", "20", "10"
    result = calculate_report(report, include_cost_detail=True)
    future = result["daily"][1]
    assert (future["value"], future["cost"], future["profit"]) == ("32", "6", "26")
    assert result["cost_detail"]["daily"][1]["components"]["subsidy"]["value"] == "4"
    assert result["cost_detail"]["daily"][1]["components"]["extra_cost"]["value"] == "2"


def test_missing_external_rate_is_not_filled_with_zero(live_week):
    actor, _, project, _ = live_week
    OperatingExternalRate.objects.filter(project=project).delete()
    result = services.operating_summary(
        actor, kind="month", selected_date=date(2026, 10, 30), project_ids=str(project.pk)
    )
    assert result["totals"]["cost"]["complete"] is False
    assert result["totals"]["cost"]["value"] is None
    assert "missing:external_rate" in result["issues"]


def test_saved_manual_costs_survive_days_without_output(costs):
    result = services.project_cost_profit(
        costs[0], costs[2].pk, date_from=date(2026, 10, 17), date_to=date(2026, 10, 17)
    )
    assert result["components"]["subsidy"]["value"] == "4"
    assert result["components"]["extra_cost"]["value"] == "2"
    assert result["totals"]["cost"]["value"] == "6"


def test_empty_selected_day_has_zero_totals_and_undefined_margin(live_week):
    actor, _, project, _ = live_week
    result = services.operating_summary(
        actor, kind="day", selected_date=date(2026, 10, 29), project_ids=str(project.pk)
    )
    assert result["totals"]["value"]["value"] == "0"
    assert result["totals"]["cost"]["value"] == "0"
    assert result["totals"]["profit"]["value"] == "0"
    assert result["totals"]["margin"]["value"] is None
    assert result["totals"]["margin"]["complete"] is True
