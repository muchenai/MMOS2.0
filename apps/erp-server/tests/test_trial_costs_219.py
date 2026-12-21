"""2.19 成本按试标首次登记和来源自然日归集，真实利润按验收通过日。"""

import json
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from tests.test_operating_actual_costs import OCTOBER, stamp
from tests.test_operating_dashboard_reads import WEEKS
from tests.test_operating_dashboard_reads import portfolio as dashboard_portfolio
from tests.test_operating_manager_dashboard import START, summary
from tests.test_operating_manager_dashboard import handoff as manager_handoff
from tests.test_operating_manager_dashboard import tree as manager_tree

import test_finance_approval_records as finance
import test_project_cost_profit as projects
from modules.annotation import services
from modules.annotation.models import (
    AcceptanceBatch,
    OperatingWeeklyReport,
    Project,
    ProjectOutputFact,
    ProjectQuote,
    ProjectTrialResultRevision,
)
from modules.annotation.use_cases.operations.sources import calculate_report
from modules.payroll import services as payroll
from test_part_time_settlement_cost import approved

pytestmark = pytest.mark.django_db
costs = projects.costs
configure = finance.configure
config = finance.config
portfolio = dashboard_portfolio
tree = manager_tree
handoff = manager_handoff


def _as_child(project):
    project.parent = Project.objects.create(
        customer=project.customer,
        project_code="PARENT",
        project_name="原项目",
        status="ENDED",
        pm=project.pm,
        project_origin="HISTORICAL_IMPORT",
        is_legacy=False,
        ended_on=date(2026, 10, 8),
    )
    project.project_type = "SUBPROJECT"
    project.project_origin = "NATIVE"
    project.requires_trial = True
    project.save()
    project.trial.started_at = datetime(2026, 10, 16, 2, tzinfo=UTC)
    project.trial.save(update_fields=["started_at"])


def _revision(actor, trial, seq, action, day):
    return ProjectTrialResultRevision.objects.create(
        trial=trial,
        revision=seq,
        result="FAILURE",
        failure_flow="FULL",
        failure_revision=2,
        action=action,
        failure_reason="客户取消需求",
        recorded_by=actor,
        recorded_at=datetime(2026, 10, day, 6, tzinfo=UTC),
    )


def _publish(report):
    report.refresh_from_db()
    report.calculation_status = "SUCCEEDED"
    report.calculation_version = report.desired_version
    report.result = json.loads(json.dumps(calculate_report(report), default=str))
    report.save()


def test_child_trial_transfers_each_component_by_day_without_mixing_snapshots(costs):
    actor, _, project, _, report = costs
    _as_child(project)
    _publish(report)
    _revision(actor, project.trial, 2, "REGISTERED", 16)
    _revision(actor, project.trial, 3, "RETURNED", 18)
    _revision(actor, project.trial, 4, "RESUBMITTED", 19)
    for _ in range(2):
        data = projects.query(costs)
        parts = data["components"]
        assert parts["internal_cost"]["value"] == "0"
        assert parts["external_cost"]["value"] == "0"
        assert parts["subsidy"]["value"] == "16"
        assert parts["extra_cost"]["value"] == "8"
        assert parts["company_borne_cost"]["value"] == "238"
        assert data["totals"]["cost"]["value"] == "24"
    _revision(actor, project.trial, 5, "WITHDRAWN", 20)
    restored = projects.query(costs)
    assert restored["totals"]["cost"]["value"] == "262"
    assert restored["components"]["company_borne_cost"]["value"] == "0"
    report.refresh_from_db()
    assert report.result["total_cost"] == "262"


def test_deferred_quotation_cost_visible_without_value_or_profit(costs):
    _, _, project, _, report = costs
    ProjectQuote.objects.filter(project=project).update(status="RETURNED")
    project.quotation_timing = "DEFERRED_BEFORE_ACCEPTANCE"
    project.status = "OPERATING"
    project.save()
    _publish(report)
    summary = projects.query(costs)
    assert summary["totals"]["cost"]["value"] == "262"
    for key in ("value", "profit"):
        assert summary["totals"][key]["value"] is None
        assert not summary["totals"][key]["complete"]
        assert "missing:deferred_quote" in summary["totals"][key]["issues"]
        assert all(row[key] is None for row in summary["daily"])
    ProjectQuote.objects.filter(project=project).update(status="SUCCEEDED")
    _publish(report)
    priced = projects.query(costs)
    assert priced["totals"]["value"]["value"] == "160"
    assert priced["totals"]["profit"]["value"] == "-102"


