from datetime import UTC, date, datetime
from decimal import Decimal
from fractions import Fraction

import pytest
from django.utils import timezone
from tests.test_operating_sources_db import data as operating_data  # noqa: F401

from modules.annotation.use_cases.operations.aggregation import OutputInput, internal_output_cost
from modules.annotation.use_cases.operations.formulas import FormulaResult


@pytest.mark.parametrize("issue", ["missing:monthly_cost_label", "missing:monthly_cost_rate"])
def test_unpriced_december_cost_never_becomes_zero_even_at_zero_hours(issue):
    row = OutputInput(
        1, date(2026, 12, 1), "internal", attendance_hours=Decimal(0), monthly_cost_issue=issue
    )
    assert internal_output_cost(row) == FormulaResult(None, (issue,))


def test_total_only_visibility_hides_line_and_group_issue_locations():
    from modules.annotation.use_cases.operations.amount_projection import report_projection

    issue = {"code": "missing:monthly_cost_label", "message": "成本标签待补"}
    result = report_projection(
        {
            "issues": [issue],
            "calculation_detail": {
                "issues": [
                    {
                        **issue,
                        "count": 2,
                        "source_ids": [4, 5],
                        "dates": ["2026-12-01"],
                        "job_id": 9,
                    }
                ],
                "metrics": [],
                "rows": [{"cost_label": "QA", "issues": [issue]}],
            },
        },
        {"value": False, "cost": True, "profit": False},
        personnel_cost_allowed=False,
    )
    assert result["issues"] == [issue]
    detail = result["calculation_detail"]
    assert detail["issues"] == [
        {**issue, "count": 2, "source_ids": [], "dates": [], "job_id": None}
    ]
    assert not detail["rows"][0]["issues"] and detail["rows"][0]["cost_label"] is None


def test_priced_zero_hours_still_cost_zero():
    row = OutputInput(
        1, date(2026, 12, 1), "internal", attendance_hours=Decimal(0), hourly_cost=Decimal(20)
    )
    assert internal_output_cost(row) == FormulaResult(Fraction(0))


@pytest.fixture
def monthly_project(request, monkeypatch):
    from modules.annotation.models import ProjectOutputFact, ProjectOutputSyncJob
    from modules.hr.models import Person, PersonMonthlyCostLabel
    from modules.payroll.models import MonthlyCostLabelRate, PositionCostVersion

    actor, company, project, config = request.getfixturevalue("operating_data")
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 12, 12, 8, tzinfo=UTC))
    MonthlyCostLabelRate.objects.update_or_create(
        month=date(2026, 12, 1), label="L0", defaults={"daily_rate": Decimal("363.47")}
    )
    first = project.pm
    first.company = company
    first.save(update_fields=["company"])
    first.position.company = company
    first.position.save(update_fields=["company"])
    PositionCostVersion.objects.create(
        position=first.position,
        position_name=first.position.position_name,
        effective_month=date(2026, 11, 1),
        daily_cost=Decimal(80),
    )
    second = Person.objects.create(
        employee_no="DEC-2", name="另一位人员", position=first.position, company=company
    )
    functional = Person.objects.create(
        employee_no="DEC-3", name="职能人员", position=first.position, company=company
    )
    for person, label, line in (
        (first, "L0", "方言交付线"),
        (second, "", "代码工程交付线"),
        (functional, "", "职能"),
    ):
        PersonMonthlyCostLabel.objects.create(
            person=person,
            month=date(2026, 12, 1),
            source_label=label,
            delivery_line=line,
            source_record_id=f"source-{person.pk}",
        )
    start, end = date(2026, 11, 30), date(2026, 12, 6)
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=start,
        date_to=end,
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="SUCCEEDED",
    )
    for index, (person, day, hours, work) in enumerate(
        (
            (first, start, 8, "标注"),
            (first, date(2026, 12, 1), 4, "标注"),
            (second, date(2026, 12, 1), 8, "标注"),
            (second, date(2026, 12, 4), 2, "标注"),
            (second, date(2026, 12, 5), 2, "培训"),
            (functional, date(2026, 12, 6), 8, "标注"),
        )
    ):
        ProjectOutputFact.objects.create(
            project=project,
            last_job=job,
            logical_source_id=config.logical_source_id,
            source_version=config.version,
            source_record_key=f"dec{index}",
            business_key=f"dec{index}",
            person_key=str(person.pk),
            person=person,
            person_name=person.name,
            employee_no=person.employee_no,
            person_type="INTERNAL",
            work_date=day,
            work_type=work,
            attendance_hours=hours,
            settlement_hours=hours,
        )
    return actor, project, second


