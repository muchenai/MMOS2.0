import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from django.http import Http404
from django.utils import timezone

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation.models import (
    Customer,
    OperatingExternalRate,
    OperatingWeeklyReport,
    Project,
    ProjectOutputConfiguration,
    ProjectOutputError,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    ProjectQuote,
    ProjectRequirement,
    ProjectTrial,
    ProjectTrialResultRevision,
)
from modules.annotation.use_cases.operations.sources import calculate_report
from modules.organization.models import CompanyCalendarDay, Organization
from modules.payroll.models import PositionCostVersion

pytestmark = pytest.mark.django_db


@pytest.fixture
def costs(settings, request):
    actor, person = create_ready_actor(settings, suffix="cost-profit")
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    person.person_type = "INTERNAL"
    person.save(update_fields=["person_type"])
    company = Organization.objects.create(
        organization_code="COST", organization_name="成本公司", organization_type="COMPANY"
    )
    person.company = company
    person.save(update_fields=["company"])
    person.position.company = company
    person.position.save(update_fields=["company"])
    start = getattr(request, "param", date(2026, 10, 16))
    # Projects now default to TRIAL (dd9adb77), whose non-trial output facts are
    # excluded from operating totals; keep the pre-change non-trial status.
    project = Project.objects.create(
        project_code="COST",
        project_name="成本项目",
        pm=person,
        customer=Customer.objects.create(customer_code="COST", customer_name="成本客户"),
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        status="WAITING_TRIAL",
        started_on=start,
        ended_on=start + timedelta(days=6),
    )
    config = ProjectOutputConfiguration.objects.create(
        project=project,
        logical_source_id="cost-source",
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
    PositionCostVersion.objects.create(
        position=person.position,
        position_name=person.position.position_name,
        effective_month=date(2026, 9, 1),
        daily_cost=Decimal("200"),
    )
    OperatingExternalRate.objects.create(
        project=project,
        person_type="外包",
        pricing_method="包时",
        effective_from=start,
        unit_rate=Decimal("4"),
        updated_by=actor,
    )
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=start,
        date_to=start + timedelta(days=6),
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="SUCCEEDED",
    )
    for key, kind in (("in", "INTERNAL"), ("out", "EXTERNAL")):
        ProjectOutputFact.objects.create(
            project=project,
            logical_source_id=config.logical_source_id,
            source_version=config.version,
            source_record_key=key,
            business_key=key,
            last_job=job,
            person_key=key,
            person=person if key == "in" else None,
            employee_no=person.employee_no if key == "in" else "",
            person_name="内部甲" if key == "in" else "外部乙",
            person_type=kind,
            work_date=start,
            work_type="标注",
            attendance_hours=8,
            settlement_hours=8,
            trial_cost=0 if key == "in" else 50,
            raw_fields={"外部人员类型": "外包"} if kind == "EXTERNAL" else {},
        )
    for offset in range(7):
        CompanyCalendarDay.objects.create(
            company=company,
            day=start + timedelta(days=offset),
            is_working_day=offset < 5,
            updated_by=actor,
        )
    report = OperatingWeeklyReport.objects.create(
        project=project,
        week_start=start,
        first_submitted_at=timezone.now(),
        checked_quantity="16",
        subsidy="20",
        extra_cost="10",
        created_by=actor,
        idempotency_key="cost-report",
        request_digest="cost-report",
    )
    report.result = json.loads(json.dumps(calculate_report(report), default=str))
    report.calculation_status = "SUCCEEDED"
    report.calculation_version = report.desired_version
    report.save()
    return actor, person, project, config, report


def query(costs, **kwargs):
    from modules.annotation.services import project_cost_profit

    return project_cost_profit(costs[0], costs[2].pk, **kwargs)


def test_all_project_period_reuses_costs_without_legacy_trial_fees(costs):
    result = query(costs)
    assert result["scope"] == "all"
    assert result["date_from"] == date(2026, 10, 16)
    assert result["date_to"] == date(2026, 10, 22)
    assert result["totals"]["value"]["value"] == "160"
    assert result["totals"]["cost"]["value"] == "262"
    assert result["totals"]["profit"]["value"] == "-102"
    assert result["components"]["internal_cost"]["value"] == "200"
    assert result["components"]["external_cost"]["value"] == "32"
    assert result["components"]["external_trial_cost"]["value"] == "0"
    assert result["components"]["subsidy"]["value"] == "20"
    assert result["components"]["extra_cost"]["value"] == "10"
    assert result["row_count"] == 2
    internal = next(row for row in result["rows"] if row["source_kind"] == "internal")
    assert internal["employee_no"] == costs[1].employee_no
    assert internal["amount"] == "200"
    assert internal["hourly_cost"] == "25"
    assert internal["cost_month"] == "2026-09"