def test_actual_profit_and_company_transfer_distinguish_wages_and_approval(
    costs, settings, config, monkeypatch
):
    actor, person, project, _, report = costs
    _as_child(project)
    settings.FEISHU_ALLOWED_TENANT_KEYS = [finance.TENANT]
    day = date(2026, 10, 16)
    ProjectOutputFact.objects.filter(project=project, person_type="EXTERNAL").update(
        work_type="兼职", raw_fields={"外部人员类型": "兼职"}
    )
    monkeypatch.setattr(
        payroll,
        "approved_pay_facts",
        lambda person_ids, months: {
            "status": "AVAILABLE",
            "monthly": {(person.pk, OCTOBER): 800},
            "daily": {},
        },
    )
    record = approved(
        config,
        monkeypatch,
        project=project,
        approved_amount=Decimal("200"),
        application={"source_end_time": stamp(day)},
    )
    services.ensure_part_time_approval_cost(record.pk, generation=record.approved_generation)
    at = datetime(2026, 10, 16, 8, tzinfo=UTC)
    AcceptanceBatch.objects.create(
        project=project,
        sequence=1,
        title="本期验收",
        workflow_version=2,
        status="ACCEPTED",
        approved_at=at,
        amount=2120,
        tax_basis="INCLUSIVE",
        tax_amount=120,
        tax_confirmed_at=at,
        tax_confirmed_by=actor,
        recorded_by=actor,
    )
    _publish(report)

    def query():
        return projects.query(costs, date_from=day, date_to=day)["actual"]

    initial = query()
    assert initial["acceptance_net"]["value"] == "2000"
    assert initial["invoiced_net"]["value"] == "0"
    assert initial["profit"]["value"] == "1000"
    for seq, action in enumerate(["REGISTERED", "RETURNED", "RESUBMITTED"], start=2):
        _revision(actor, project.trial, seq, action, 16)
        moved = query()
        assert moved["company_borne_cost"]["value"] == "1000"
        assert moved["cost"]["value"] == "0"
    AcceptanceBatch.objects.create(
        project=project.parent,
        sequence=1,
        title="主项验收",
        workflow_version=2,
        status="ACCEPTED",
        approved_at=at,
        amount=500,
        tax_basis="EXCLUSIVE",
        tax_confirmed_at=at,
        tax_confirmed_by=actor,
        recorded_by=actor,
    )
    scope = {
        "kind": "day",
        "selected_date": day,
        "include_actual": True,
        "project_ids": str(project.pk),
        "group_ids": str(project.parent_id),
    }
    group = services.operating_dashboard_read(actor, **scope)["summary"]["actual"]
    assert group["acceptance_net"]["value"] == "2500"
    assert group["cost"]["value"] == "0"
    assert group["company_borne_cost"]["value"] == "1000"
    assert group["cost_including_company"]["value"] == "1000"
    assert group["profit_including_company"]["value"] == "1500"
    scope.pop("group_ids")
    child = services.operating_summary(actor, **scope)["actual"]
    assert child["acceptance_net"]["value"] == "2000"
    assert child["profit_including_company"]["value"] == "1000"
    manager = services.operating_summary(actor, **scope, pm_id=person.pk)["actual"]
    assert "profit_including_company" not in manager
    assert manager["cost"]["value"] == "0"
    _revision(actor, project.trial, 5, "WITHDRAWN", 16)
    assert query() == initial
    after = services.operating_summary(actor, **scope)["actual"]
    assert after["cost"]["value"] == after["cost_including_company"]["value"] == "1000"
    assert after["company_borne_cost"]["value"] == "0"
    assert after["profit_including_company"]["value"] == "1000"


def test_deferred_member_blocks_group_until_historical_and_current_week_recalculated(portfolio):
    from django.utils import timezone

    actor, projects = portfolio
    parent, child = projects[:2]
    child.parent = parent
    child.project_type = "SUBPROJECT"
    child.project_origin = "NATIVE"
    child.requires_trial = True
    child.quotation_timing = "DEFERRED_BEFORE_ACCEPTANCE"
    child.save()
    quote = ProjectQuote.objects.get(project=child)
    quote.status = "RETURNED"
    quote.save(update_fields=["status"])
    reports = []
    for week in WEEKS:
        report = OperatingWeeklyReport.objects.create(
            project=child,
            week_start=week,
            created_by=actor,
            first_submitted_at=timezone.now(),
            idempotency_key=str(week),
            request_digest=str(week),
        )
        _publish(report)
        reports.append(report)

    def dashboard(week):
        return services.operating_dashboard_read(
            actor,
            kind="week",
            selected_date=week,
            project_ids=str(child.pk),
            group_ids=str(parent.pk),
        )

    for week in WEEKS:
        before = dashboard(week)
        assert not before["comparison"]["ranked_groups"]
        assert len(before["comparison"]["unranked"]) == 1
        totals = before["summary"]["totals"]
        assert totals["cost"]["value"] == "400"
        assert totals["value"]["value"] is None and totals["value"]["subtotal"] == "80"
        assert "missing:deferred_quote" in totals["profit"]["issues"]

    quote.status = "SUCCEEDED"
    quote.save(update_fields=["status"])
    for report in reports:
        report.refresh_from_db()
        assert report.calculation_status == "PENDING"
        assert (
            services.recalculate_operating_report(report.pk, report.desired_version) == "SUCCEEDED"
        )
        assert services.recalculate_operating_report(report.pk, report.desired_version) == "CURRENT"
        after = dashboard(report.week_start)
        assert after["summary"]["totals"]["value"]["value"] == "160"
        assert after["summary"]["totals"]["profit"]["value"] == "-240"
        assert after["summary"]["totals"]["margin"]["value"] == "-1.5"
        assert not after["comparison"]["unranked"]
        groups = after["comparison"]["ranked_groups"]
        assert len(groups) == 1 and groups[0]["group_id"] == parent.pk
        assert groups[0]["includes_unsubmitted"]
        assert {m["project_id"] for m in groups[0]["members"]} == {parent.pk, child.pk}


