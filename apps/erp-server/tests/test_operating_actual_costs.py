from datetime import UTC, date, datetime, time

import pytest

import test_finance_approval_records as finance_fixtures
import test_project_cost_profit as project_fixtures
from modules.annotation import services
from modules.annotation.models import (
    PartTimeApprovalCost,
    PartTimeApprovalCostProcessing,
    Project,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    ProjectRequirement,
    ProjectTrialResultRevision,
)
from modules.annotation.use_cases.operations.actual_costs import actual_costs
from modules.annotation.use_cases.operations.periods import DateRange
from modules.integration.models import FinanceApprovalRecord
from modules.payroll import services as payroll
from test_part_time_settlement_cost import approved

pytestmark = pytest.mark.django_db
configure = finance_fixtures.configure
config = finance_fixtures.config
costs = project_fixtures.costs
OCTOBER = date(2026, 10, 1)
NOVEMBER = date(2026, 11, 1)
PROCESSING_ISSUE = {"incomplete:approval_cost_processing"}


def stamp(day):
    return int(datetime.combine(day, time(), UTC).timestamp() * 1000)


def test_reprocessing_withholds_stale_cost_until_current_generation_adopts_it(config, monkeypatch):
    record = approved(config, monkeypatch, application={"source_end_time": stamp(OCTOBER)})
    project = record.project
    generation = record.approved_generation
    period = DateRange(OCTOBER, NOVEMBER)
    services.ensure_part_time_approval_cost(record.pk, generation=generation)
    fact = PartTimeApprovalCost.objects.get(record=record)
    assert actual_costs([project], period)[project.pk, OCTOBER].known == 10000

    snapshot = record.approved_snapshot
    snapshot["application"]["source_end_time"] = stamp(NOVEMBER)
    FinanceApprovalRecord.objects.filter(pk=record.pk).update(
        approved_snapshot=snapshot, approved_generation=generation + 1
    )

    def assert_withheld():
        result = actual_costs([project], period)
        for month in (OCTOBER, NOVEMBER):
            unit = result[project.pk, month]
            assert (unit.known, unit.company, unit.issues) == (0, 0, PROCESSING_ISSUE)

    assert_withheld()  # Previous generation succeeded; current generation has not run.
    services.ensure_part_time_approval_cost(record.pk, generation=generation + 1)
    marker = PartTimeApprovalCostProcessing.objects.get(record=record)
    assert (marker.state, marker.error_code) == ("FAILED", "part_time_cost_conflict")
    assert_withheld()
    marker.delete()
    assert_withheld()

    snapshot["application"]["source_end_time"] = stamp(OCTOBER)
    FinanceApprovalRecord.objects.filter(pk=record.pk).update(
        approved_snapshot=snapshot, approved_generation=generation + 2
    )
    for _ in range(2):
        services.ensure_part_time_approval_cost(record.pk, generation=generation + 2)
    adopted = PartTimeApprovalCost.objects.get(record=record)
    assert (adopted.pk, adopted.generation) == (fact.pk, generation)
    result = actual_costs([project], period)
    assert set(result) == {(project.pk, OCTOBER)}
    unit = result[project.pk, OCTOBER]
    assert (unit.known, unit.company, unit.issues) == (10000, 0, set())


@pytest.fixture
def failed_trial(costs):
    actor, _, project, _, _ = costs
    project.requirement = ProjectRequirement.objects.create(
        name="试标需求",
        customer=project.customer,
        business_type="标注",
        pricing_method="包时",
        status="AVAILABLE",
        is_legacy=False,
    )
    project.project_origin = "NATIVE"
    project.save(update_fields=["requirement", "project_origin"])
    ProjectTrialResultRevision.objects.create(
        trial=project.trial,
        revision=2,
        result="FAILURE",
        failure_reason="客户未通过",
        recorded_at=datetime(2026, 10, 17, tzinfo=UTC),
        recorded_by=actor,
    )
    return project


def test_failed_trial_moves_only_approved_payments_in_window_to_company(
    failed_trial, settings, config, monkeypatch
):
    settings.FEISHU_ALLOWED_TENANT_KEYS = [finance_fixtures.TENANT]
    for day in (15, 16, 17, 18):  # 上海自然日含首尾，区间外保留在项目。
        work_day = date(2026, 10, day)
        record = approved(
            config,
            monkeypatch,
            project=failed_trial,
            instance=f"trial-{day}",
            application={"source_end_time": stamp(work_day)},
        )
        services.ensure_part_time_approval_cost(record.pk, generation=record.approved_generation)
        unit = actual_costs([failed_trial], DateRange(work_day, work_day))[failed_trial.pk, OCTOBER]
        assert (unit.known, unit.company) == ((0, 10000) if day in (16, 17) else (10000, 0))
        assert unit.issues == (
            {"missing:approved_pay", "missing:external_settlement"} if day == 16 else set()
        )


def add_hours(job, person, day):
    ProjectOutputFact.objects.create(
        project=job.project,
        logical_source_id=job.logical_source_id,
        source_version=job.source_version,
        last_job=job,
        source_record_key=str(day),
        business_key=str(day),
        person=person,
        person_key=person.employee_no,
        person_type="INTERNAL",
        work_date=date(2026, 10, day),
        work_type="试标",
        attendance_hours=8,
    )


@pytest.mark.parametrize("basis", ["monthly", "daily"])
def test_approved_salary_uses_all_person_hours_and_only_trial_window_days(
    costs, failed_trial, monkeypatch, basis
):
    actor, person, project, _, _ = costs
    job = ProjectOutputSyncJob.objects.get(project=project)
    for day in (15, 17, 18):
        add_hours(job, person, day)  # Fixture already supplies eight hours on Oct 16.
    other = Project.objects.create(
        project_code="OTHER",
        project_name="其他项目",
        customer=project.customer,
    )
    source = ProjectOutputConfiguration.objects.create(
        project=other,
        logical_source_id="other-source",
        updated_by=actor,
    )
    other_job = ProjectOutputSyncJob.objects.create(
        project=other,
        actor=actor,
        date_from=OCTOBER,
        date_to=date(2026, 10, 31),
        logical_source_id=source.logical_source_id,
        source_version=source.version,
    )
    for day in (16, 31):
        add_hours(other_job, person, day)

    def approved_pay(person_ids, months):
        assert person_ids == {person.pk} and months == [OCTOBER]
        if basis == "monthly":
            return {"status": "AVAILABLE", "monthly": {(person.pk, OCTOBER): 480}, "daily": {}}
        daily = {(person.pk, date(2026, 10, day)): 160 for day in (15, 16, 17, 18)}
        return {"status": "AVAILABLE", "monthly": {}, "daily": daily}

    monkeypatch.setattr(payroll, "approved_pay_facts", approved_pay)
    for day in (15, 16, 17, 18):
        work_day = date(2026, 10, day)
        unit = actual_costs([failed_trial], DateRange(work_day, work_day))[project.pk, OCTOBER]
        amount = 80 if basis == "monthly" or day == 16 else 160
        assert (unit.known, unit.company) == ((0, amount) if day in (16, 17) else (amount, 0))
        assert unit.issues == ({"missing:external_settlement"} if day == 16 else set())


def test_outsourcing_and_unavailable_salary_stay_incomplete_despite_configured_rates(costs):
    _, _, project, _, report = costs
    unit = actual_costs([project], DateRange(report.week_start, report.week_start))[
        project.pk, OCTOBER
    ]
    assert unit.activity
    assert (unit.known, unit.company) == (0, 0)
    assert unit.issues == {"missing:external_settlement", "missing:approved_pay"}