def test_custom_day_uses_output_business_date_value_and_weekly_charge_allocation(costs):
    result = query(costs, date_from=date(2026, 10, 16), date_to=date(2026, 10, 16))
    # Details use the output table's own business date (2.15.0 §4), not the
    # weekly checked value spread over working days.
    assert result["totals"]["value"]["value"] == "160"
    assert result["totals"]["cost"]["value"] == "238"
    assert result["components"]["internal_cost"]["value"] == "200"
    assert result["components"]["subsidy"]["value"] == "4"
    assert result["components"]["extra_cost"]["value"] == "2"


def test_failed_trial_moves_only_internal_cost_once_and_reverses_on_success(costs):
    actor, person, project, _, report = costs
    start = report.week_start
    project.requirement = ProjectRequirement.objects.create(
        name="原生试标需求",
        customer=project.customer,
        business_type="标注",
        pricing_method="包时",
        status="AVAILABLE",
        is_legacy=False,
    )
    project.project_origin = "NATIVE"
    project.save(update_fields=["project_origin", "requirement"])
    PositionCostVersion.objects.filter(position=person.position).update(daily_cost=3000)
    report.refresh_from_db()
    report.calculation_status = "SUCCEEDED"
    report.calculation_version = report.desired_version
    report.result = json.loads(json.dumps(calculate_report(report), default=str))
    # 旧快照没有逐日内部成本；以同一输入指纹重新读取，不能把新输入混入旧金额。
    for row in report.result["daily"]:
        del row["internal_cost_exact"]
    report.save(update_fields=["result", "calculation_status", "calculation_version"])

    def revision(version, result, reason):
        ProjectTrialResultRevision.objects.create(
            trial=project.trial,
            revision=version,
            result=result,
            failure_reason=reason,
            recorded_by=actor,
            recorded_at=datetime(2026, 10, 15, 16, 1, tzinfo=UTC),
        )

    initial = query(costs)
    assert initial["totals"]["cost"]["value"] == "3062", initial["issues"]
    revision(2, "FAILURE", " ")
    before = query(costs)
    assert before["components"]["company_borne_cost"]["value"] == "0"
    assert before["totals"]["cost"]["value"] == "3062"
    assert "trial:failure_reason_missing" in {issue["code"] for issue in before["issues"]}
    revision(3, "FAILURE", "未达到验收要求")
    for _ in range(2):
        failed = query(costs)
        assert failed["components"]["company_borne_cost"]["value"] == "3000"
        assert failed["components"]["internal_cost"]["value"] == "0"
        assert failed["totals"]["cost"]["value"] == "62"  # 外部 32、补贴 20、额外成本 10。
        assert failed["totals"]["profit"]["value"] == "98"
        ProjectTrial.objects.filter(pk=project.trial.pk).update(retrospective_content="补交材料")
    assert (
        query(costs, date_from=start + timedelta(days=1), date_to=start + timedelta(days=1))[
            "components"
        ]["company_borne_cost"]["value"]
        == "0"
    )
    revision(4, "SUCCESS", "")
    assert query(costs)["totals"]["cost"]["value"] == "3062"
    report.refresh_from_db()
    assert report.result["total_cost"] == "3062"
    assert all("internal_cost_exact" not in day for day in report.result["daily"])


def test_blank_manual_charges_are_zero_without_hiding_attendance(costs):
    report = costs[4]
    report.subsidy = ""
    report.result = json.loads(json.dumps(calculate_report(report), default=str))
    report.save()
    result = query(costs)
    assert result["components"]["internal_cost"]["value"] == "200"
    assert result["totals"]["cost"]["value"] == "242"
    assert result["totals"]["profit"]["value"] == "-82"


def test_piecework_blank_does_not_hide_other_output_or_cost_on_the_same_day(costs):
    from modules.annotation import services

    _, _, project, _, report = costs
    ProjectQuote.objects.filter(project=project).update(pricing_method="计件")
    facts = ProjectOutputFact.objects.filter(project=project)
    facts.filter(source_record_key="in").update(normalized_fields={"有效产出量": None})
    facts.filter(source_record_key="out").update(normalized_fields={"有效产出量": "12"})
    services.invalidate_operating_sources(project.pk, week_starts=[report.week_start])
    report.refresh_from_db()
    assert report.calculation_status == "PENDING"
    assert services.recalculate_operating_report(report.pk, report.desired_version) == "SUCCEEDED"
    report.refresh_from_db()
    assert report.result["automatic_quantity"] == "12"
    assert report.result["output_value"] == "160"  # Reviewed quantity remains 16.
    result = query(costs, date_from=report.week_start, date_to=report.week_start)
    assert result["daily"][0]["value"] == "120"
    assert result["daily"][0]["cost"] == "238"
    assert result["daily"][0]["profit"] == "-118"
    assert "missing:effective_quantity" not in {issue["code"] for issue in result["issues"]}


