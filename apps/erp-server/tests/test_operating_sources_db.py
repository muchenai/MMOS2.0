from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.models import (
    Customer,
    OperatingWeeklyReport,
    Project,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    ProjectQuote,
    ProjectTrial,
    ProjectTrialResultRevision,
)
from modules.annotation.use_cases.operations.numeric_policy import BASELINE
from modules.annotation.use_cases.operations.source_maintenance import (
    save_external_rate,
    save_month_days,
)
from modules.annotation.use_cases.operations.sources import calculate_report
from modules.iam.models import User
from modules.organization.models import Organization
from modules.organization.services import company_calendar_projection, save_calendar_day

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("batched", [False, True])
@pytest.mark.parametrize("mapped", [False, True])
def test_position_cost_identity_separates_companies_and_blocks_unmapped(data, batched, mapped):
    from types import SimpleNamespace

    from modules.annotation.use_cases.operations.source_reads import ReportSourceReads
    from modules.hr.models import Person
    from modules.organization.models import Position
    from modules.payroll.models import PositionCostVersion

    actor, _, project, config = data
    first = project.pm
    first.company = data[1]
    first.save(update_fields=["company"])
    first.position.company = data[1]
    first.position.save(update_fields=["company"])
    company = Organization.objects.create(
        organization_code="other-company", organization_name="Other", organization_type="COMPANY"
    )
    second_position = Position.objects.create(
        position_code="other-position", position_name=first.position.position_name, company=company
    )
    second = Person.objects.create(
        employee_no="other-person", name="Other", position=second_position, company=company
    )
    start = date(2026, 10, 16)
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=start,
        date_to=start,
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="SUCCEEDED",
    )
    for index, person in enumerate((first, second)):
        if mapped or index == 0:
            PositionCostVersion.objects.create(
                position=person.position if mapped else None,
                position_name=person.position.position_name,
                effective_month=date(2026, 10, 1),
                daily_cost=80 * (index + 1),
            )
        ProjectOutputFact.objects.create(
            project=project,
            last_job=job,
            logical_source_id=config.logical_source_id,
            source_version=config.version,
            source_record_key=f"identity-{index}",
            business_key=f"identity-{index}",
            person_key=f"identity-{index}",
            person=person,
            person_name=person.name,
            person_type="INTERNAL",
            work_date=start,
            work_type="标注",
            attendance_hours=8,
            settlement_hours=8,
        )
    report = SimpleNamespace(
        pk=None,
        project=project,
        project_id=project.pk,
        week_start=start,
        first_submitted_at=None,
        checked_quantity=None,
        subsidy="0",
        extra_cost="0",
        version=0,
        desired_version=0,
    )
    reads = ReportSourceReads([report]) if batched else None
    result = calculate_report(
        report, source_reads=reads, include_calculation_rows=True, include_cost_detail=True
    )
    if mapped:
        assert result["total_cost"] == "240"
        assert [row["hourly_cost"] for row in result["cost_detail"]["rows"]] == ["10", "20"]
        assert [row["cost_effective_month"] for row in result["calculation_detail"]["rows"]] == [
            "2026-10",
            "2026-10",
        ]
    else:
        assert result["total_cost"] is None
        assert "missing:position_cost_mapping" in result["issues"]
        assert all(row["hourly_cost"] is None for row in result["cost_detail"]["rows"])
        assert result["details"]["external_cost"]["value"] == "0"


@pytest.mark.parametrize(
    "work_type,stage,expected", [("试标", "TRIAL", "0"), ("标注", "PRODUCTION", "200")]
)
def test_unregistered_external_cost_before_quote_is_consistent_in_daily_and_rows(
    data, work_type, stage, expected
):
    from types import SimpleNamespace

    from modules.annotation.models.operating_sources import OperatingExternalRate

    actor, _, project, config = data
    project.status = "WAITING_QUOTE"
    project.save(update_fields=["status"])
    start = date(2026, 10, 23)
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=start,
        date_to=start + timedelta(days=6),
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="SUCCEEDED",
    )
    ProjectOutputFact.objects.create(
        project=project,
        last_job=job,
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        source_record_key="external-before-quote",
        business_key="external-before-quote",
        person_key="external-1",
        person_name="外部测试人员",
        person_type="外包",
        work_date=start,
        work_type=work_type,
        attendance_hours=8,
        trial_cost=180 if stage == "TRIAL" else 0,
    )
    OperatingExternalRate.objects.create(
        project=project,
        updated_by=actor,
        person_type="外包",
        work_stage=stage,
        pricing_method="包时",
        effective_from=start,
        unit_rate=25,
    )
    # A rate for the other stage must not override this record's cost.
    OperatingExternalRate.objects.create(
        project=project,
        updated_by=actor,
        person_type="外包",
        work_stage="PRODUCTION" if stage == "TRIAL" else "TRIAL",
        pricing_method="包时",
        effective_from=start,
        unit_rate=99,
    )
    report = SimpleNamespace(
        pk=None,
        project=project,
        week_start=start,
        first_submitted_at=None,
        checked_quantity=None,
        subsidy=None,
        extra_cost=None,
        version=0,
        desired_version=0,
    )
    result = calculate_report(report, include_calculation_rows=True, include_cost_detail=True)
    assert result["output_value"] == "0"
    assert result["total_cost"] == expected
    assert result["profit"] == ("0" if stage == "TRIAL" else "-200")
    assert result["issues"] == []
    assert result["calculation_detail"]["cost_only"] is True
    detail_row = result["calculation_detail"]["rows"][0]
    assert detail_row["external_rate"] == (None if stage == "TRIAL" else "25")
    assert detail_row["external_trial_fee"] is None
    if stage == "TRIAL":
        assert detail_row["external_pricing_method"] is None
        assert detail_row["external_cost_quantity"] is None
        assert detail_row["external_rate_date"] is None
        assert result["source_snapshot"]["rates"] == []
    assert detail_row["cost"] == (None if stage == "TRIAL" else expected)
    assert result["calculation_detail"]["position_attendance"] == []
    assert result["cost_detail"]["rows"][0]["amount"] == (None if stage == "TRIAL" else expected)
    assert result["cost_detail"]["rows"][0]["trial_cost"] is None
    assert result["daily"][0]["cost"] == expected
    assert all(row["value"] == "0" for row in result["daily"])


def test_generic_external_trial_ignores_legacy_amounts_across_rows_without_rates_or_quantities(
    data,
):
    from types import SimpleNamespace

    actor, _, project, config = data
    start = date(2026, 10, 23)
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=start,
        date_to=start,
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="SUCCEEDED",
    )
    for index, amount in enumerate(["180.1", "69.9"]):
        ProjectOutputFact.objects.create(
            project=project,
            last_job=job,
            logical_source_id=config.logical_source_id,
            source_version=config.version,
            source_record_key=f"external-trial-{index}",
            business_key="one-person-day",
            person_key="external-one",
            person_name="外部试标人员",
            person_type="外部",
            work_date=start,
            work_type="试标",
            trial_cost=Decimal(amount),
            missing_columns=["出勤工时", "质检通过量"],
        )
    report = SimpleNamespace(
        pk=None,
        project=project,
        week_start=start,
        first_submitted_at=None,
        checked_quantity=None,
        subsidy=None,
        extra_cost=None,
        version=0,
        desired_version=0,
    )
    result = calculate_report(report, include_calculation_rows=True, include_cost_detail=True)
    assert result["output_value"] == "0"
    assert result["total_cost"] == "0"
    assert result["profit"] == "0"
    assert result["issues"] == []
    assert result["source_snapshot"]["rates"] == []
    assert result["cost_detail"]["components"]["external_cost"]["value"] == "0"
    assert result["cost_detail"]["components"]["external_trial_cost"]["value"] == "0"
    assert result["cost_detail"]["daily"][0]["components"]["external_trial_cost"]["value"] == "0"
    assert result["daily"][0]["cost"] == "0"
    assert all(day["cost"] == "0" for day in result["daily"][1:])
    assert [row["external_trial_fee"] for row in result["calculation_detail"]["rows"]] == [
        None,
        None,
    ]
    assert [row["cost"] for row in result["calculation_detail"]["rows"]] == [None, None]