@pytest.mark.django_db
def test_project_partial_cost_uses_business_date_actual_hours_and_unique_people(monthly_project):
    from modules.annotation.services import project_cost_profit

    actor, project, _ = monthly_project

    def query(start, end):
        return project_cost_profit(actor, project.pk, date_from=start, date_to=end)

    result = query(date(2026, 11, 30), date(2026, 12, 6))
    assert result["pending_cost_label_count"] == 1
    assert result["totals"]["cost"]["value"] == "281.735"
    assert not result["totals"]["cost"]["complete"]
    assert result["components"]["internal_cost"]["value"] == "281.735"
    assert not result["components"]["internal_cost"]["complete"]
    assert {x["code"]: x["message"] for x in result["issues"]}[
        "missing:monthly_cost_label"
    ] == "1 人待补标签，成本未算全"
    assert query(date(2026, 12, 4), date(2026, 12, 4))["totals"]["cost"]["value"] is None
    functional = query(date(2026, 12, 6), date(2026, 12, 6))
    assert functional["pending_cost_label_count"] == 0
    assert functional["totals"]["cost"]["value"] is None
    assert functional["components"]["internal_cost"]["value"] is None
    assert {"code": "missing:monthly_cost_rate", "message": "取价待核对"} in functional["issues"]
    assert "missing:monthly_cost_label" not in {x["code"] for x in functional["issues"]}
    assert query(date(2026, 11, 30), date(2026, 11, 30))["totals"]["cost"]["value"] == "80"
    line = next(row for row in result["rows"] if row["cost_label"] == "L0")
    assert Decimal(line["hourly_cost"]) == Decimal("363.47") / 8


@pytest.mark.django_db
def test_monthly_recalculation_publishes_new_amount_idempotently_and_retains_last_success(
    monthly_project, monkeypatch
):
    from modules.annotation import services
    from modules.annotation.models import OperatingWeeklyReport, PositionCostRecalculationTarget
    from modules.annotation.use_cases.operations import december_previews, recalculation
    from modules.hr.models import PersonMonthlyCostLabel

    actor, project, second = monthly_project
    week = date(2026, 11, 27)
    report = OperatingWeeklyReport.objects.create(
        project=project,
        week_start=week,
        first_submitted_at=timezone.now(),
        checked_quantity="",
        subsidy="",
        extra_cost="",
        created_by=actor,
        idempotency_key="monthly",
        request_digest="monthly",
    )
    month = date(2026, 12, 1)
    with monkeypatch.context() as patch:
        patch.setattr(timezone, "now", lambda: datetime(2026, 12, 6, 12, tzinfo=UTC))
        assert not services.invalidate_person_cost_labels(None, month)["affected_project_ids"]
        assert (
            services.recalculate_operating_report(report.pk, report.desired_version) == "SUCCEEDED"
        )
        previous = services.project_cost_profit(actor, project.pk, date_from=month, date_to=month)
        assert previous["totals"]["cost"]["value"] == "120"
        assert previous["pending_cost_label_count"] == 0
    first = services.invalidate_person_cost_labels(None, month)
    assert first["saved_report_count"] == 1 and first["unsubmitted_week_count"] == 1
    unsubmitted_week = date(2026, 12, 4)

    def preview_target(receipt):
        return PositionCostRecalculationTarget.objects.get(
            job__change_id=receipt["recalculation_id"], week_start=unsubmitted_week
        )

    assert services.recalculate_december_preview(preview_target(first).pk) == "SUCCEEDED"
    report.refresh_from_db()
    v = report.desired_version
    assert services.invalidate_person_cost_labels([second.pk], month)["saved_report_count"] == 0

    def fail(_report, **kwargs):
        raise RuntimeError("calculation failed")

    with monkeypatch.context() as patch:
        patch.setattr(recalculation, "calculate_report", fail)
        assert services.recalculate_operating_report(report.pk, v) == "FAILED"
    before_switch = services.project_cost_profit(actor, project.pk, date_from=month, date_to=month)
    assert before_switch["totals"]["cost"]["value"] == "120"
    assert len(before_switch["rows"]) == 2
    assert all(
        row["hourly_cost"] == "10" and row["cost_label"] is None for row in before_switch["rows"]
    )
    report.refresh_from_db()
    retained = report.result
    report.result = {key: value for key, value in retained.items() if key != "cost_detail"}
    report.save(update_fields=["result"])
    historical = services.project_cost_profit(actor, project.pk, date_from=month, date_to=month)
    assert historical["totals"]["cost"]["value"] == "120" and not historical["rows"]
    assert {
        "code": "calculation:last_success_no_detail",
        "message": "上次成功明细未留存",
    } in historical["issues"]
    report.result = retained
    report.save(update_fields=["result"])
    assert services.recalculate_operating_report(report.pk, v) == "SUCCEEDED"
    initial = services.project_cost_profit(actor, project.pk, date_from=month, date_to=month)
    assert initial["pending_cost_label_count"] == 1
    PersonMonthlyCostLabel.objects.filter(person=second, month=month).update(
        manual_label="L0", version=2
    )
    changed = services.invalidate_person_cost_labels([second.pk], month)
    assert changed["affected_project_ids"] == [project.pk]

    with monkeypatch.context() as patch:
        patch.setattr(recalculation, "calculate_report", fail)
        assert services.recalculate_operating_report(report.pk, v + 1) == "FAILED"
        patch.setattr(december_previews, "calculate_report", fail)
        assert services.recalculate_december_preview(preview_target(changed).pk) == "FAILED"
    preview = services.project_cost_profit(
        actor, project.pk, date_from=unsubmitted_week, date_to=date(2026, 12, 6)
    )
    assert preview["totals"]["cost"]["value"] == "20"
    assert "calculation:last_success" in [row["code"] for row in preview["issues"]]
    assert preview["pending_cost_label_count"] == 1
    assert not OperatingWeeklyReport.objects.filter(
        project=project, week_start=unsubmitted_week
    ).exists()
    failed = services.project_cost_profit(actor, project.pk, date_from=month, date_to=month)
    assert failed["totals"]["cost"]["value"] == initial["totals"]["cost"]["value"]
    assert "calculation:last_success" in [row["code"] for row in failed["issues"]]
    retry = services.invalidate_person_cost_labels([second.pk], month)
    assert retry["saved_report_count"] == 1 and retry["unsubmitted_week_count"] == 1
    assert services.recalculate_december_preview(preview_target(changed).pk) == "SUCCEEDED"
    report.refresh_from_db()
    assert report.desired_version == v + 1
    assert services.recalculate_operating_report(report.pk, v + 1) == "SUCCEEDED"
    done = services.project_cost_profit(actor, project.pk, date_from=month, date_to=month)
    assert done["totals"]["cost"]["value"] == "545.205"
    assert done["pending_cost_label_count"] == 0
    PersonMonthlyCostLabel.objects.filter(person=second, month=month).update(
        source_label="PM", delivery_line="职能", version=3
    )
    still_current = services.project_cost_profit(actor, project.pk, date_from=month, date_to=month)
    assert still_current["totals"]["cost"]["value"] == done["totals"]["cost"]["value"]
    assert "calculation:pending" not in {item["code"] for item in still_current["issues"]}
    assert services.invalidate_person_cost_labels([second.pk], month)["saved_report_count"] == 0

    PersonMonthlyCostLabel.objects.filter(person=second, month=month).update(manual_label="QA")
    intermediate = services.invalidate_person_cost_labels([second.pk], month)
    PersonMonthlyCostLabel.objects.filter(person=second, month=month).update(manual_label="PA")
    services.invalidate_person_cost_labels([second.pk], month)
    old_preview = preview_target(intermediate)
    assert services.recalculate_december_preview(old_preview.pk) == "SUPERSEDED"
    old_preview.refresh_from_db()
    assert old_preview.preview_result is None