@pytest.mark.parametrize("old_cost,delta", [("10262", "-10000"), (None, "")])
def test_preview_payment_cost_corrections_keeps_submissions_and_versions(costs, old_cost, delta):
    import csv
    from io import StringIO

    from django.core.management import call_command

    report = costs[4]
    old = report.result
    old["total_cost"] = old_cost
    old["source_snapshot"]["project_payment_costs"] = "a" * 64
    report.result = old
    report.save(update_fields=["result"])
    original = (report.version, report.calculation_version, report.desired_version)

    out = StringIO()
    call_command("preview_weekly_cost_corrections", stdout=out)
    rows = list(csv.DictReader(StringIO(out.getvalue())))
    assert len(rows) == 1
    assert rows[0]["项目编号"] == report.project.project_code
    assert rows[0]["周开始"] == str(report.week_start)
    assert rows[0]["原成本"] == (old_cost or "")
    assert Decimal(rows[0]["新理论成本"]) == 262
    assert rows[0]["差额"] == delta
    report.refresh_from_db()
    assert report.result == old
    assert (report.version, report.calculation_version, report.desired_version) == original


def test_pending_or_changed_source_does_not_mix_old_totals_with_new_lines(costs):
    report = costs[4]
    report.calculation_status = "PENDING"
    report.save()
    result = query(costs)
    assert result["totals"]["value"]["value"] is None
    assert not result["rows"]
    report.calculation_status = "SUCCEEDED"
    report.save()
    ProjectOutputFact.objects.filter(project=costs[2], source_record_key="in").update(
        attendance_hours=9
    )
    # Real sync also updates its timestamp; a late invalidation must never expose mixed versions.
    fact = ProjectOutputFact.objects.get(project=costs[2], source_record_key="in")
    fact.save()
    result = query(costs)
    assert result["totals"]["cost"]["value"] is None
    assert not result["rows"]


def test_old_coverage_cache_is_not_presented_as_a_current_import_failure(costs):
    report = costs[4]
    report.result = json.loads(
        json.dumps(calculate_report(report, include_cost_detail=True), default=str)
    )
    report.result["baseline_version"] = "MMOS1.0-WEEKLY-20261029-V3"
    report.result["issues"] = ["incomplete:output_date_coverage"]
    report.result["input_fingerprint"] = "old-formula"
    report.result["cost_detail"]["components"]["internal_cost"]["issues"] = [
        "incomplete:output_date_coverage"
    ]
    report.save()
    result = query(costs)
    codes = {item["code"] for item in result["issues"]}
    assert "incomplete:output_date_coverage" not in codes
    assert "calculation:pending" in codes
    assert result["totals"]["cost"]["value"] is None


def test_all_period_is_not_truncated_to_one_year_and_ignores_other_project(costs):
    project = costs[2]
    project.started_on = date(2024, 1, 1)
    project.save()
    report = costs[4]
    report.refresh_from_db()
    report.result = json.loads(json.dumps(calculate_report(report), default=str))
    report.calculation_status = "SUCCEEDED"
    report.calculation_version = report.desired_version
    report.save()
    Project.objects.create(
        project_code="OTHER-COST",
        project_name="其他项目",
        pm=costs[1],
        customer=project.customer,
        started_on=date(2020, 1, 1),
    )
    result = query(costs)
    assert result["date_from"] == date(2024, 1, 1)
    assert result["totals"]["value"]["value"] == "160"
    assert result["totals"]["cost"]["value"] == "262"
    assert result["missing_week_count"] == 0


def test_scoped_reader_cannot_see_person_costs_or_other_project(costs, settings):
    actor, person, project, _, _ = costs
    activate_granular_permissions()
    actor.is_superuser = False
    actor.save()
    grant_operation(person, "annotation.view_project", "self")
    grant_operation(person, "annotation.view_operating_reports", "self")
    grant_operation(person, "annotation.view_operating_cost", "self")
    result = query(costs)
    assert not result["can_view_details"]
    assert result["rows"] == []
    assert result["totals"]["cost"]["value"] == "262"
    _, other = create_ready_actor(settings, suffix="cost-other")
    project.pm = other
    project.save()
    with pytest.raises(Http404):
        query(costs)