@pytest.fixture
def data(settings):
    from tests.output_person_type_fixtures import ensure_output_person_type_seeds

    from granular_helpers import create_ready_actor

    ensure_output_person_type_seeds()

    actor, person = create_ready_actor(settings, suffix="sources-manager")
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    company = Organization.objects.create(
        organization_code="SRC", organization_name="Source company", organization_type="COMPANY"
    )
    customer = Customer.objects.create(customer_code="SRC", customer_name="Source customer")
    project = Project.objects.create(
        project_code="SRC",
        project_name="Sources",
        status="OPERATING",
        customer=customer,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        pm=person,
    )
    config = ProjectOutputConfiguration.objects.create(
        project=project,
        updated_by=actor,
        logical_source_id="source-one",
        source_status="CONFIGURED",
    )
    return actor, company, project, config


def add_week_detail(data, day):
    actor, _, project, config = data
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=day,
        date_to=day,
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="SUCCEEDED",
    )
    return ProjectOutputFact.objects.create(
        project=project,
        last_job=job,
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        source_record_key=f"week-{day}",
        business_key=f"week-{day}",
        person_key="source-member",
        person=project.pm,
        person_name=project.pm.name,
        person_type="INTERNAL",
        work_date=day,
        work_type="标注",
        attendance_hours=0,
        settlement_hours=0,
    )


def test_shared_training_day_is_charged_to_projects_by_their_actual_hours(data):
    actor, company, first, first_config = data
    second = Project.objects.create(
        project_code="training-2",
        project_name="Training 2",
        customer=first.customer,
        status=first.status,
        pm=first.pm,
        project_origin=first.project_origin,
        is_legacy=False,
    )
    second_config = ProjectOutputConfiguration.objects.create(
        project=second, updated_by=actor, logical_source_id="training-2", source_status="CONFIGURED"
    )
    start = date(2026, 10, 16)
    totals = []
    for project, config, hours in [(first, first_config, 3), (second, second_config, 5)]:
        fact = add_week_detail((actor, company, project, config), start)
        fact.work_type = "培训"
        fact.attendance_hours = hours
        fact.save(update_fields=["work_type", "attendance_hours"])
        report = OperatingWeeklyReport(project=project, week_start=start)
        result = calculate_report(report, include_cost_detail=True, include_calculation_rows=True)
        assert result["cost_complete"]
        line = result["cost_detail"]["rows"][0]
        assert line["amount"] == str(hours * 10) and line["cost_month"] is None
        assert result["calculation_detail"]["rows"][0]["cost"] == line["amount"]
        totals.append(Decimal(result["total_cost"]))
    assert totals == [30, 50]


def test_source_writes_require_permission_and_optimistic_version(data):
    actor, _, project, _ = data
    denied = User.objects.create_user(username="sources-denied")
    with pytest.raises(PermissionDenied):
        save_external_rate(
            denied,
            project.pk,
            person_type="兼职",
            pricing_method="计件",
            effective_from=date(2026, 10, 1),
            unit_rate="0.4",
        )
    row = save_external_rate(
        actor,
        project.pk,
        person_type="兼职",
        pricing_method="计件",
        effective_from=date(2026, 10, 1),
        unit_rate="0.4",
    )
    assert row.unit_rate == Decimal("0.4")
    with pytest.raises(HttpError) as conflict:
        save_external_rate(
            actor,
            project.pk,
            person_type="兼职",
            pricing_method="计件",
            effective_from=date(2026, 10, 1),
            unit_rate="0.5",
        )
    assert conflict.value.status_code == 409
    row.refresh_from_db()
    assert row.unit_rate == Decimal("0.4")


def test_calendar_is_explicit_and_rejects_unprivileged_user(data):
    actor, company, _, _ = data
    denied = User.objects.create_user(username="calendar-denied")
    with pytest.raises(PermissionDenied):
        save_calendar_day(
            denied, company_id=company.pk, day=date(2026, 10, 25), is_working_day=True
        )
    save_calendar_day(actor, company_id=company.pk, day=date(2026, 10, 25), is_working_day=True)
    result = company_calendar_projection(company.pk, date(2026, 10, 24), date(2026, 10, 25))
    assert result["days"] == {date(2026, 10, 25): True}
    assert result["missing_days"] == [date(2026, 10, 24)]