def test_actual_summary_requires_finance_and_uses_handoff_business_day(tree, handoff):
    old, new = handoff
    for number, amount in enumerate((100, 200), 1):
        # UTC 16:00 对应上海次日零点，16 日交接当天计入新经理。
        at = datetime(2026, 11, 13 + number, 16, tzinfo=UTC)
        AcceptanceBatch.objects.create(
            project=tree.child,
            sequence=number,
            title=f"交接验收{number}",
            workflow_version=2,
            status="ACCEPTED",
            approved_at=at,
            amount=amount,
            tax_basis="EXCLUSIVE",
            tax_confirmed_at=at,
            tax_confirmed_by=tree.actor,
            recorded_by=tree.actor,
        )
    assert summary(tree, include_actual=True).get("actual") is None
    tree.actor.is_superuser = True
    tree.actor.save(update_fields=["is_superuser"])
    for manager, expected in [(old, "100"), (new, "200")]:
        actual = services.operating_summary(
            tree.actor,
            kind="week",
            selected_date=START,
            project_ids=str(tree.child.pk),
            pm_id=manager.pk,
            include_actual=True,
        )["actual"]
        assert actual["acceptance_net"]["value"] == expected
        assert "profit_including_company" not in actual


def test_actual_period_enforces_supported_date_limits(costs):
    from ninja.errors import HttpError

    actor, _, project, _, _ = costs
    scope = {"project_ids": str(project.pk), "include_actual": True}
    last_day = services.operating_summary(
        actor, kind="day", selected_date=date(9999, 12, 30), **scope
    )
    assert last_day["actual"]["acceptance_net"]["value"] == "0"
    for first, last in (
        (date.min, date.min),
        (date.max, date.max),
        (date(2025, 1, 1), date(2026, 1, 3)),
    ):
        with pytest.raises(HttpError) as error:
            services.operating_summary(
                actor, kind="custom", selected_date=first, custom_end=last, **scope
            )
        assert error.value.status_code == 422
    with pytest.raises(HttpError) as error:
        projects.query(costs, date_from=date.min, date_to=date.min)
    assert error.value.status_code == 422


def test_missing_active_attendance_source_never_reports_zero_actual_cost(portfolio):
    from modules.annotation.models import ProjectOutputConfiguration

    actor, projects = portfolio
    project = projects[0]
    ProjectOutputFact.objects.filter(project=project).delete()
    ProjectOutputConfiguration.objects.filter(project=project).update(source_status="DISABLED")
    data = services.operating_summary(
        actor, kind="week", selected_date=WEEKS[0], project_ids=str(project.pk), include_actual=True
    )["actual"]
    for metric in ("cost", "profit", "cost_including_company", "profit_including_company"):
        assert data[metric]["value"] is None
        assert not data[metric]["complete"]
        assert "missing:actual_attendance_source" in data[metric]["issues"]


def test_exact_group_amounts_and_margin_do_not_double_count_child(portfolio):
    from modules.payroll.models import PositionCostVersion

    actor, projects = portfolio
    parent, child = projects[:2]
    child.parent = parent
    child.project_type = "SUBPROJECT"
    child.project_origin = "NATIVE"
    child.requires_trial = True
    child.save()
    PositionCostVersion.objects.update(daily_cost=Decimal("6000"))
    for p, price, hours in [(parent, "1325", 8), (child, "530", 4)]:
        ProjectQuote.objects.filter(project=p).update(unit_price=Decimal(price))
        ProjectOutputFact.objects.filter(project=p).update(
            attendance_hours=hours, settlement_hours=8
        )
    result = services.operating_dashboard_read(
        actor,
        kind="week",
        selected_date=WEEKS[0],
        project_ids=str(child.pk),
        group_ids=str(parent.pk),
    )
    totals = result["summary"]["totals"]
    assert totals["value"]["value"] == "14000"
    assert totals["cost"]["value"] == "9000"
    assert totals["profit"]["value"] == "5000"
    assert abs(Decimal(totals["margin"]["value"]) - Decimal(5) / 14) < Decimal(".00001")
    assert result["summary"]["cost_including_company"]["value"] == "9000"
    assert len(result["comparison"]["ranked_groups"]) == 1
    group = result["comparison"]["ranked_groups"][0]
    assert {row["project_id"]: row["metrics"]["profit"]["value"] for row in group["members"]} == {
        parent.pk: "4000",
        child.pk: "1000",
    }