def test_scoped_reader_with_standalone_detail_permission_sees_own_person_costs_only(
    costs, settings
):
    from modules.annotation.services import project_cost_profit

    actor, person, project, _, _ = costs
    activate_granular_permissions()
    actor.is_superuser = False
    actor.save()
    grant_operation(person, "annotation.view_project", "self")
    grant_operation(person, "annotation.view_operating_reports", "self")
    grant_operation(person, "annotation.view_operating_cost", "self")
    grant_operation(person, "annotation.view_project_cost_details", "self")
    own = query(costs)
    assert own["can_view_details"] is True
    assert own["row_count"] == 2
    assert len(own["rows"]) == 2
    assert own["totals"]["cost"]["value"] == "262"

    reader, reader_person = create_ready_actor(settings, suffix="cost-detail-other")
    grant_operation(reader_person, "annotation.view_project", "all")
    grant_operation(reader_person, "annotation.view_operating_reports", "all")
    grant_operation(reader_person, "annotation.view_operating_cost", "all")
    grant_operation(reader_person, "annotation.view_project_cost_details", "self")
    foreign = project_cost_profit(reader, project.pk)
    assert foreign["can_view_details"] is False
    assert foreign["rows"] == []
    assert foreign["row_count"] == 0
    assert foreign["totals"]["cost"]["permitted"] is True
    assert foreign["totals"]["cost"]["value"] == "262"

    grant_operation(reader_person, "annotation.view_project_cost_details", "all")
    granted_all = project_cost_profit(reader, project.pk)
    assert granted_all["can_view_details"] is True
    assert granted_all["row_count"] == 2
    assert len(granted_all["rows"]) == 2
    assert granted_all["totals"]["cost"]["value"] == "262"


def test_new_cost_version_uses_business_month_and_explicit_missing_is_not_old_price(costs):
    PositionCostVersion.objects.create(
        position=costs[1].position,
        position_name=costs[1].position.position_name,
        effective_month=date(2026, 11, 1),
        daily_cost=Decimal("800"),
    )
    assert query(costs)["components"]["internal_cost"]["value"] == "200"
    PositionCostVersion.objects.create(
        position=costs[1].position,
        position_name=costs[1].position.position_name,
        effective_month=date(2026, 10, 1),
        daily_cost=None,
    )
    report = costs[4]
    report.result = json.loads(json.dumps(calculate_report(report), default=str))
    report.save()
    result = query(costs)
    assert result["components"]["internal_cost"]["value"] is None
    assert result["totals"]["profit"]["value"] is None
    assert any(issue["code"] == "missing:hourly_cost" for issue in result["issues"])


def test_summary_old_sources_and_other_projects_are_not_added_to_person_cost(costs):
    source = ProjectOutputFact.objects.get(project=costs[2], source_record_key="in")
    for key, changes in (
        ("summary", {"record_kind": "SUMMARY"}),
        ("old-source", {"logical_source_id": "retired-source", "record_kind": "DETAIL"}),
    ):
        source.pk = None
        source.source_record_key = key
        source.attendance_hours = 9999
        for name, value in changes.items():
            setattr(source, name, value)
        source.save()
    result = query(costs, offset=1, limit=1)
    assert result["row_count"] == 2
    assert len(result["rows"]) == 1
    assert result["totals"]["cost"]["value"] == "262"


def test_no_data_returns_unknown_not_zero_and_does_not_write(costs):
    project = costs[2]
    report = costs[4]
    report.delete()
    ProjectOutputFact.objects.filter(project=project).delete()
    ProjectOutputSyncJob.objects.filter(project=project).delete()
    project.started_on = None
    project.ended_on = None
    project.save()
    result = query(costs)
    assert result["date_from"] is None
    assert result["totals"]["cost"]["value"] is None
    assert result["rows"] == []
    assert not OperatingWeeklyReport.objects.filter(project=project).exists()


def test_details_keep_output_value_while_dashboard_uses_submitted_report(costs):
    """2.15.0 §9 mixed source: the dashboard takes the report, details the output table."""
    from modules.annotation.use_cases.operations.dashboard import summary

    report = costs[4]
    report.checked_quantity = "20"
    report.result = json.loads(json.dumps(calculate_report(report), default=str))
    report.save()
    output = calculate_report(report, value_basis="output")
    assert output["output_value"] == "160"
    assert output["input_fingerprint"] == report.result["input_fingerprint"]

    result = query(costs)
    shared = summary(
        costs[0],
        kind="custom",
        selected_date=result["date_from"],
        custom_end=result["date_to"],
        project_ids=str(costs[2].pk),
    )
    assert result["value_basis"] == "output"
    assert result["totals"]["value"]["value"] == "160"
    assert result["totals"]["profit"]["value"] == "-102"
    days = result["daily"]
    assert [row["day"] for row in days] == [report.week_start + timedelta(days=i) for i in range(7)]
    assert [row["value"] for row in days] == ["160", *(["0"] * 6)]
    for key in ("value", "cost", "profit"):
        assert sum(Decimal(row[key]) for row in days) == Decimal(result["totals"][key]["value"])
    assert shared["totals"]["value"]["value"] == "200"
    assert shared["totals"]["profit"]["value"] == "-62"
    assert all(shared["totals"]["cost"][k] == v for k, v in result["totals"]["cost"].items())
    assert query(costs)["totals"] == result["totals"]
    report.refresh_from_db()
    assert report.result["output_value"] == "200"