@pytest.mark.parametrize("work_type", ["标注", "有产值质检"])
def test_true_external_sources_compute_without_reusing_summary_or_old_source(data, work_type):
    actor, company, project, config = data
    start = date(2026, 10, 16)
    end = start + timedelta(days=6)
    trial = ProjectTrial.objects.create(project=project)
    revision = ProjectTrialResultRevision.objects.create(
        trial=trial, revision=1, result="SUCCESS", recorded_by=actor, recorded_at=timezone.now()
    )
    ProjectQuote.objects.create(
        project=project,
        is_legacy=False,
        status="SUCCEEDED",
        round=1,
        pricing_method="计件",
        unit_price=Decimal("1.06"),
        created_by=actor,
        submitted_by=actor,
        submitted_at=timezone.now(),
        trial_result_revision=revision,
    )
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=start,
        date_to=end,
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="SUCCEEDED",
    )
    common = dict(
        project=project,
        last_job=job,
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        business_key="1",
        person_key="external",
        person_name="甲",
        person_type="EXTERNAL",
        work_date=start,
        work_type=work_type,
        attendance_hours=8,
        settlement_hours=8,
        output_quantity=1000,
        normalized_fields={"有效产出量": "999"},
        effective_quantity=1000,
        trial_cost=50,
        raw_fields={"质检通过量": "1000", "外部人员类型": "外包"},
        missing_columns=["优秀绩效", "返修量"],
    )
    ProjectOutputFact.objects.create(source_record_key="1", **common)
    ProjectOutputFact.objects.create(source_record_key="summary", record_kind="SUMMARY", **common)
    old = {**common, "logical_source_id": "old", "effective_quantity": 900000}
    ProjectOutputFact.objects.create(source_record_key="old", **old)
    save_external_rate(
        actor,
        project.pk,
        person_type="外包",
        pricing_method="计件",
        effective_from=start,
        unit_rate="0.4",
    )
    for offset in range(7):
        save_calendar_day(
            actor,
            company_id=company.pk,
            day=start + timedelta(days=offset),
            is_working_day=offset < 5,
        )
    from modules.annotation.use_cases.operations.dashboard import summary
    from modules.annotation.use_cases.operations.unsubmitted import operating_week_preview

    preview = operating_week_preview(actor, project.pk, start)
    assert preview["automatic_quantity"] == preview["output_value"] == "999"
    assert preview["calculation_detail"]["rows"][0]["quantity"] == "999"
    assert (
        summary(actor, selected_date=start, project_ids=str(project.pk))["totals"]["value"]["value"]
        == "999"
    )
    report = OperatingWeeklyReport.objects.create(
        project=project,
        week_start=start,
        checked_quantity="1000",
        subsidy="20",
        extra_cost="10",
        deviation="无",
        measures="无",
        first_submitted_at=timezone.make_aware(datetime(2026, 10, 16)),
        created_by=actor,
        idempotency_key="report",
        request_digest="digest",
    )
    result = calculate_report(report)
    from modules.annotation.use_cases.operations.source_maintenance import list_operating_sources

    parameters = list_operating_sources(actor, project.pk)
    assert parameters["approved_quote"]["pricing_method"] == "计件"
    assert parameters["approved_quote"]["unit_price"] == Decimal("1.06")
    assert result["output_value"] == "1000"
    assert result["total_cost"] == "430"
    assert result["profit"] == "570"
    assert result["automatic_quantity"] == "999"
    assert result["cost_complete"] is True
    assert sum(Decimal(row["cost"]) for row in result["daily"]) == 430
    assert len(result["source_snapshot"]["facts"]) == 1
    from modules.annotation.models import AcceptanceBatch

    batch = AcceptanceBatch.objects.create(
        project=project,
        sequence=1,
        title="Accepted period",
        delivery_scope="Work",
        amount="100",
        period_start=start,
        period_end=start,
        status="ACCEPTED",
        recorded_by=actor,
    )
    accepted_result = calculate_report(report)
    assert accepted_result["automatic_quantity"] == "999"
    assert accepted_result["input_fingerprint"] == result["input_fingerprint"]
    batch.status = "VOIDED"
    batch.save(update_fields=["status"])
    assert calculate_report(report)["automatic_quantity"] == "999"
    report.checked_quantity = ""
    automatic = calculate_report(report)
    assert automatic["output_value"] == "999"
    from io import StringIO

    from django.core.management import call_command

    from modules.annotation.use_cases.operations.recalculation import operating_report_computation
    from modules.annotation.use_cases.operations.report_queries import report_result

    report.result = automatic
    report.calculation_status = "SUCCEEDED"
    report.calculation_version = report.desired_version
    report.save()
    detail = report_result(actor, report)
    assert detail["output_value"] == detail["calculation_detail"]["rows"][0]["quantity"] == "999"
    assert (
        summary(actor, selected_date=start, project_ids=str(project.pk))["totals"]["value"]["value"]
        == "999"
    )

    del report.result["source_snapshot"]["piecework_quantity_source"]
    report.result.update(automatic_quantity="1000", output_value="1000")
    report.save(update_fields=["result"])
    assert operating_report_computation(report)["calculation_status"] == "PENDING"
    assert (
        summary(actor, selected_date=start, project_ids=str(project.pk))["totals"]["value"]["value"]
        is None
    )
    audit = StringIO()
    call_command("preview_piecework_values", stdout=audit)
    assert ",自动,1000,999,1000,999,-1," in audit.getvalue()
    report.refresh_from_db()
    assert report.result["output_value"] == "1000"
    fact = ProjectOutputFact.objects.get(source_record_key="1", project=project)
    for fields, missing, expected in [
        ({"有效产出量": "0"}, [], "0"),
        ({"有效产出量": None}, [], "0"),
        ({"有效产出量": "  "}, [], "0"),
        ({"有效产出量": "bad"}, [], None),
        ({}, [], None),
        ({"有效产出量": "999"}, ["有效产出量"], None),
    ]:
        fact.normalized_fields = fields
        fact.missing_columns = missing
        fact.save(update_fields=["normalized_fields", "missing_columns"])
        computed = calculate_report(report, include_calculation_rows=True)
        assert computed["output_value"] == computed["automatic_quantity"] == expected
        assert computed["calculation_detail"]["rows"][0]["quantity"] == expected
        assert computed["value_complete"] == (expected is not None)
        if expected == "0":
            assert computed["profit"] == "-430"
            assert "missing:effective_quantity" not in computed["issues"]
    report.checked_quantity = "0"
    zero_value = calculate_report(report)
    assert "zero:value" not in zero_value["issues"]
    assert "zero:value" not in zero_value["warnings"]
    assert zero_value["value_complete"] is True
    report.checked_quantity = "1000"
    save_month_days(actor, project.pk, month=date(2026, 10, 1), required_days="20")
    assert calculate_report(report)["input_fingerprint"] != result["input_fingerprint"]


def test_calendar_change_invalidates_project_without_second_mapping(data):
    actor, company, project, _ = data
    report = OperatingWeeklyReport.objects.create(
        project=project,
        week_start=date(2026, 10, 16),
        created_by=actor,
        idempotency_key="unmapped-calendar",
        request_digest="calendar",
        first_submitted_at=timezone.now(),
    )
    previous = report.desired_version
    save_calendar_day(actor, company_id=company.pk, day=date(2026, 10, 20), is_working_day=True)
    report.refresh_from_db()
    assert report.desired_version == previous + 1


def test_automatic_calendar_does_not_guess_among_companies(data):
    from modules.organization.services import sole_calendar_company_id

    _, company, _, _ = data
    assert sole_calendar_company_id() == company.pk
    Organization.objects.create(
        organization_code="SECOND", organization_name="Second", organization_type="COMPANY"
    )
    assert sole_calendar_company_id() is None


def test_dashboard_previews_unsubmitted_week_without_writing_report(data):
    from modules.annotation.use_cases.operations.dashboard import summary

    actor, _, project, config = data
    start = date(2026, 10, 16)
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=start,
        date_to=start + timedelta(days=6),
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="SUCCEEDED",
    )
    ProjectOutputFact.objects.create(
        project=project,
        last_job=job,
        source_record_key="auto",
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        business_key="auto",
        person_key="external",
        person_name="甲",
        person_type="EXTERNAL",
        work_date=start,
        work_type="标注",
        attendance_hours=8,
        settlement_hours=8,
        trial_cost=0,
    )
    before = OperatingWeeklyReport.objects.count()
    result = summary(actor, selected_date=start, project_ids=str(project.pk))
    assert result["project_count"] == 1
    assert result["totals"]["value"]["confirmed"] is False
    assert OperatingWeeklyReport.objects.count() == before


def test_dashboard_custom_selection_cannot_escape_top_scope(data):
    from modules.annotation.use_cases.operations.dashboard import comparison

    actor, _, project, _ = data
    other = Project.objects.create(
        project_code="OTHER",
        project_name="Other",
        customer=project.customer,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        pm=project.pm,
    )
    with pytest.raises(HttpError) as error:
        comparison(
            actor, project_ids=str(project.pk), selected_project_ids=str(other.pk), mode="custom"
        )
    assert error.value.status_code == 422


def test_source_options_require_manager_not_unrelated_hr_organization_access(data):
    from modules.annotation.use_cases.operations.source_maintenance import operating_source_options

    actor, company, project, _ = data
    result = operating_source_options(actor)
    assert {"id": project.pk, "label": project.project_name} in result["projects"]
    assert {"id": company.pk, "label": company.organization_name} in result["companies"]
    assert (
        not {
            "normalized_quantity_fields",
            "quantity_units",
            "raw_quantity_fields",
            "external_type_fields",
        }
        & result.keys()
    )
    denied = User.objects.create_user(username="options-denied")
    with pytest.raises(PermissionDenied):
        operating_source_options(denied)


def test_project_parameters_include_scoped_editor_capability_and_choices(data):
    from modules.annotation.use_cases.operations.source_maintenance import list_operating_sources

    actor, _, project, _ = data
    result = list_operating_sources(actor, project.pk)
    assert result["can_manage"] is True
    assert result["approved_quote"] is None
    assert "兼职" in result["person_types"]
    assert set(result["pricing_methods"]) == {"包时", "计件"}


