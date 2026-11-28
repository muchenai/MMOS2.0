"""Current-month summaries preserve mapping precedence with bounded page reads."""

from datetime import date, datetime
from decimal import localcontext

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from finance_test_helpers import business_values, grant_finance
from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.iam.models import User
from modules.organization.models import Organization, Position
from modules.payroll import services
from modules.payroll.models import PositionCostVersion

pytestmark = pytest.mark.django_db


@pytest.fixture
def costs(monkeypatch):
    class Clock:
        @staticmethod
        def now(tz):
            return datetime(2026, 11, 1, tzinfo=tz)

    monkeypatch.setattr("modules.payroll.use_cases.position_cost_maintenance.datetime", Clock)
    actor = User.objects.create_user(username="summary-admin", is_superuser=True)
    company = Organization.objects.create(
        organization_code="summary-company",
        organization_name="Company",
        organization_type="COMPANY",
    )
    positions = [
        Position.objects.create(
            position_code=f"summary-{index}", position_name=f"Position {index:02}", company=company
        )
        for index in range(20)
    ]
    return actor, positions


def _version(position, month, cost, *, name=None, deleted=False):
    return PositionCostVersion.objects.create(
        position=position,
        position_name=name or position.position_name,
        effective_month=date.fromisoformat(month + "-01"),
        daily_cost=cost,
        deleted_at=timezone.now() if deleted else None,
    )


def test_current_cost_summary_query_count_is_bounded_at_one_five_twenty_rows(costs):
    actor, positions = costs
    for position in positions:
        _version(position, "2026-10", "182.73")
        _version(position, "2026-12", "999.99")
    counts = []
    for limit in (1, 5, 20):
        with CaptureQueriesContext(connection) as queries:
            result = services.current_position_cost_summary(actor, limit=limit)
        counts.append(len(queries))
        assert business_values(result) == dict(
            items=[
                dict(
                    position_name=position.position_name,
                    month="2026-11",
                    daily_cost="182.73",
                    hourly_cost="22.84125",
                )
                for position in positions[:limit]
            ],
            total=20,
            offset=0,
            limit=limit,
        )
    print(f"position cost summary: queries at 1/5/20 = {counts}")
    assert max(counts) <= min(counts) + 1
    assert max(counts) <= 8


@pytest.mark.parametrize(
    "read",
    ["current_position_cost_summary", "list_position_costs", "position_cost_options"],
)
def test_each_cost_read_builds_the_finance_authorization_once(costs, settings, monkeypatch, read):
    from modules.iam.use_cases import finance_authorization as finance

    _, positions = costs
    _version(positions[0], "2026-10", "182.73")
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="summary-once")
    company = attach_company_fixture(person)
    Position.objects.filter(pk=positions[0].pk).update(company=company)
    grant_finance(person, "position_cost")
    for code in ("payroll.view_position_costs", "payroll.view_current_position_costs"):
        grant_operation(person, code, "all")
    builds = []
    summarize = finance.business_authorization_summary

    def counted(*args, **kwargs):
        builds.append(args[0].pk)
        return summarize(*args, **kwargs)

    # Granular mode summarizes the actor's grants once per finance context it builds.
    monkeypatch.setattr(finance, "business_authorization_summary", counted)
    for _ in range(2):
        builds.clear()
        result = getattr(services, read)(actor, limit=5)
        assert result["items"]
        assert builds == [actor.pk]


def test_current_cost_summary_retains_alias_mapping_null_deleted_and_future_rules(costs):
    actor, positions = costs
    for position in positions[:8]:
        _version(position, "2026-09", "182.73")
    _version(positions[0], "2026-11", "200.01")
    _version(positions[1], "2026-11", None)
    _version(positions[2], "2026-11", "999", deleted=True)
    _version(positions[3], "2026-12", "999")
    _version(positions[4], "2026-12", "999", name="Future alias")
    _version(positions[5], "2026-11", "0")
    _version(positions[6], "2026-09", "999", name="Deleted alias", deleted=True)
    for name, month in (
        ("Future alias", "2026-10"),
        (positions[5].position_name, "2026-10"),
        ("Deleted alias", "2026-11"),
        (positions[7].position_name, "2026-09"),
    ):
        PositionCostVersion.objects.create(
            position_name=name, effective_month=date.fromisoformat(month + "-01"), daily_cost="300"
        )
    with localcontext() as context:
        context.prec = 2
        result = services.current_position_cost_summary(actor, limit=9)
    assert [(item["daily_cost"], item["hourly_cost"]) for item in result["items"]] == [
        ("200.01", "25.00125"),
        (None, None),
        ("182.73", "22.84125"),
        ("182.73", "22.84125"),
        (None, None),
        ("0.00", "0.00"),
        ("182.73", "22.84125"),
        (None, None),
        (None, None),
    ]
    _version(positions[0], "2026-11", "0", deleted=True)
    PositionCostVersion.objects.filter(
        position=positions[0], deleted_at__isnull=True, effective_month=date(2026, 11, 1)
    ).update(daily_cost="208")
    assert (
        services.current_position_cost_summary(actor, limit=1)["items"][0]["daily_cost"] == "208.00"
    )


def test_summary_company_scope_and_grant_are_fresh_on_reused_actor(costs, settings):
    _, positions = costs
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="summary-reader")
    company = attach_company_fixture(person)
    grant_finance(person, "position_cost")
    Position.objects.filter(pk=positions[0].pk).update(company=company)
    other_company = Organization.objects.create(
        organization_code="summary-other-company",
        organization_name="Other company",
        organization_type="COMPANY",
    )
    Position.objects.filter(pk__in=[position.pk for position in positions[1:]]).update(
        company=other_company
    )
    grant = grant_operation(person, "payroll.view_current_position_costs", "all")
    result = services.current_position_cost_summary(actor)
    assert {item["position_name"] for item in result["items"]} == {
        positions[0].position_name,
        person.position.position_name,
    }
    grant.delete()
    with pytest.raises(PermissionDenied):
        services.current_position_cost_summary(actor)