@pytest.mark.parametrize("costs", [date(2026, 11, 27), date(2026, 12, 4)], indirect=True)
def test_failed_recalculation_preserves_output_week_and_daily_amounts(costs, monkeypatch):
    from modules.annotation import services
    from modules.annotation.use_cases.operations import recalculation
    from modules.hr.models import PersonMonthlyCostLabel
    from modules.payroll.models import MonthlyCostLabelRate

    _, person, project, _, report = costs
    month = date(2026, 12, 1)
    PersonMonthlyCostLabel.objects.create(person=person, month=month, manual_label="L0")
    MonthlyCostLabelRate.objects.update_or_create(
        month=month, label="L0", defaults={"daily_rate": Decimal("200")}
    )
    # Split the two facts across working days, including the November/December boundary.
    day = report.week_start + timedelta(days=4)
    external = ProjectOutputFact.objects.get(project=project, source_record_key="out")
    external.work_date = day
    external.save()
    report.checked_quantity = "20"
    report.desired_version += 1
    report.calculation_status = "PENDING"
    report.save()
    assert services.recalculate_operating_report(report.pk, report.desired_version) == "SUCCEEDED"
    report.refresh_from_db()
    assert report.result["output_value"] == "200"
    before = query(costs)
    assert before["totals"]["value"]["value"] == "160"
    assert before["totals"]["profit"]["value"] == "-102"
    assert [row["value"] for row in before["daily"]] == ["80", "0", "0", "0", "80", "0", "0"]

    external.settlement_hours = 15
    external.attendance_hours = 9
    external.save()
    report.checked_quantity = ""
    report.desired_version += 1
    report.calculation_status = "PENDING"
    report.save()

    def fail(_report):
        raise ValueError("synthetic failure")

    with monkeypatch.context() as patch:
        patch.setattr(recalculation, "calculate_report", fail)
        assert services.recalculate_operating_report(report.pk, report.desired_version) == "FAILED"
    failed = query(costs)
    assert failed["value_basis"] == "output"
    assert "calculation:last_success" in {item["code"] for item in failed["issues"]}
    for key in ("value", "cost", "profit", "margin"):
        assert failed["totals"][key]["value"] == before["totals"][key]["value"]
    assert failed["daily"] == before["daily"]
    assert failed["rows"] == json.loads(json.dumps(before["rows"], default=str))
    partial = query(costs, date_from=day, date_to=day)
    assert partial["totals"]["value"]["value"] == "80"
    assert partial["totals"]["profit"]["value"] == "42"
    assert partial["daily"] == [before["daily"][4]]

    assert services.recalculate_operating_report(report.pk, report.desired_version) == "SUCCEEDED"
    recovered = query(costs)
    assert recovered["totals"]["value"]["value"] == "230"
    assert recovered["totals"]["profit"]["value"] == "-36"
    assert "calculation:last_success" not in {item["code"] for item in recovered["issues"]}


@pytest.mark.parametrize("costs", [date(2026, 12, 4)], indirect=True)
@pytest.mark.parametrize("archive", ["legacy", "short", "wrong_version"])
def test_failed_report_without_trusted_output_snapshot_requires_reconciliation(costs, archive):
    report = costs[4]
    report.checked_quantity = "20"
    report.result = calculate_report(report, include_output_snapshot=archive != "legacy")
    assert report.result["output_value"] == "200"
    if archive == "short":
        report.result["source_snapshot"]["cutoff"] = report.week_start.isoformat()
    if archive == "wrong_version":
        report.result["input_version"] += 1
    report.desired_version += 1
    report.calculation_status = "FAILED"
    report.save()

    result = query(costs)
    assert "calculation:output_unavailable" in {item["code"] for item in result["issues"]}
    for key in ("value", "profit", "margin"):
        assert result["totals"][key]["value"] is None
        assert result["totals"][key]["subtotal"] is None
    assert all(row["value"] is row["profit"] is None for row in result["daily"])
    if archive == "short":
        covered = query(costs, date_from=report.week_start, date_to=report.week_start)
        assert covered["totals"]["value"]["value"] == "160"


def test_unknown_value_basis_is_rejected(costs):
    with pytest.raises(ValueError):
        calculate_report(costs[4], value_basis="invoice")


def test_route_contract_validates_complete_cost_projection(costs):
    from ninja.testing import TestClient

    from modules.annotation.project_cost_api import router

    response = TestClient(router).get(f"/projects/{costs[2].pk}/cost-profit", auth=costs[0])
    assert response.status_code == 200
    assert response.json()["totals"]["cost"]["value"] == "262"


