"""Main/subproject group scopes for operating totals (2.15.0 §5, P1-2)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.test import Client
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)
from tests.test_operating_amount_permissions import metric, snapshot

from modules.annotation import services
from modules.annotation.models import Customer, OperatingWeeklyReport, Project
from modules.annotation.use_cases.operations import dashboard
from modules.annotation.use_cases.operations.groups import describe_groups, group_rows
from modules.annotation.use_cases.operations.periods import DateRange
from modules.iam.models import FeishuIdentity

WEEK = date(2026, 10, 23)
BASE = "/api/v1/annotation-projects/operations"


@pytest.fixture
def tree(settings, monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 10, 30, 6, tzinfo=UTC))
    actor, person = create_ready_actor(settings, suffix="group-reader")
    _, other = create_ready_actor(settings, suffix="group-other")
    activate_granular_permissions()
    for code in ("reports", "value", "cost", "profit"):
        grant_operation(person, "annotation.view_operating_" + code, "self")
    customer = Customer.objects.create(customer_code="GROUP", customer_name="项目组")

    def project(code, pm, parent=None):
        # Imported projects are top-level; subprojects are native SUBPROJECT rows.
        return Project.objects.create(
            project_code=code,
            project_name="项目" + code,
            pm=pm,
            customer=customer,
            parent=parent,
            status="OPERATING",
            is_legacy=False,
            project_type="SUBPROJECT" if parent else "ORDINARY",
            project_origin="NATIVE" if parent else "HISTORICAL_IMPORT",
        )

    main = project("G-P0", person)
    child = project("G-C1", person, main)
    hidden_child = project("G-C2", other, main)
    single = project("G-S", person)
    foreign = project("G-H", other)
    for i, item in enumerate([child, hidden_child, single, foreign]):
        OperatingWeeklyReport.objects.create(
            project=item,
            week_start=WEEK,
            first_submitted_at=timezone.now(),
            created_by=actor,
            idempotency_key=f"group-report-{i}",
            calculation_status="SUCCEEDED",
            calculation_version=1,
            desired_version=1,
            result=snapshot(),
        )
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return SimpleNamespace(
        actor=actor,
        main=main,
        child=child,
        hidden_child=hidden_child,
        single=single,
        foreign=foreign,
        client=client,
    )


def ids(projects):
    return [project.pk for project in projects]


def week_summary(tree, **scope):
    return services.operating_summary(tree.actor, kind="week", selected_date=WEEK, **scope)


@pytest.mark.django_db
def test_group_expands_to_visible_members_and_flags_hidden_ones(tree):
    members = dashboard._projects(tree.actor, group_ids=str(tree.main.pk))
    assert ids(members) == [tree.main.pk, tree.child.pk]

    groups = describe_groups(tree.actor, members + [tree.single])
    main = groups[tree.main.pk]
    assert main.member_ids == (tree.main.pk, tree.child.pk)
    assert main.name == "项目G-P0" and main.code == "G-P0"
    # The invisible sibling is flagged without exposing its name, id or count.
    assert main.has_hidden_members is True
    assert tree.hidden_child.pk not in main.member_ids
    assert groups[tree.single.pk].has_hidden_members is False


@pytest.mark.django_db
def test_subproject_selected_as_project_returns_only_itself(tree):
    assert ids(dashboard._projects(tree.actor, str(tree.child.pk))) == [tree.child.pk]
    combined = dashboard._projects(tree.actor, str(tree.single.pk), group_ids=str(tree.main.pk))
    assert ids(combined) == [tree.main.pk, tree.child.pk, tree.single.pk]


@pytest.mark.django_db
def test_ended_main_project_keeps_its_subprojects_in_the_group(tree):
    Project.objects.filter(pk=tree.main.pk).update(status="ENDED", ended_on=date(2026, 10, 1))
    group = week_summary(tree, group_ids=str(tree.main.pk))
    assert group["project_count"] == 1
    metric = group["totals"]["value"]
    assert Decimal(metric["subtotal"]) == Decimal("917.13")
    assert metric["value"] is None and not metric["complete"]
    assert metric["permission_scope"] == "PARTIAL" and metric["scope_label"] == "可见小计"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "raw,status",
    [
        ("child", 422),  # a subproject is not a group
        ("hidden_child", 403),  # invisible members stay undisclosed
        ("foreign", 403),
        ("abc", 422),
        ("main,main", 422),
        ("0", 422),
    ],
)
def test_group_scope_rejects_invalid_or_unauthorized_ids(tree, raw, status):
    value = ",".join(
        str(getattr(tree, part).pk) if hasattr(tree, part) else part for part in raw.split(",")
    )
    with pytest.raises(HttpError) as error:
        dashboard._projects(tree.actor, group_ids=value)
    assert error.value.status_code == status
    response = tree.client.get(BASE + "/summary", {"group_ids": value})
    assert response.status_code == status, response.content


@pytest.mark.django_db
def test_empty_group_selection_is_an_explicit_empty_scope(tree):
    assert dashboard._projects(tree.actor, group_ids="") == []
    assert week_summary(tree, group_ids="")["project_count"] == 0


@pytest.mark.django_db
def test_company_total_is_member_weeks_and_group_subtotals_match_members(tree):
    company = week_summary(tree)
    assert company["project_count"] == 2
    assert Decimal(company["totals"]["value"]["subtotal"]) == Decimal("1834.26")

    projects = dashboard._projects(tree.actor)
    entries = dashboard._period_entries(projects, DateRange(WEEK, date(2026, 10, 29)))
    rows = group_rows(entries, describe_groups(tree.actor, projects))
    assert [row["group_id"] for row in rows] == [tree.main.pk, tree.single.pk]
    for row in rows:
        members = sum(Decimal(m["totals"]["value"]["value"]) for m in row["members"])
        assert Decimal(row["totals"]["value"]["value"]) == members
    # Summing group subtotals equals the company total; nothing is counted twice.
    assert sum(Decimal(row["totals"]["value"]["value"]) for row in rows) == Decimal(
        company["totals"]["value"]["subtotal"]
    )


@pytest.mark.django_db
def test_dashboard_read_and_explanations_accept_group_scope(tree):
    response = tree.client.get(
        BASE + "/dashboard/read",
        {"kind": "week", "selected_date": WEEK.isoformat(), "group_ids": str(tree.main.pk)},
    )
    assert response.status_code == 200, response.content
    summary = response.json()["summary"]
    assert summary["project_count"] == 1
    assert summary["totals"]["value"]["value"] is None
    assert Decimal(summary["totals"]["value"]["subtotal"]) == Decimal("917.13")

    response = tree.client.get(
        BASE + "/explanations",
        {"kind": "week", "selected_date": WEEK.isoformat(), "group_ids": str(tree.child.pk)},
    )
    assert response.status_code == 422, response.content


@pytest.mark.django_db
def test_rank_and_week_totals_distinguish_hidden_members_from_missing_data(tree):
    common = {"kind": "week", "selected_date": WEEK.isoformat()}
    rank = tree.client.get(BASE + "/comparison", common).json()
    assert [(r["group_id"], r["rank"]) for r in rank["ranked_groups"]] == [(tree.single.pk, 1)]
    (excluded,) = rank["unranked"]
    assert excluded["reason"] == "permission_partial" and excluded["rank"] is None
    assert excluded["metrics"]["value"]["subtotal"] == "917.13"
    assert [p["project_id"] for p in excluded["members"]] == [tree.child.pk]
    count = OperatingWeeklyReport.objects.count()
    response = tree.client.get(
        BASE + "/reports/weekly-groups", {"start": WEEK.isoformat(), "end": "2026-10-29"}
    )
    assert response.status_code == 200, response.content
    (week,) = response.json()["items"]
    assert week["totals"]["value"]["subtotal"] == "1834.26"
    assert sum(Decimal(g["totals"]["value"]["subtotal"]) for g in week["groups"]) == Decimal(
        "1834.26"
    )
    main = next(g for g in week["groups"] if g["group_id"] == tree.main.pk)
    assert main["members"][0]["source"] == "REPORT" and main["members"][0]["report_id"]
    assert OperatingWeeklyReport.objects.count() == count


@pytest.mark.django_db
def test_failed_refresh_retains_rank_and_week_subtotals_only_within_visible_scope(tree):
    old = "2026-10-29T09:00:00+00:00"
    OperatingWeeklyReport.objects.update(
        calculation_status="FAILED", desired_version=2, result={**snapshot(), "computed_at": old}
    )
    query = {"kind": "week", "selected_date": WEEK.isoformat()}
    ranks = tree.client.get(BASE + "/comparison", query).json()
    (ranked,) = ranks["ranked_groups"]
    assert ranked["rank"] == 1 and ranked["group_id"] == tree.single.pk
    (partial,) = ranks["unranked"]
    assert partial["reason"] == "permission_partial"
    for group, project in [(ranked, tree.single), (partial, tree.child)]:
        profit = group["metrics"]["profit"]
        assert profit["complete"] is (group == ranked)
        assert profit["subtotal"] == "518.07" and "calculation:failed" in profit["issues"]
        (span,) = profit["stale_ranges"]
        assert span["project_id"] == project.pk
        assert (span["start"], span["end"]) == ("2026-10-23", "2026-10-29")
        assert datetime.fromisoformat(span["computed_at"]) == datetime.fromisoformat(old)
    (week,) = tree.client.get(
        BASE + "/reports/weekly-groups", {"start": WEEK.isoformat(), "end": "2026-10-29"}
    ).json()["items"]
    metric = week["totals"]["value"]
    assert metric["value"] is None and metric["subtotal"] == "1834.26"
    assert {span["project_id"] for span in metric["stale_ranges"]} == {
        tree.single.pk,
        tree.child.pk,
    }
    for group in week["groups"]:
        (member,) = group["members"]
        assert member["totals"]["value"]["value"] == "917.13"
        assert member["totals"]["value"]["stale_ranges"] == group["totals"]["value"]["stale_ranges"]


@pytest.mark.django_db
@pytest.mark.parametrize("mode", ["default", "positive"])
def test_break_even_excluded_from_profit_slots(tree, mode):
    week = snapshot()
    week.update(output_value="700.00", total_cost="700.00", profit="0.00", profit_margin="0")
    week["details"].update(
        value=metric("700.00"),
        cost=metric("700.00"),
        profit=metric("0.00"),
        internal_cost=metric("700.00"),
    )
    for day in week["daily"]:
        day.update(value="100", cost="100", profit="0")
    OperatingWeeklyReport.objects.filter(project=tree.single).update(result=week)
    query = {
        "kind": "week",
        "selected_date": WEEK.isoformat(),
        "project_ids": str(tree.single.pk),
        "mode": mode,
    }
    response = tree.client.get(BASE + "/comparison", query)
    assert response.status_code == 200
    result = response.json()
    rows = [(r["project_id"], r["profit"]) for r in result["items"]]
    assert rows == []
    assert result["ranked_groups"] == []


@pytest.mark.django_db
@pytest.mark.parametrize(
    "kind,day",
    [
        ("day", "0001-01-01"),
        ("day", "0001-01-07"),
        ("custom", "0001-01-05"),
        ("week", "9999-12-31"),
        ("month", "9999-12-01"),
        ("day", "9999-12-31"),
    ],
)
def test_impossible_comparison_period_returns_validation_error(tree, kind, day):
    query = dict(kind=kind, selected_date=day, project_ids=str(tree.single.pk))
    if kind == "custom":
        query["custom_end"] = day
    response = tree.client.get(BASE + "/summary", query)
    assert response.status_code == 422
