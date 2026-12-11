import json
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from django.test import Client
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation import services
from modules.annotation.models import (
    Customer,
    OperatingExternalRate,
    OperatingWeeklyReport,
    Project,
)
from modules.annotation.use_cases.operations import dashboard
from modules.annotation.use_cases.operations.amount_projection import (
    project_cost_projection,
    report_projection,
)
from modules.annotation.use_cases.operations.numeric_policy import BASELINE
from modules.iam.models import FeishuIdentity


def metric(value):
    return dict(
        value=value,
        subtotal=value,
        complete=True,
        confirmed=True,
        issues=[],
        missing_project_count=0,
    )


def snapshot():
    return dict(
        baseline_version=BASELINE,
        output_value="917.13",
        total_cost="399.06",
        profit="518.07",
        profit_margin="0.56488",
        automatic_quantity="3",
        value_complete=True,
        cost_complete=True,
        profit_complete=True,
        source_snapshot={
            "cutoff": "2026-10-29",
            "position_cost_identity": True,
            "secret_rate": "8855.77",
        },
        details={
            "value": metric("917.13"),
            "cost": metric("399.06"),
            "profit": metric("518.07"),
            "formula_price": metric("305.71"),
            "internal_cost": metric("399.06"),
            "lookups": {"unit_price": "305.71"},
        },
        daily=[
            {
                "day": (date(2026, 10, 23) + timedelta(days=i)).isoformat(),
                "value": "131.018571",
                "cost": "57.008571",
                "profit": "74.01",
            }
            for i in range(7)
        ],
        issues=[],
        calculation_detail={
            "status": "COMPLETE",
            "cutoff": "2026-10-29",
            "pricing_method": "计件",
            "source_url": "https://example.com/source",
            "latest_sync_id": None,
            "latest_sync_status": None,
            "metrics": [
                {
                    "key": k,
                    "label": k,
                    "unit": "元",
                    "known_count": 1,
                    "missing_count": 0,
                    **metric(v),
                }
                for k, v in [
                    ("value", "917.13"),
                    ("cost", "399.06"),
                    ("profit", "518.07"),
                    ("margin", "0.56488"),
                ]
            ],
            "rows": [],
            "issues": [],
        },
    )


def test_report_redaction_removes_all_operands_and_does_not_change_cache():
    value = snapshot() | {
        "subsidy": "8855.77",
        "extra_cost": "8855.77",
        "lookups": {"unit_price": "305.71"},
    }
    value["calculation_detail"]["rows"] = [
        {
            "value": "917.13",
            "cost": "399.06",
            "unit_price": "305.71",
            "hourly_cost": "399.06",
            "external_rate": "399.06",
            "cost_unit_price": "399.06",
            "external_trial_fee": "399.06",
            "additional_trial_cost": "399.06",
            "cost_quantity": "399.06",
            "external_cost_quantity": "399.06",
            "attendance_hours": "3",
        }
    ]
    before = deepcopy(value)
    result = report_projection(value, dict(value=False, cost=False, profit=False))
    encoded = json.dumps(result)
    for secret in ["917.13", "399.06", "518.07", "0.56488", "8855.77", "305.71", "131.018571"]:
        assert secret not in encoded
    assert result["calculation_detail"]["rows"][0]["attendance_hours"] == "3"
    assert value == before
    assert result["calculation_detail"]["metrics"][0]["permitted"] is False