def test_partial_week_unknown_person_kind_never_becomes_zero_category_cost(costs):
    fact = ProjectOutputFact.objects.get(project=costs[2], source_record_key="out")
    fact.person_type = "UNKNOWN"
    fact.raw_fields = {}  # No explicit external category may resolve this test identity.
    fact.save()
    report = costs[4]
    report.result = json.loads(json.dumps(calculate_report(report), default=str))
    report.save()
    result = query(costs, date_from=date(2026, 10, 16), date_to=date(2026, 10, 16))
    for key in ("internal_cost", "external_cost", "external_trial_cost"):
        assert result["components"][key]["value"] is None
        assert "unknown:source_kind" in result["components"][key]["issues"]


@pytest.mark.parametrize(
    "params",
    [
        "date_from=2026-10-16",
        "date_from=2026-10-22&date_to=2026-10-16",
        "date_from=2020-01-01&date_to=2026-10-16",
        "offset=-1",
        "limit=101",
    ],
)
def test_invalid_query_does_not_silently_change_period_or_pagination(costs, params):
    from ninja.testing import TestClient

    from modules.annotation.project_cost_api import router

    response = TestClient(router).get(
        f"/projects/{costs[2].pk}/cost-profit?{params}",
        auth=costs[0],
    )
    assert response.status_code == 422


def test_lifetime_first_partial_week_does_not_require_pre_project_sync(costs):
    costs[4].delete()
    day = date(2026, 10, 22)
    project = costs[2]
    project.started_on = day
    project.save()
    ProjectOutputFact.objects.filter(project=project).update(work_date=day)
    ProjectOutputSyncJob.objects.filter(project=project).update(date_from=day, date_to=day)
    result = query(costs)
    assert result["date_from"] == day
    assert result["totals"]["cost"]["value"] == "232"
    assert result["totals"]["value"]["value"] == "160"
    assert result["totals"]["profit"]["value"] == "-72"
    assert "incomplete:output_date_coverage" not in [i["code"] for i in result["issues"]]


@pytest.mark.parametrize("single_day", [True, False])
def test_days_without_output_or_sync_do_not_block_actual_output_totals(costs, single_day):
    costs[4].delete()
    day = date(2026, 10, 22)
    ProjectOutputFact.objects.filter(project=costs[2]).update(work_date=day)
    ProjectOutputSyncJob.objects.filter(project=costs[2]).update(date_from=day, date_to=day)
    result = query(costs, date_from=day if single_day else date(2026, 10, 16), date_to=day)
    assert result["totals"]["cost"]["value"] == "232"
    assert result["totals"]["value"]["value"] == "160"
    assert result["totals"]["profit"]["value"] == "-72"
    assert "incomplete:output_date_coverage" not in [i["code"] for i in result["issues"]]


def test_sync_warning_identifies_affected_week_and_task(costs):
    costs[4].delete()
    job = ProjectOutputSyncJob.objects.get(project=costs[2])
    job.status = "PARTIAL"
    job.error_count = 1
    job.save()
    result = query(costs)
    issue = next(i for i in result["issues"] if i["code"] == "incomplete:latest_output_sync")
    assert "2026-10-16" in issue["message"] and "2026-10-22" in issue["message"]
    assert f"#{job.pk}" in issue["message"] and "部分成功" in issue["message"]
    coverage = next(i for i in result["issues"] if i["code"] == "incomplete:output_date_coverage")
    assert "2026-10-16" in coverage["message"]


@pytest.mark.parametrize("status", ["FAILED", "PARTIAL", "QUEUED"])
def test_failed_sync_without_any_imported_rows_is_not_skipped_as_empty_week(costs, status):
    costs[4].delete()
    ProjectOutputFact.objects.filter(project=costs[2]).delete()
    job = ProjectOutputSyncJob.objects.get(project=costs[2])
    job.status = status
    job.error_count = 1 if status == "PARTIAL" else 0
    job.save()
    result = query(costs)
    assert result["totals"]["cost"]["value"] is None
    assert "incomplete:output_date_coverage" in [item["code"] for item in result["issues"]]
    for key in ("internal_cost", "external_cost", "external_trial_cost"):
        assert result["components"][key]["value"] is None
        assert result["components"][key]["complete"] is False
        assert "incomplete:output_date_coverage" in result["components"][key]["issues"]


@pytest.mark.parametrize(
    "status,error_code", [("FAILED", "feishu_unavailable"), ("CANCELED", "source_changed")]
)
def test_unread_refresh_keeps_last_import_and_names_the_failed_range(costs, status, error_code):
    costs[4].delete()
    actor, _, project, config, _ = costs
    before = query(costs)
    failed = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=date(2026, 10, 16),
        date_to=date(2026, 10, 22),
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status=status,
        error_code=error_code,
    )
    result = query(costs)
    for key in ("value", "cost", "profit"):
        assert result["totals"][key]["value"] == before["totals"][key]["value"] is not None
        assert result["totals"][key]["complete"] is True
    codes = [item["code"] for item in result["issues"]]
    assert "incomplete:output_date_coverage" not in codes
    assert "stale:output_fact" not in codes
    issue = next(i for i in result["issues"] if i["code"] == "retained:output_sync_failure")
    assert issue["message"].startswith("沿用上次成功导入的产出：")
    assert "2026-10-16" in issue["message"] and "2026-10-22" in issue["message"]
    assert f"#{failed.pk}" in issue["message"]