def test_project_parameter_reader_cannot_write_or_read_other_pm_project(data, settings):
    from django.http import Http404

    from granular_helpers import activate_granular_permissions, grant_operation
    from modules.annotation.use_cases.operations.source_maintenance import list_operating_sources

    actor, _, project, _ = data
    actor.is_superuser = False
    actor.save(update_fields=["is_superuser"])
    activate_granular_permissions()
    grant_operation(project.pm, "annotation.view_operating_reports", "self")
    assert list_operating_sources(actor, project.pk)["can_manage"] is False
    with pytest.raises(PermissionDenied):
        save_external_rate(
            actor,
            project.pk,
            person_type="兼职",
            pricing_method="计件",
            effective_from=date(2026, 10, 1),
            unit_rate="1",
        )
    from granular_helpers import create_ready_actor

    _, other_pm = create_ready_actor(settings, suffix="other-pricing-pm")
    Project.objects.filter(pk=project.pk).update(pm=other_pm)
    with pytest.raises(Http404):
        list_operating_sources(actor, project.pk)


def test_retired_mapping_endpoint_cannot_create_duplicate_config(data, client):
    from modules.iam.models import FeishuIdentity

    actor, _, project, config = data
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    response = client.put(
        f"/api/v1/annotation-projects/operating-sources/{project.pk}/mapping",
        data={"logical_source_id": config.logical_source_id, "source_version": config.version},
        content_type="application/json",
    )
    assert response.status_code in (404, 405)


def test_explicit_empty_graph_selections_do_not_fall_back_to_all_projects(data):
    from modules.annotation.use_cases.operations.dashboard import comparison, trend

    actor, _, project, _ = data
    assert (
        comparison(actor, mode="custom", project_ids=str(project.pk), selected_project_ids="")[
            "items"
        ]
        == []
    )
    assert (
        trend(actor, kind="day", selected_date=date(2026, 10, 16), project_ids="")["project_ids"]
        == []
    )


@pytest.mark.parametrize(
    "path",
    [
        "operations/summary",
        "operations/trend",
        "operations/comparison",
        "operations/comparison-periods",
        "operating-sources/options",
    ],
)
def test_dashboard_and_source_options_serialize_authorized_empty_data(data, client, path):
    actor, _, _, _ = data
    from modules.iam.models import FeishuIdentity

    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    response = client.get(
        "/api/v1/annotation-projects/" + path, {"kind": "day", "selected_date": "2026-10-16"}
    )
    assert response.status_code == 200, response.content


def test_calendar_api_requires_existing_source_manager(data, client):
    actor, company, _, _ = data
    from modules.iam.models import FeishuIdentity

    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    response = client.get(
        "/api/v1/organization/calendar-days",
        {"company_id": company.pk, "date_from": "2026-10-16", "date_to": "2026-10-22"},
    )
    assert response.status_code == 200, response.content
    assert len(response.json()["missing_days"]) == 7


def test_future_day_without_source_rows_contributes_zero_cost(data):
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo

    actor, company, project, config = data
    today = timezone.localdate(timezone.now(), timezone=ZoneInfo("Asia/Shanghai"))
    start = today - timedelta(days=(today.weekday() - 4) % 7)
    if today == start + timedelta(days=6):
        pytest.skip("No future day in the current business week")
    ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=start,
        date_to=today,
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="SUCCEEDED",
    )
    for offset in range(7):
        save_calendar_day(
            actor, company_id=company.pk, day=start + timedelta(days=offset), is_working_day=True
        )
    report = SimpleNamespace(
        pk=None,
        project=project,
        week_start=start,
        first_submitted_at=timezone.now(),
        checked_quantity=None,
        subsidy="0",
        extra_cost="0",
        version=0,
        desired_version=0,
    )
    result = calculate_report(report)
    assert next(row for row in result["daily"] if row["day"] == today.isoformat())["cost"] == "0"
    assert next(row for row in result["daily"] if row["day"] > today.isoformat())["cost"] == "0"


def test_inactive_project_is_excluded_but_manual_report_is_retained(data):
    from modules.annotation.use_cases.operations.dashboard import summary

    actor, _, project, _ = data
    other = Project.objects.create(
        project_code="MISSING",
        project_name="Missing source",
        customer=project.customer,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        pm=project.pm,
    )
    start = date(2026, 10, 16)
    OperatingWeeklyReport.objects.create(
        project=project,
        week_start=start,
        checked_quantity="100",
        subsidy="0",
        extra_cost="0",
        deviation="无",
        measures="无",
        first_submitted_at=timezone.now(),
        created_by=actor,
        idempotency_key="full-scope",
        request_digest="scope",
        desired_version=1,
        calculation_version=1,
        calculation_status="SUCCEEDED",
        result={
            "baseline_version": BASELINE,
            "output_value": "100",
            "total_cost": "50",
            "profit": "50",
            "value_complete": True,
            "cost_complete": True,
            "profit_complete": True,
            "issues": [],
        },
    )
    result = summary(actor, selected_date=start, project_ids=f"{project.pk},{other.pk}")
    assert result["project_count"] == 1
    assert result["totals"]["value"]["complete"] is True
    assert result["totals"]["value"]["value"] == "100"
    assert "missing:project_week_source" not in result["issues"]


def test_revoked_superuser_cannot_write_calendar_with_stale_actor(data):
    actor, company, _, _ = data
    User.objects.filter(pk=actor.pk).update(is_superuser=False)
    assert actor.is_superuser is True
    with pytest.raises(PermissionDenied):
        save_calendar_day(actor, company_id=company.pk, day=date(2026, 10, 26), is_working_day=True)


def test_unsubmitted_week_preview_has_no_fabricated_submission_or_database_write(data):
    from modules.annotation.use_cases.operations.access import current_week
    from modules.annotation.use_cases.operations.unsubmitted import (
        operating_unsubmitted,
        operating_week_preview,
    )

    actor, _, project, _ = data
    week = current_week()[0]
    add_week_detail(data, week)
    before = OperatingWeeklyReport.objects.count()
    preview = operating_week_preview(actor, project.pk, week)
    assert preview["id"] is None
    assert preview["first_submitted_at"] is None
    assert preview["quantity_unit"] == "小时"
    assert preview["reference_unit"] == "小时"
    assert preview["can_create"] is True
    assert preview["confirmation_status"] == "UNSUBMITTED"
    assert preview["lookups"]["first_submission_month"] is None
    historical = operating_week_preview(actor, project.pk, week - timedelta(days=7))
    assert historical["can_create"] is False
    listing = operating_unsubmitted(actor, project_id=project.pk)
    assert listing["total"] == 1
    assert OperatingWeeklyReport.objects.count() == before
    with pytest.raises(HttpError) as invalid:
        operating_week_preview(actor, project.pk, week + timedelta(days=1))
    assert invalid.value.status_code == 422


def test_unsubmitted_monthly_preview_does_not_guess_customer_month(data):
    from modules.annotation.use_cases.operations.access import current_week
    from modules.annotation.use_cases.operations.unsubmitted import operating_week_preview

    actor, _, project, _ = data
    trial = ProjectTrial.objects.create(project=project)
    revision = ProjectTrialResultRevision.objects.create(
        trial=trial, revision=1, result="SUCCESS", recorded_by=actor, recorded_at=timezone.now()
    )
    ProjectQuote.objects.create(
        project=project,
        is_legacy=False,
        status="SUCCEEDED",
        round=1,
        pricing_method="包月",
        unit_price=Decimal("1000"),
        created_by=actor,
        submitted_by=actor,
        submitted_at=timezone.now(),
        trial_result_revision=revision,
    )
    preview = operating_week_preview(actor, project.pk, current_week()[0])
    assert preview["output_value"] is None
    assert "missing:first_submission_month" in {item["code"] for item in preview["issues"]}
    assert preview["quantity_unit"] == "人月"
    assert preview["reference_unit"] == "小时"