@pytest.fixture
def cases(settings, monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 10, 30, 6, tzinfo=UTC))
    actor, person = create_ready_actor(settings, suffix="money-reader")
    _, other = create_ready_actor(settings, suffix="money-other")
    activate_granular_permissions()
    grant_operation(person, "annotation.view_operating_reports", "all")
    customer = Customer.objects.create(customer_code="MONEY", customer_name="金额权限")
    projects = []
    reports = []
    for i, owner in enumerate([person, other]):
        project = Project.objects.create(
            project_code=f"MONEY-{i}",
            project_name=f"项目{i}",
            pm=owner,
            customer=customer,
            status="OPERATING",
            is_legacy=False,
            project_origin="HISTORICAL_IMPORT",
        )
        report = OperatingWeeklyReport.objects.create(
            project=project,
            week_start=date(2026, 10, 23),
            first_submitted_at=timezone.now(),
            created_by=actor,
            idempotency_key=f"report-{i}",
            subsidy="8855.77",
            extra_cost="8855.77",
            calculation_status="SUCCEEDED",
            calculation_version=1,
            desired_version=1,
            result=snapshot(),
        )
        projects.append(project)
        reports.append(report)
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return SimpleNamespace(
        actor=actor, person=person, projects=projects, reports=reports, client=client
    )


@pytest.mark.django_db
def test_ordinary_read_only_user_has_no_amounts_in_http_detail_or_list(cases):
    base = "/api/v1/annotation-projects/operations/reports"
    for path in [base, base + f"/{cases.reports[0].pk}"]:
        response = cases.client.get(path)
        assert response.status_code == 200, response.content
        data = response.json()
        rows = data.get("items", [data])
        for row in rows:
            assert row["amount_permissions"] == dict(value=False, cost=False, profit=False)
            assert all(
                row[key] is None
                for key in [
                    "output_value",
                    "total_cost",
                    "profit",
                    "profit_margin",
                    "subsidy",
                    "extra_cost",
                ]
            )
        for secret in ["917.13", "399.06", "518.07", "8855.77", "305.71"]:
            assert secret not in response.content.decode()


@pytest.mark.django_db
def test_value_permission_stays_in_its_project_scope_and_denies_win(cases):
    grant_operation(cases.person, "annotation.view_operating_value", "self")
    own = services.operating_report_detail(cases.actor, cases.reports[0].pk)
    foreign = services.operating_report_detail(cases.actor, cases.reports[1].pk)
    assert own["output_value"] == "917.13"
    assert own["total_cost"] is None and own["profit"] is None
    assert foreign["output_value"] is None
    grant_operation(cases.person, "annotation.view_operating_value", "self", effect="deny")
    assert (
        services.operating_report_detail(cases.actor, cases.reports[0].pk)["output_value"] is None
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "kind,visible",
    [
        ("value", {"output_value"}),
        ("cost", {"total_cost", "subsidy", "extra_cost"}),
        ("profit", {"profit"}),
    ],
)
def test_each_amount_grant_only_returns_its_own_fields(cases, kind, visible):
    grant_operation(cases.person, "annotation.view_operating_" + kind, "self")
    result = services.operating_report_detail(cases.actor, cases.reports[0].pk)
    for field in {"output_value", "total_cost", "profit", "profit_margin", "subsidy", "extra_cost"}:
        assert (result[field] is not None) is (field in visible)


@pytest.mark.django_db
def test_editing_nonamount_fields_preserves_hidden_cost_and_redacts_write_response(cases):
    grant_operation(cases.person, "annotation.submit_operating_reports", "self")
    report = cases.reports[0]
    result = services.update_operating_report(
        cases.actor, report.pk, {"version": report.version, "remarks": "更新进展"}
    )
    assert result["subsidy"] is None and result["extra_cost"] is None
    report.refresh_from_db()
    assert report.subsidy == "8855.77" and report.extra_cost == "8855.77"


@pytest.mark.django_db
def test_unsubmitted_preview_obeys_same_amount_boundary(cases):
    from modules.annotation.use_cases.operations.access import authorization
    from modules.annotation.use_cases.operations.unsubmitted import _preview

    source = snapshot()
    preview = SimpleNamespace(pk=None, result=source)
    scope = SimpleNamespace(required=True, reconciliation_required=False, projection=lambda: {})
    result = _preview(
        cases.actor,
        cases.projects[0],
        date(2026, 10, 23),
        authorization(cases.actor),
        scope=scope,
        report=preview,
    )
    assert (
        result["output_value"] is None and result["total_cost"] is None and result["profit"] is None
    )
    assert "399.06" not in json.dumps(result, default=str)
    assert source["total_cost"] == "399.06"