def test_weekly_result_keeps_amounts_and_lists_the_retained_dates(costs):
    from modules.annotation.use_cases.operations.dashboard import _entry
    from modules.annotation.use_cases.operations.periods import DateRange

    actor, _, project, config, report = costs
    before = report.result
    failed = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=date(2026, 10, 16),
        date_to=date(2026, 10, 22),
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="FAILED",
        error_code="retry_exhausted",
    )
    result = json.loads(json.dumps(calculate_report(report), default=str))
    for field in ("output_value", "total_cost", "profit"):
        assert result[field] == before[field] is not None
    assert result["issues"] == before["issues"]
    assert "retained:output_sync_failure" in result["warnings"]
    # A new snapshot forces a recalculation instead of reusing the old fingerprint.
    assert result["input_fingerprint"] != before["input_fingerprint"]
    retained = next(
        i
        for i in result["calculation_detail"]["issues"]
        if i["code"] == "retained:output_sync_failure"
    )
    assert retained["dates"] == [str(date(2026, 10, 16) + timedelta(days=i)) for i in range(7)]
    assert retained["job_id"] == failed.pk
    report.result = result
    entry = _entry(report, DateRange(date(2026, 10, 16), date(2026, 10, 22)))
    assert entry["calculation_state"] == "success"
    assert "retained:output_sync_failure" in entry["issues"]
    assert all(entry[key + "_complete"] for key in ("value", "cost", "profit"))


def test_partial_attempt_before_first_valid_fact_is_not_outside_lifetime(costs):
    costs[4].delete()
    project = costs[2]
    project.started_on = None
    project.save()
    ProjectOutputFact.objects.filter(project=project).update(work_date=date(2026, 10, 22))
    job = ProjectOutputSyncJob.objects.get(project=project)
    job.status = "PARTIAL"
    job.error_count = 1
    job.save()
    ProjectOutputError.objects.create(
        job=job, row_index=3, code="duplicate_business_key", raw_fields={"日期": "2026-10-21"}
    )
    result = query(costs)
    assert result["date_from"] == date(2026, 10, 16)
    assert result["totals"]["cost"]["value"] is None
    coverage = next(i for i in result["issues"] if i["code"] == "incomplete:output_date_coverage")
    assert "2026-10-21" in coverage["message"]