def test_unsubmitted_api_uses_real_session_and_does_not_create_report(data, client):
    from modules.annotation.use_cases.operations.access import current_week
    from modules.iam.models import FeishuIdentity

    actor, _, project, _ = data
    add_week_detail(data, current_week()[0])
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    root = "/api/v1/annotation-projects/operations"
    response = client.get(root + "/unsubmitted")
    assert response.status_code == 200, response.content
    assert response.json()["total"] == 1
    response = client.get(f"{root}/projects/{project.pk}/weeks/{current_week()[0].isoformat()}")
    assert response.status_code == 200, response.content
    assert response.json()["first_submitted_at"] is None
    assert OperatingWeeklyReport.objects.count() == 0


@pytest.mark.parametrize("standard", ["available", "absent", "future", "blank_amount"])
def test_verified_employee_with_blank_source_type_uses_hr_role_cost(data, standard):
    from types import SimpleNamespace

    from modules.hr.models import Person
    from modules.payroll.models import PositionCostVersion

    actor, _, project, config = data
    person = Person.objects.get(employee_no="P-sources-manager")
    person.company = data[1]
    person.save(update_fields=["company"])
    person.position.company = data[1]
    person.position.save(update_fields=["company"])
    start = date(2026, 10, 16)
    if standard != "absent":
        PositionCostVersion.objects.create(
            position=person.position,
            position_name=person.position.position_name,
            effective_month=date(2026, 11 if standard == "future" else 10, 1),
            daily_cost=None if standard == "blank_amount" else Decimal("80"),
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
    ProjectOutputFact.objects.create(
        project=project,
        last_job=job,
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        source_record_key="known-internal",
        business_key="internal",
        person_key="employee",
        person=person,
        employee_no=person.employee_no,
        person_name=person.name,
        person_type="",
        work_date=start,
        work_type="标注",
        attendance_hours=8,
        settlement_hours=8,
    )
    report = SimpleNamespace(
        pk=None,
        project=project,
        week_start=start,
        first_submitted_at=None,
        checked_quantity=None,
        subsidy="0",
        extra_cost="0",
        version=0,
        desired_version=0,
    )
    result = calculate_report(report, include_calculation_rows=True)
    expected_cost = "80" if standard == "available" else None
    expected_month = "2026-10" if standard in {"available", "blank_amount"} else None
    assert result["total_cost"] == expected_cost
    assert result["cost_complete"] is (standard == "available")
    assert result["details"]["internal_cost"]["value"] == expected_cost
    assert result["calculation_detail"]["rows"][0]["cost_effective_month"] == expected_month
    # Preview serialization is not proof that JSONField publication succeeds.
    from modules.annotation import services
    from modules.annotation.operating_unsubmitted_schemas import OperatingUnsubmittedPage

    preview = services.operating_unsubmitted(
        actor, project_id=project.pk, start=start, end=start + timedelta(days=6)
    )
    assert OperatingUnsubmittedPage.model_validate(preview).total == 1

    saved = OperatingWeeklyReport.objects.create(
        project=project,
        week_start=start,
        first_submitted_at=timezone.now(),
        created_by=actor,
        checked_quantity="8",
        subsidy="0",
        extra_cost="0",
        idempotency_key="persist-role-cost",
        request_digest="persist-role-cost",
    )
    assert services.recalculate_operating_report(saved.pk, 1) == "SUCCEEDED"
    saved.refresh_from_db()
    assert saved.result["source_snapshot"]["role_costs"][
        f"{person.position_id}:{person.company_id}:2026-10"
    ][0] == (expected_month + "-01" if expected_month else None)
    assert saved.result["total_cost"] == expected_cost


def test_unsubmitted_search_matches_explicit_historical_week_dates(data):
    from modules.annotation.use_cases.operations.unsubmitted import operating_unsubmitted

    actor, _, project, _ = data
    add_week_detail(data, date(2026, 10, 16))
    from datetime import UTC, datetime

    from modules.annotation.models import ProjectStatusHistory

    Project.objects.filter(pk=project.pk).update(created_at=datetime(2026, 10, 1, tzinfo=UTC))
    event = ProjectStatusHistory.objects.create(
        project=project, from_status="OPERATING", to_status="OPERATING"
    )
    ProjectStatusHistory.objects.filter(pk=event.pk).update(
        changed_at=datetime(2026, 10, 16, tzinfo=UTC)
    )
    result = operating_unsubmitted(actor, project_id=project.pk, search="2026-10-16 ~ 2026-10-22")
    assert result["total"] == 1
    assert result["items"][0]["week_start"] == date(2026, 10, 16)
    result = operating_unsubmitted(actor, project_id=project.pk, search="2026-10-22")
    assert result["total"] == 1
    assert result["items"][0]["week_end"] == date(2026, 10, 22)


@pytest.mark.parametrize("change", ["partial_delete", "delete_job"])
def test_output_deletion_dependency_invalidates_even_when_status_is_unchanged(data, change):
    actor, _, project, config = data
    start = date(2026, 10, 16)
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=start,
        date_to=start + timedelta(days=6),
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="SUCCEEDED",
        deletion_status="PENDING_VERIFICATION",
    )
    report = OperatingWeeklyReport.objects.create(
        project=project,
        week_start=start,
        checked_quantity="100",
        subsidy="0",
        extra_cost="0",
        deviation="无",
        measures="无",
        first_submitted_at=timezone.now(),
        created_by=actor,
        idempotency_key="delete-dependency",
        request_digest="delete-dependency",
        desired_version=1,
        calculation_version=1,
        calculation_status="SUCCEEDED",
    )
    if change == "partial_delete":
        job.deleted_count = 1
        job.save(update_fields=["deleted_count"])
    else:
        # Preserve the pre-save snapshot on the same instance before its deletion.
        job.save(update_fields=["dispatch_status"])
        report.refresh_from_db()
        assert report.desired_version == 1
        job.delete()
    report.refresh_from_db()
    assert report.desired_version == 2
    assert report.calculation_status == "PENDING"


def test_source_event_creates_historical_unsubmitted_issue_after_commit_only(
    data, django_capture_on_commit_callbacks
):
    from modules.annotation.use_cases.operations.work_items import operating_issues

    actor, _, project, config = data
    day = date(2025, 1, 5)
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=day,
        date_to=day,
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="RUNNING",
    )
    ProjectOutputFact.objects.create(
        project=project,
        last_job=job,
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        source_record_key="historical-work",
        business_key="historical",
        person_key="external",
        person_name="甲",
        person_type="EXTERNAL",
        work_date=day,
    )
    from modules.annotation.models import ProjectWorkItem

    with django_capture_on_commit_callbacks(execute=True):
        job.status = "SUCCEEDED"
        job.save(update_fields=["status"])
        assert not ProjectWorkItem.objects.filter(
            source_key=f"operating:{project.pk}:2025-01-03"
        ).exists()
    item = ProjectWorkItem.objects.get(source_key=f"operating:{project.pk}:2025-01-03")
    assert item.status == "OPEN"
    assert OperatingWeeklyReport.objects.count() == 0
    issue = next(row for row in operating_issues(actor)["items"] if row["id"] == item.pk)
    assert issue["can_create"] is True
    assert issue["target_url"] == f"/workbench/projects/{project.pk}/weeks/2025-01-03"
    with django_capture_on_commit_callbacks(execute=True):
        job.deleted_count = 1
        job.save(update_fields=["deleted_count"])
    assert (
        ProjectWorkItem.objects.filter(source_key=f"operating:{project.pk}:2025-01-03").count() == 1
    )