@pytest.mark.django_db
def test_dashboard_masks_aggregates_aliases_periods_and_profit_ranking(cases):
    grant_operation(cases.person, "annotation.view_operating_value", "self")
    # 两个项目原夹具的逐日产值相同；给无权项目独立哨兵值，区分合法小计与泄露。
    foreign = cases.reports[1]
    for row in foreign.result["daily"]:
        row["value"] = "98765.4321"
    foreign.save(update_fields=["result"])
    query = dict(kind="week", selected_date=date(2026, 10, 23))
    own = dashboard.summary(cases.actor, **query, project_ids=str(cases.projects[0].pk))
    assert own["totals"]["value"]["value"] == "917.13"
    assert own["totals"]["cost"]["permitted"] is False
    result = dashboard.dashboard_read(cases.actor, **query)
    assert result["summary"]["totals"]["value"]["value"] is None
    assert result["comparison"]["ranking_permitted"] is False
    assert result["comparison"]["items"] == []
    assert result["periods"]["metrics"]["profit"]["status"] == "forbidden"
    assert all(point["cost"] is None for point in result["trend"]["points"])
    assert result["summary"]["totals"]["value"]["subtotal"] == "917.13"
    assert result["trend"]["points"][0]["metrics"]["value"]["subtotal"] == "131.018571"
    for secret in ["399.06", "518.07", "8855.77", "305.71", "98765.4321"]:
        assert secret not in json.dumps(result, default=str)
    custom = dashboard.comparison(cases.actor, **query, mode="custom")
    assert custom["items"][0]["value"] == "917.13"
    assert custom["items"][1]["value"] is None


@pytest.mark.django_db
def test_source_rates_require_cost_read_or_explicit_rate_configuration(cases, monkeypatch):
    from modules.annotation.use_cases.operations import source_maintenance, sources

    monkeypatch.setattr(source_maintenance, "billing_type_options", lambda: [])

    monkeypatch.setattr(
        sources,
        "_quote",
        lambda project: (SimpleNamespace(pk=1, pricing_method="包月", unit_price="917.13"), []),
    )
    OperatingExternalRate.objects.create(
        project=cases.projects[0],
        person_type="兼职",
        pricing_method="包时",
        effective_from=date(2026, 10, 1),
        unit_rate="399.06",
        updated_by=cases.actor,
    )
    hidden = services.list_operating_sources(cases.actor, cases.projects[0].pk)
    assert hidden["approved_quote"] is None and hidden["rates"] == []
    assert hidden["pricing_method"] == "包月"
    grant_operation(cases.person, "annotation.manage_operating_external_rates", "all")
    visible = services.list_operating_sources(cases.actor, cases.projects[0].pk)
    assert len(visible["rates"]) == 1 and visible["approved_quote"] is None


def test_project_cost_breakdown_is_unavailable_without_cost_permission():
    data = dict(
        totals={
            "value": metric("917.13"),
            "cost": metric("399.06"),
            "profit": metric("518.07"),
            "margin": metric("0.56488"),
        },
        daily=[
            {"day": date(2026, 10, 23), "value": "917.13", "cost": "399.06", "profit": "518.07"}
        ],
        components={"internal_cost": metric("399.06")},
        rows=[{"amount": "399.06"}],
        row_count=1,
        can_view_details=True,
    )
    result = project_cost_projection(data, dict(value=True, cost=False, profit=False))
    assert result["totals"]["value"]["value"] == "917.13"
    assert result["daily"] == [
        {"day": date(2026, 10, 23), "value": "917.13", "cost": None, "profit": None}
    ]
    assert result["rows"] == [] and result["row_count"] == 0 and not result["can_view_details"]
    assert result["components"]["internal_cost"]["permitted"] is False