def test_external_subject_identity_exposed_in_cost_value_and_archived_fallbacks(costs):
    from types import SimpleNamespace

    from modules.annotation.models import ExternalWorkSubject
    from modules.annotation.use_cases.operations import (
        cost_detail,
        report_queries,
        unsubmitted,
    )
    from modules.annotation.use_cases.operations.access import authorization

    actor, person, project, config, report = costs
    start = date(2026, 10, 16)
    job = ProjectOutputSyncJob.objects.get(project=project)
    subject_a = ExternalWorkSubject.objects.create(
        subject_code="EXT0000000963",
        subject_type=ExternalWorkSubject.SubjectType.PART_TIME_PERSON,
        display_name="杜言",
    )
    subject_b = ExternalWorkSubject.objects.create(
        subject_code="EXT0000000964",
        subject_type=ExternalWorkSubject.SubjectType.PART_TIME_PERSON,
        display_name="杜言",
    )
    out_fact = ProjectOutputFact.objects.get(project=project, source_record_key="out")
    out_fact.person_name = "杜言"
    out_fact.external_subject = subject_a
    out_fact.save(update_fields=["person_name", "external_subject"])
    out_fact_day2 = ProjectOutputFact.objects.create(
        project=project,
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        source_record_key="out-day2",
        business_key="out-day2",
        last_job=job,
        person_key="out",
        person=None,
        external_subject=subject_a,
        employee_no="",
        person_name="杜言",
        person_type="EXTERNAL",
        work_date=start + timedelta(days=1),
        work_type="标注",
        attendance_hours=6,
        settlement_hours=6,
        raw_fields={"人员类别": "外包", "出勤工时": "6", "项目结算工时": "6"},
    )
    out_fact_other = ProjectOutputFact.objects.create(
        project=project,
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        source_record_key="out-other",
        business_key="out-other",
        last_job=job,
        person_key="out-other",
        person=None,
        external_subject=subject_b,
        employee_no="",
        person_name="杜言",
        person_type="EXTERNAL",
        work_date=start + timedelta(days=1),
        work_type="标注",
        attendance_hours=4,
        settlement_hours=4,
        raw_fields={"人员类别": "外包", "出勤工时": "4", "项目结算工时": "4"},
    )

    recalculated = json.loads(
        json.dumps(calculate_report(report, include_calculation_rows=True), default=str)
    )
    report.result = recalculated
    report.calculation_version = report.desired_version
    report.calculation_status = "SUCCEEDED"
    report.save(update_fields=["result", "calculation_version", "calculation_status"])

    # 1. Live project cost-profit lines include external_subject_id & external_subject_code.
    cost_result = query(costs)
    cost_by_id = {row["id"]: row for row in cost_result["rows"]}
    in_fact = ProjectOutputFact.objects.get(project=project, source_record_key="in")
    assert cost_by_id[in_fact.pk]["employee_no"] == person.employee_no
    assert cost_by_id[in_fact.pk]["external_subject_id"] is None
    assert cost_by_id[in_fact.pk]["external_subject_code"] is None
    for fact_id in (out_fact.pk, out_fact_day2.pk):
        assert cost_by_id[fact_id]["employee_no"] == ""
        assert cost_by_id[fact_id]["external_subject_id"] == subject_a.pk
        assert cost_by_id[fact_id]["external_subject_code"] == "EXT0000000963"
    assert cost_by_id[out_fact_other.pk]["external_subject_id"] == subject_b.pk
    assert cost_by_id[out_fact_other.pk]["external_subject_code"] == "EXT0000000964"

    # 2. Saved operating weekly report detail returns external subject identity on calculation rows.
    saved_detail = report_queries.detail(actor, report.pk)
    value_by_id = {row["source_id"]: row for row in saved_detail["calculation_detail"]["rows"]}
    assert value_by_id[in_fact.pk]["external_subject_id"] is None
    assert value_by_id[out_fact.pk]["external_subject_id"] == subject_a.pk
    assert value_by_id[out_fact.pk]["external_subject_code"] == "EXT0000000963"
    assert value_by_id[out_fact_day2.pk]["external_subject_id"] == subject_a.pk
    assert value_by_id[out_fact_other.pk]["external_subject_id"] == subject_b.pk
    assert value_by_id[out_fact_other.pk]["external_subject_code"] == "EXT0000000964"

    # 3. Pre-deploy archived report snapshot without external_subject fields gets backfilled.
    legacy_rows = [
        {k: v for k, v in row.items() if k not in {"external_subject_id", "external_subject_code"}}
        for row in recalculated["calculation_detail"]["rows"]
    ]
    report.result = {
        **recalculated,
        "calculation_detail": {**recalculated["calculation_detail"], "rows": legacy_rows},
    }
    archived, complete = cost_detail.archived_cost_detail(report)
    assert complete is True
    archived_by_id = {row["id"]: row for row in archived["rows"]}
    assert archived_by_id[in_fact.pk]["external_subject_id"] is None
    assert archived_by_id[out_fact.pk]["external_subject_id"] == subject_a.pk
    assert archived_by_id[out_fact.pk]["external_subject_code"] == "EXT0000000963"
    assert archived_by_id[out_fact_other.pk]["external_subject_id"] == subject_b.pk
    assert archived_by_id[out_fact_other.pk]["external_subject_code"] == "EXT0000000964"

    # 4. Cached unsubmitted preview fallback enriches legacy rows without mutating source cache.
    cached_preview = SimpleNamespace(
        pk=None,
        project=project,
        week_start=start,
        preview_failed=False,
        preview_last_success=True,
        result=report.result,
    )
    preview_data = unsubmitted._preview(
        actor,
        project,
        start,
        authorization(actor),
        include_rows=True,
        report=cached_preview,
    )
    preview_by_id = {row["source_id"]: row for row in preview_data["calculation_detail"]["rows"]}
    assert preview_by_id[out_fact.pk]["external_subject_id"] == subject_a.pk
    assert preview_by_id[out_fact.pk]["external_subject_code"] == "EXT0000000963"
    assert "external_subject_id" not in legacy_rows[0]

    # 5. Live unsubmitted preview also includes external subject identity.
    report.delete()
    live_preview = unsubmitted.operating_week_preview(actor, project.pk, start)
    live_by_id = {row["source_id"]: row for row in live_preview["calculation_detail"]["rows"]}
    assert live_by_id[out_fact.pk]["external_subject_id"] == subject_a.pk
    assert live_by_id[out_fact.pk]["external_subject_code"] == "EXT0000000963"
    assert live_by_id[out_fact_day2.pk]["external_subject_id"] == subject_a.pk
    assert live_by_id[out_fact_other.pk]["external_subject_id"] == subject_b.pk
    assert live_by_id[out_fact_other.pk]["external_subject_code"] == "EXT0000000964"