@pytest.mark.django_db
def test_project_amount_permission_hides_monthly_counts_reasons_and_rows(monthly_project):
    import json

    from granular_helpers import activate_granular_permissions, grant_operation
    from modules.annotation.services import project_cost_profit

    actor, project, _ = monthly_project
    activate_granular_permissions()
    actor.is_superuser = False
    actor.save(update_fields=["is_superuser"])
    for operation in (
        "view_project",
        "view_operating_reports",
        "view_operating_value",
        "view_operating_profit",
    ):
        grant_operation(project.pm, "annotation." + operation, "self")
    result = project_cost_profit(
        actor, project.pk, date_from=date(2026, 12, 1), date_to=date(2026, 12, 6)
    )
    assert result["totals"]["cost"]["value"] is None and result["pending_cost_label_count"] is None
    assert not result["rows"] and not result["row_count"]
    assert "missing:monthly_cost" not in json.dumps(result, default=str)


@pytest.mark.django_db
def test_one_person_uses_the_same_label_on_actual_hours_in_two_projects(monthly_project):
    from modules.annotation import services
    from modules.annotation.models import (
        Project,
        ProjectOutputConfiguration,
        ProjectOutputFact,
        ProjectOutputSyncJob,
    )

    actor, project, _ = monthly_project
    other = Project.objects.create(
        project_code="DEC-B",
        project_name="项目B",
        customer=project.customer,
        pm=project.pm,
        status=project.status,
        project_origin=project.project_origin,
        is_legacy=False,
    )
    config = ProjectOutputConfiguration.objects.create(
        project=other, updated_by=actor, logical_source_id="source-b", source_status="CONFIGURED"
    )
    day = date(2026, 12, 1)
    job = ProjectOutputSyncJob.objects.create(
        project=other,
        actor=actor,
        date_from=day,
        date_to=day,
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="SUCCEEDED",
    )
    ProjectOutputFact.objects.create(
        project=other,
        last_job=job,
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        source_record_key="B1",
        business_key="B1",
        person=project.pm,
        person_type="INTERNAL",
        person_key=str(project.pm_id),
        person_name=project.pm.name,
        work_type="标注",
        work_date=day,
        attendance_hours=2,
    )
    result = services.project_cost_profit(actor, other.pk, date_from=day, date_to=day)
    assert (
        result["totals"]["cost"]["value"] == "90.8675" and result["pending_cost_label_count"] == 0
    )
    assert services.invalidate_person_cost_labels([project.pm_id], day)["affected_project_ids"] == [
        project.pk,
        other.pk,
    ]