def test_missed_friday_reminders_recover_once_in_current_week(data):
    from datetime import UTC, datetime

    from modules.annotation.models import ProjectWorkItem
    from modules.annotation.use_cases.operations import work_items

    _, _, project, _ = data
    add_week_detail(data, date(2026, 10, 30))
    project.status = "OPERATING"
    project.save(update_fields=["status"])
    now = datetime(2026, 11, 2, 2, 0, tzinfo=UTC)
    assert work_items.recover_operating_weekly_reminders(now=now, limit=1) == 2
    assert work_items.recover_operating_weekly_reminders(now=now, limit=1) == 0
    assert set(
        ProjectWorkItem.objects.filter(project=project).values_list("source_key", flat=True)
    ) == {f"operating:{project.pk}:2026-10-30", f"staffing:{project.pk}:2026-10-30"}
    assert OperatingWeeklyReport.objects.count() == 0


def test_recovery_skips_covered_weeks_before_limiting_distinct_candidates(data):
    from modules.annotation.models import ProjectWorkItem
    from modules.annotation.use_cases.operations import work_items

    actor, _, project, config = data
    first = date(2025, 1, 3)  # Friday
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=first,
        date_to=first + timedelta(days=27),
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="SUCCEEDED",
    )
    ProjectOutputFact.objects.bulk_create(
        [
            ProjectOutputFact(
                project=project,
                last_job=job,
                logical_source_id=config.logical_source_id,
                source_version=config.version,
                source_record_key=str(offset),
                business_key=str(offset),
                person_key="external",
                work_date=first + timedelta(days=offset),
            )
            for offset in range(28)
        ]
    )
    OperatingWeeklyReport.objects.create(
        project=project, week_start=first, first_submitted_at=timezone.now(), created_by=actor
    )
    for week, source in [(1, "OUTPUT_FACT"), (2, "PROJECT_PAYMENT")]:
        ProjectWorkItem.objects.create(
            project=project,
            kind="OPERATING_RECONCILE",
            source_key=f"operating:{project.pk}:{first + timedelta(weeks=week)}",
            evidence={"source": source},
        )
    assert work_items.ensure_operating_source_work_items(project.pk, limit=1) == 1
    assert (
        ProjectWorkItem.objects.get(
            source_key=f"operating:{project.pk}:{first + timedelta(weeks=2)}"
        ).evidence["source"]
        == "OUTPUT_FACT"
    )
    assert work_items.ensure_operating_source_work_items(limit=1) == 1
    assert work_items.ensure_operating_source_work_items(limit=1) == 0
    assert ProjectWorkItem.objects.filter(project=project).count() == 3


def test_missing_source_work_item_recovery_progresses_bounded_batches(data):
    from modules.annotation.models import ProjectWorkItem
    from modules.annotation.use_cases.operations import work_items

    actor, _, project, config = data
    for key, day in [("first", date(2025, 1, 5)), ("second", date(2025, 1, 12))]:
        job = ProjectOutputSyncJob.objects.create(
            project=project,
            actor=actor,
            date_from=day,
            date_to=day,
            source_version=config.version,
            logical_source_id=config.logical_source_id,
            status="SUCCEEDED",
        )
        ProjectOutputFact.objects.create(
            project=project,
            last_job=job,
            logical_source_id=config.logical_source_id,
            source_version=config.version,
            source_record_key=key,
            business_key=key,
            person_key="external",
            person_name="甲",
            person_type="EXTERNAL",
            work_date=day,
        )
    assert work_items.ensure_operating_source_work_items(limit=1) == 1
    assert work_items.ensure_operating_source_work_items(limit=1) == 1
    assert work_items.ensure_operating_source_work_items(limit=1) == 0
    assert ProjectWorkItem.objects.filter(project=project, kind="OPERATING_RECONCILE").count() == 2
    assert OperatingWeeklyReport.objects.count() == 0


def test_source_generated_unsubmitted_issue_closes_only_with_verified_absence_and_reopens(
    data, django_capture_on_commit_callbacks
):
    from modules.annotation.models import ProjectWorkItem
    from modules.annotation.use_cases.operations import work_items

    actor, _, project, config = data
    week = date(2025, 1, 3)
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=week,
        date_to=week + timedelta(days=6),
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="SUCCEEDED",
        deletion_status="PENDING_VERIFICATION",
    )

    def make_fact():
        return ProjectOutputFact.objects.create(
            project=project,
            last_job=job,
            logical_source_id=config.logical_source_id,
            source_version=config.version,
            source_record_key="changing-presence",
            business_key="changing-presence",
            person_key="external",
            person_name="甲",
            person_type="EXTERNAL",
            work_date=week,
        )

    fact = make_fact()
    assert work_items.ensure_operating_source_work_items(project.pk) == 1
    item = ProjectWorkItem.objects.get(source_key=f"operating:{project.pk}:{week}")
    with django_capture_on_commit_callbacks(execute=True):
        fact.delete()
        job.deleted_count = 1
        job.save(update_fields=["deleted_count"])
    item.refresh_from_db()
    assert item.status == "OPEN"
    assert "source_absence_unverified" in str(item.evidence)
    with django_capture_on_commit_callbacks(execute=True):
        job.deletion_status = "VERIFIED"
        job.save(update_fields=["deletion_status"])
    item.refresh_from_db()
    assert item.status == "DONE"
    assert item.evidence["resolution"] == "NO_LONGER_APPLICABLE"
    assert item.completed_at is not None
    with django_capture_on_commit_callbacks(execute=True):
        make_fact()
        job.deletion_status = "PENDING_VERIFICATION"
        job.save(update_fields=["deletion_status"])
    item.refresh_from_db()
    assert item.status == "OPEN"
    assert item.completed_at is None
    assert ProjectWorkItem.objects.filter(source_key=item.source_key).count() == 1
    assert OperatingWeeklyReport.objects.count() == 0


def test_unconfigured_trial_and_legacy_project_changes_do_not_dispatch_source_work(
    data, django_capture_on_commit_callbacks
):
    _, _, project, _ = data
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        Project.objects.create(
            project_code="NEW-TRIAL",
            project_name="Unconfigured trial",
            customer=project.customer,
            pm=project.pm,
            is_legacy=False,
            project_origin="HISTORICAL_IMPORT",
        )
        Project.objects.create(
            project_code="OLD-SKELETON",
            project_name="Old skeleton",
            customer=project.customer,
            pm=project.pm,
            is_legacy=True,
        )
    assert callbacks == []