@pytest.mark.django_db
def test_profit_without_value_cannot_expose_margin_or_margin_rankings(cases):
    grant_operation(cases.person, "annotation.view_operating_profit", "all")
    query = dict(kind="week", selected_date=date(2026, 10, 23))
    result = dashboard.dashboard_read(cases.actor, **query)
    assert result["summary"]["totals"]["profit"]["permitted"]
    assert result["summary"]["totals"]["margin"]["permitted"] is False
    assert result["margin_comparison"]["ranking_permitted"] is False
    assert result["margin_comparison"]["items"] == []
    grant_operation(cases.person, "annotation.view_operating_value", "self")
    own = services.operating_report_detail(cases.actor, cases.reports[0].pk)
    foreign = services.operating_report_detail(cases.actor, cases.reports[1].pk)
    assert own["profit_margin"] == "0.56488"
    assert foreign["profit_margin"] is None


@pytest.mark.django_db
@pytest.mark.parametrize("mode", ["default", "negative", "positive", "custom"])
def test_panel_comparison_http_keeps_scoped_margin_ranking_permissions(cases, mode):
    grant_operation(cases.person, "annotation.view_operating_profit", "all")
    grant_operation(cases.person, "annotation.view_operating_value", "self")
    base = "/api/v1/annotation-projects/operations"
    query = {"kind": "week", "selected_date": "2026-10-23", "mode": mode}
    for scope, permitted in [({}, False), ({"project_ids": str(cases.projects[0].pk)}, True)]:
        read = cases.client.get(base + "/dashboard/read", {**query, **scope, "margin_mode": mode})
        assert read.status_code == 200
        for metric, key in [("amount", "comparison"), ("margin", "margin_comparison")]:
            response = cases.client.get(base + "/comparison", {**query, **scope, "metric": metric})
            assert response.status_code == 200
            assert response.json() == read.json()[key]
            if metric == "margin":
                assert response.json()["ranking_permitted"] is permitted
                if not permitted:
                    assert response.json()["items"] == []


@pytest.mark.django_db
@pytest.mark.parametrize("mode", ["default", "empty", "subset"])
def test_panel_trend_http_follows_top_pm_and_rejects_out_of_scope_selection(cases, mode):
    grant_operation(cases.person, "annotation.view_operating_value", "self")
    base = "/api/v1/annotation-projects/operations"
    query = {"kind": "week", "selected_date": "2026-10-23", "pm_id": cases.person.pk}
    extra = (
        {}
        if mode == "default"
        else {"trend_project_ids": ""}
        if mode == "empty"
        else {"trend_project_ids": str(cases.projects[0].pk)}
    )
    trend_extra = {} if mode == "default" else {"project_ids": extra["trend_project_ids"]}
    read = cases.client.get(base + "/dashboard/read", {**query, **extra})
    trend = cases.client.get(base + "/trend", {**query, **trend_extra})
    assert trend.status_code == read.status_code == 200
    assert trend.json() == read.json()["trend"]
    assert trend.json()["project_ids"] == ([] if mode == "empty" else [cases.projects[0].pk])

    out_of_scope = cases.client.get(
        base + "/dashboard/read", {**query, "trend_project_ids": str(cases.projects[1].pk)}
    )
    assert out_of_scope.status_code == 422


@pytest.mark.django_db
def test_scope_refresh_http_only_returns_scoped_panels(cases):
    base = "/api/v1/annotation-projects/operations/dashboard/read"
    query = {"kind": "week", "selected_date": "2026-10-23", "pm_id": cases.person.pk}
    all_panels = cases.client.get(base, query)
    scope_only = cases.client.get(base, {**query, "include_trend": "false"})
    assert all_panels.status_code == scope_only.status_code == 200
    assert all_panels.json()["trend"]["project_ids"] == [cases.projects[0].pk]
    assert scope_only.json() == {**all_panels.json(), "trend": None}