def test_current_week_reminder_does_not_reopen_without_actual_new_source(data):
    from datetime import UTC, datetime

    from modules.annotation.models import ProjectWorkItem
    from modules.annotation.use_cases.operations.work_items import (
        recover_operating_weekly_reminders,
    )

    _, _, project, _ = data
    project.status = "OPERATING"
    project.save(update_fields=["status"])
    week = date(2026, 10, 30)
    item = ProjectWorkItem.objects.create(
        project=project,
        source_key=f"operating:{project.pk}:{week}",
        kind="OPERATING_RECONCILE",
        title="已无来源",
        status="DONE",
        completed_at=timezone.now(),
        evidence={
            "source": "OUTPUT_FACT",
            "week_start": str(week),
            "resolution": "NO_LONGER_APPLICABLE",
        },
    )
    assert recover_operating_weekly_reminders(now=datetime(2026, 11, 2, 2, 0, tzinfo=UTC)) == 0
    item.refresh_from_db()
    assert item.status == "DONE"
    assert item.completed_at is not None
    assert not item.evidence.get("weekly_reminder")


@pytest.mark.parametrize(
    "error_date,expected",
    [("2026-10-20", False), ("2026-10-24", True), ("bad-date", True), ("任务说明", True)],
)
def test_partial_sync_coverage_is_local_to_current_week(data, error_date, expected):
    from types import SimpleNamespace

    from modules.annotation.models import ProjectOutputError
    from modules.annotation.use_cases.operations.sources import load_report_sources

    actor, _, project, config = data
    config.locator = {"kind": "SHEETS"}
    config.save(update_fields=["locator"])
    start = date(2026, 10, 23)
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=date(2026, 10, 16),
        date_to=start + timedelta(days=6),
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="PARTIAL",
        error_count=1,
        frozen_source={"locator": {"kind": "SHEETS"}},
    )
    raw = {"日期": error_date}
    if error_date != "任务说明":
        raw["姓名"] = "测试人员"
    ProjectOutputError.objects.create(job=job, row_index=1, code="invalid_row", raw_fields=raw)
    source = load_report_sources(
        SimpleNamespace(
            project=project,
            week_start=start,
            first_submitted_at=None,
            pk=None,
            version=0,
            desired_version=0,
        )
    )
    assert ("incomplete:output_date_coverage" in source["issues"]) is expected


def _week_source(data, start):
    from types import SimpleNamespace

    actor, _, project, config = data
    common = dict(
        project=project,
        actor=actor,
        date_from=start,
        date_to=start + timedelta(days=6),
        source_version=config.version,
        logical_source_id=config.logical_source_id,
    )
    report = SimpleNamespace(
        project=project,
        week_start=start,
        first_submitted_at=None,
        pk=None,
        version=0,
        desired_version=0,
    )
    return common, report


def test_later_row_failure_revokes_successful_coverage_and_replacement_restores_it(data):
    from modules.annotation.use_cases.operations.sources import load_report_sources

    common, report = _week_source(data, date(2026, 10, 16))
    ProjectOutputSyncJob.objects.create(**common, status="SUCCEEDED")
    assert "incomplete:output_date_coverage" not in load_report_sources(report)["issues"]
    # Every row of the window failed validation: the source was read and its
    # data problem must keep blocking the earlier import (2.15.0 §8).
    ProjectOutputSyncJob.objects.create(**common, status="FAILED", error_code="row_errors")
    assert "incomplete:output_date_coverage" in load_report_sources(report)["issues"]
    ProjectOutputSyncJob.objects.create(**common, status="SUCCEEDED")
    assert "incomplete:output_date_coverage" not in load_report_sources(report)["issues"]


@pytest.mark.parametrize(
    "status,error_code",
    [
        ("FAILED", "feishu_unavailable"),
        ("FAILED", "retry_exhausted"),
        ("FAILED", "permission_denied"),
        ("QUEUED", "feishu_rate_limited"),
        ("RUNNING", ""),
        ("PENDING_APPROVAL", ""),
        ("REJECTED", ""),
        ("CANCELED", "source_changed"),
    ],
)
def test_unread_refresh_keeps_the_last_successful_import(data, status, error_code):
    from modules.annotation.use_cases.operations.sources import (
        RETAINED_OUTPUT,
        load_report_sources,
    )

    start = date(2026, 10, 16)
    common, report = _week_source(data, start)
    ProjectOutputSyncJob.objects.create(**common, status="SUCCEEDED")
    # The later one-day read imported this row; the week read covers the rest.
    fact = add_week_detail(data, start)
    blocking = {"incomplete:output_date_coverage", "stale:output_fact"}
    before = load_report_sources(report)
    assert not blocking & set(before["issues"])
    assert RETAINED_OUTPUT not in before["warnings"]

    failed = ProjectOutputSyncJob.objects.create(**common, status=status, error_code=error_code)
    source = load_report_sources(report)
    assert not blocking & set(source["issues"])
    assert [row.source_id for row in source["inputs"]] == [fact.pk]
    assert {RETAINED_OUTPUT, "incomplete:latest_output_sync"} <= set(source["warnings"])
    days = [str(start + timedelta(days=offset)) for offset in range(7)]
    assert source["retained_context"] == {
        "count": 7,
        "dates": days,
        "job_ids": [failed.pk],
        "job_id": failed.pk,
    }
    # The failed refresh changes the input snapshot, so the week is recalculated
    # once the source recovers instead of treating the failure as caught up.
    assert source["snapshot"]["jobs"] != before["snapshot"]["jobs"]


def test_unread_refresh_without_an_earlier_import_keeps_blocking(data):
    from modules.annotation.use_cases.operations.sources import (
        RETAINED_OUTPUT,
        load_report_sources,
    )

    start = date(2026, 10, 16)
    common, report = _week_source(data, start)
    imported = ProjectOutputSyncJob.objects.create(
        **{**common, "date_to": start}, status="SUCCEEDED"
    )
    failed = ProjectOutputSyncJob.objects.create(
        **common, status="FAILED", error_code="feishu_unavailable"
    )
    source = load_report_sources(report)
    # Only the first day was ever read; the other six stay missing data.
    assert "incomplete:output_date_coverage" in source["issues"]
    assert source["coverage_context"]["dates"] == [
        str(start + timedelta(days=offset)) for offset in range(1, 7)
    ]
    assert source["coverage_context"]["job_id"] == failed.pk
    assert source["retained_context"]["dates"] == [str(start)]
    assert RETAINED_OUTPUT in source["warnings"]
    assert imported.pk not in source["retained_context"]["job_ids"]


def test_unsubmitted_calculation_rows_are_authorized_and_omitted_from_lists(data, settings):
    from django.http import Http404

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.annotation.use_cases.operations.unsubmitted import (
        operating_unsubmitted,
        operating_week_preview,
    )

    actor, _, project, config = data
    start = date(2026, 10, 16)
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=start,
        date_to=start + timedelta(days=6),
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="SUCCEEDED",
    )
    fact = ProjectOutputFact.objects.create(
        project=project,
        last_job=job,
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        source_record_key="detail",
        business_key="detail",
        person_key="detail",
        person_name="只读展示",
        person_type="INTERNAL",
        employee_no="test-001",
        work_date=start,
        raw_fields={"secret": "never-return"},
    )
    before = OperatingWeeklyReport.objects.count()
    detail = operating_week_preview(actor, project.pk, start)
    assert detail["first_submitted_at"] is None
    assert detail["calculation_detail"]["rows"][0]["source_id"] == fact.pk
    assert "never-return" not in str(detail)
    listing = operating_unsubmitted(
        actor, project_id=project.pk, start=start, end=start + timedelta(days=6)
    )
    assert listing["items"][0]["calculation_detail"]["rows"] == []
    assert OperatingWeeklyReport.objects.count() == before
    actor.is_superuser = False
    actor.save(update_fields=["is_superuser"])
    activate_granular_permissions()
    grant_operation(project.pm, "annotation.view_operating_reports", "self")
    _, foreign_pm = create_ready_actor(settings, suffix="calculation-foreign")
    Project.objects.filter(pk=project.pk).update(pm=foreign_pm)
    with pytest.raises(Http404):
        operating_week_preview(actor, project.pk, start)


def test_dashboard_only_creates_preview_for_actual_output_weeks(data):
    from modules.annotation.use_cases.operations.dashboard import _period_reports
    from modules.annotation.use_cases.operations.periods import DateRange

    actor, _, project, config = data
    start = date(2026, 10, 16)
    end = date(2026, 10, 29)
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=start,
        date_to=end,
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        status="SUCCEEDED",
    )
    # Successful empty sync is not an output project or an invented weekly report.
    assert _period_reports([project], DateRange(start, end), calculator=lambda _: {}) == []
    ProjectOutputFact.objects.create(
        project=project,
        last_job=job,
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        source_record_key="scope",
        business_key="scope",
        person_key="scope",
        work_date=start,
        record_kind="DETAIL",
        settlement_hours=0,
    )
    calls = []

    def calculate(report):
        calls.append(report.week_start)
        return {"issues": ["missing:approved_quote"]}

    rows = _period_reports([project], DateRange(start, end), calculator=calculate)
    assert len(rows) == 1 and calls == [start]
    assert rows[0].result["issues"] == ["missing:approved_quote"]


def test_trial_source_needs_no_quote_and_uses_position_cost_for_trial_rows_only(data):
    from types import SimpleNamespace

    from modules.payroll.models import PositionCostVersion

    actor, _, project, config = data
    person = project.pm
    person.company = data[1]
    person.save(update_fields=["company"])
    person.position.company = data[1]
    person.position.save(update_fields=["company"])
    person.person_type = "INTERNAL"
    person.save(update_fields=["person_type"])
    project.status = "TRIAL"
    project.save(update_fields=["status"])
    PositionCostVersion.objects.create(
        position=person.position,
        position_name=person.position.position_name,
        effective_month=date(2026, 10, 1),
        daily_cost=Decimal(80),
    )
    start = date(2026, 10, 23)
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=start,
        date_to=start + timedelta(days=6),
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="SUCCEEDED",
    )
    for key, hours in [("试标", 4), ("培训", 100)]:
        ProjectOutputFact.objects.create(
            project=project,
            last_job=job,
            logical_source_id=config.logical_source_id,
            source_version=config.version,
            source_record_key=key,
            business_key=key,
            person_key=key,
            person=person,
            person_type="INTERNAL",
            person_name="试标人员",
            work_type=key,
            work_date=start,
            attendance_hours=hours,
            missing_columns=["项目结算工时"],
        )
    report = SimpleNamespace(
        pk=None,
        project=project,
        week_start=start,
        first_submitted_at=None,
        checked_quantity=None,
        subsidy=None,
        extra_cost=None,
        version=0,
        desired_version=0,
    )
    result = calculate_report(report, include_calculation_rows=True, include_cost_detail=True)
    assert result["output_value"] == "0"
    assert result["total_cost"] == "40"
    assert result["automatic_quantity"] == "4"
    assert result["issues"] == []
    assert result["calculation_detail"]["trial_only"] is True
    assert result["calculation_detail"]["status"] == "COMPLETE"
    assert len(result["calculation_detail"]["rows"]) == 1
    assert result["cost_detail"]["rows"][0]["hourly_cost"] == "10"


def test_custom_frozen_type_cost_and_display_are_stable_after_registry_rename(data):
    from types import SimpleNamespace

    from modules.annotation.models.operating_sources import OperatingExternalRate
    from modules.annotation.use_cases.operations.sources import load_report_sources
    from modules.annotation.use_cases.output_person_type_registry import registry_snapshot
    from modules.annotation.use_cases.output_person_type_settings import (
        create_output_person_type,
        update_output_person_type,
    )

    actor, _, project, config = data
    item = create_output_person_type(
        actor, name="自定义供应商", aliases=[], registry_version=registry_snapshot()["version"]
    )
    fact = add_week_detail(data, date(2026, 10, 16))
    fact.person = None
    fact.person_type = "自定义供应商"
    fact.person_type_snapshot = {
        "revision": registry_snapshot()["version"],
        "source_kind": "external",
        "reason": "",
        "type_code": item["code"],
        "billing_key": item["billing_key"],
        "type_name": item["name"],
    }
    fact.attendance_hours = 8
    fact.save()
    report = SimpleNamespace(
        pk=None,
        project=project,
        project_id=project.pk,
        week_start=fact.work_date,
        first_submitted_at=None,
        checked_quantity=None,
        subsidy=None,
        extra_cost=None,
        version=0,
        desired_version=0,
    )
    missing = calculate_report(report, include_calculation_rows=True)
    assert missing["total_cost"] is None
    assert "missing:external_rate" in missing["issues"]
    OperatingExternalRate.objects.create(
        project=project,
        person_type=item["billing_key"],
        pricing_method="包时",
        effective_from=fact.work_date,
        unit_rate=25,
        updated_by=actor,
    )
    original = calculate_report(report, include_calculation_rows=True)
    assert original["total_cost"] == "200"
    assert original["calculation_detail"]["rows"][0]["external_person_type"] == "自定义供应商"
    update_output_person_type(
        actor,
        item["id"],
        name="改名供应商",
        aliases=[],
        notes="",
        enabled=False,
        version=item["version"],
        registry_version=registry_snapshot()["version"],
    )
    later = calculate_report(report, include_calculation_rows=True)
    assert later["input_fingerprint"] == original["input_fingerprint"]
    assert later["total_cost"] == original["total_cost"]
    assert later["calculation_detail"]["rows"][0]["external_person_type"] == "自定义供应商"
    fact.person_type_snapshot = {}
    fact.save()
    assert "person_type_classifications" not in load_report_sources(report)["snapshot"]


def test_calendar_batch_save_atomic_success_and_version_conflict_rollback(data, client):
    from datetime import date

    from modules.audit.models import BusinessOperation
    from modules.iam.models import FeishuIdentity
    from modules.organization.models import CompanyCalendarDay

    actor, company, _, _ = data
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()

    res = client.put(
        "/api/v1/organization/calendar-days/batch",
        {
            "company_id": company.pk,
            "items": [
                {"day": "2026-10-16", "is_working_day": True, "version": None},
                {"day": "2026-10-17", "is_working_day": False, "version": None},
                {"day": "2026-10-18", "is_working_day": False, "version": None},
            ],
        },
        content_type="application/json",
    )
    assert res.status_code == 200, res.content
    payload = res.json()
    assert payload["saved"] == 3
    assert [item["version"] for item in payload["items"]] == [1, 1, 1]
    assert BusinessOperation.objects.filter(action="company_calendar.batch_saved").count() == 1

    # Conflict on one item rolls back the entire batch atomically.
    conflict = client.put(
        "/api/v1/organization/calendar-days/batch",
        {
            "company_id": company.pk,
            "items": [
                {"day": "2026-10-16", "is_working_day": False, "version": 1},
                {"day": "2026-10-17", "is_working_day": True, "version": 99},
                {"day": "2026-10-19", "is_working_day": True, "version": None},
            ],
        },
        content_type="application/json",
    )
    assert conflict.status_code == 409
    assert "2026-10-17" in conflict.json()["detail"]
    assert (
        CompanyCalendarDay.objects.get(company=company, day=date(2026, 10, 16)).is_working_day
        is True
    )
    assert not CompanyCalendarDay.objects.filter(company=company, day=date(2026, 10, 19)).exists()
