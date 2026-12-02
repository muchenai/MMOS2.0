from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from modules.audit.models import BusinessOperation
from modules.iam.finance_field_catalog import FINANCE_FIELDS, FINANCE_WORKSPACE
from modules.iam.models import FeishuIdentity
from modules.payroll import services
from modules.payroll.models import CostGradeRateChange, MonthlyCostLabelRate


@pytest.fixture
def finance(settings):
    actor, person = create_ready_actor(settings)
    attach_company_fixture(person)
    activate_granular_permissions()
    grant_operation(person, FINANCE_WORKSPACE)
    return actor, person


def grant_fields(person, *, edit=False, amounts=True):
    catalog = FINANCE_FIELDS["position_cost"]
    for key in [
        "position_name",
        "effective_month",
        *(["daily_cost", "hourly_cost"] if amounts else []),
    ]:
        grant_operation(person, catalog[key].code())
    if edit:
        for key in ("effective_month", "daily_cost"):
            grant_operation(person, catalog[key].code("edit"))


def grade(actor, month, label="L3"):
    return next(r for r in services.cost_grade_rates(actor, month)["items"] if r["label"] == label)


@pytest.mark.django_db
def test_grade_http_edit_requires_authority_and_valid_price(finance, client):
    actor, person = finance
    grant_operation(person, "payroll.view_position_costs")
    grant_fields(person, edit=True)
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    path = "/api/v1/payroll/cost-grade-rates"
    page = client.get(path, {"month": "2026-12"})
    assert page.status_code == 200
    row = next(r for r in page.json()["items"] if r["label"] == "L3")
    assert row["hourly_rate"] == "64.6875"
    assert not page.json()["can_edit"]
    payload = {"month": "2027-03", "daily_rate": "600.01", "expected_version": row["version"]}

    def save(data):
        return client.put(path + "/L3", data, content_type="application/json")

    assert save(payload).status_code == 403
    grant_operation(person, "payroll.maintain_cost_grade_rates")
    assert save({**payload, "month": "2026-11"}).status_code == 422
    assert save({**payload, "daily_rate": "0.000"}).status_code == 422
    assert save(payload).status_code == 200
    assert client.get(path, {"month": "2027-12"}).json()["items"][3]["daily_rate"] == "600.01"
    assert save({**payload, "daily_rate": "500.33"}).status_code == 409


@pytest.mark.django_db
def test_month_boundary_optimistic_version_replay_audit_and_import_protection(finance):
    actor, person = finance
    grant_operation(person, "payroll.view_position_costs")
    grant_operation(person, "payroll.maintain_cost_grade_rates")
    grant_fields(person, edit=True)
    april = grade(actor, "2027-04")
    assert april["effective_month"] == "2026-12"
    assert april["daily_rate"] == "517.50"
    with patch("modules.annotation.services.invalidate_grade_costs") as invalidate:
        services.set_cost_grade_rate(
            actor, "L3", month="2027-04", daily_rate="640.01", expected_version=april["version"]
        )
        invalidate.assert_called_once_with("L3", date(2027, 4, 1), None)
        january = grade(actor, "2027-01")
        put = dict(month="2027-01", daily_rate="600.00", expected_version=january["version"])
        services.set_cost_grade_rate(actor, "L3", **put)
        invalidate.assert_called_with("L3", date(2027, 1, 1), date(2027, 4, 1))
        services.set_cost_grade_rate(actor, "L3", **put)
        assert invalidate.call_count == 2
        with pytest.raises(HttpError) as inherited_stale:
            services.set_cost_grade_rate(
                actor, "L3", month="2027-03", daily_rate="612.00", expected_version=april["version"]
            )
        assert inherited_stale.value.status_code == 409
        with pytest.raises(HttpError) as stale:
            services.set_cost_grade_rate(actor, "L3", **{**put, "daily_rate": "600.01"})
        assert stale.value.status_code == 409
        december = grade(actor, "2026-12")
        services.set_cost_grade_rate(
            actor, "L3", month="2026-12", daily_rate="535.00", expected_version=december["version"]
        )
        imported = {
            label: (value, "rec-" + label)
            for label, value in services.december_cost_rates().items()
        }
        imported["L3"] = (Decimal("900"), "rec-L3")
        services.publish_december_cost_rates(imported)
    assert services.monthly_cost_rates(date(2026, 11, 1)) == {}
    assert services.december_cost_rates()["L3"] == Decimal("535.00")
    assert services.monthly_cost_rates(date(2027, 3, 1))["L3"] == Decimal("600.00")
    assert grade(actor, "2027-05")["daily_rate"] == "640.01"
    logs = BusinessOperation.objects.filter(actor=actor, action="payroll.cost_grade_rate_changed")
    assert logs.count() == 3
    assert "535.00" not in str(list(logs.values("before", "after")))
    december_edit = CostGradeRateChange.objects.get(rate__month=date(2026, 12, 1), actor=actor)
    assert (december_edit.previous_rate, december_edit.daily_rate) == (
        Decimal("517.50"),
        Decimal("535.00"),
    )


@pytest.mark.django_db
def test_company_position_writer_cannot_edit_global_rate(finance):
    actor, person = finance
    grant_operation(person, "payroll.view_position_costs")
    grant_operation(person, "payroll.change_position_costs")
    grant_fields(person, edit=True)
    before = grade(actor, "2026-12")
    assert not services.cost_grade_rates(actor, "2026-12")["can_edit"]
    with pytest.raises(PermissionDenied):
        services.set_cost_grade_rate(
            actor, "L3", month="2026-12", daily_rate="550.00", expected_version=before["version"]
        )
    assert MonthlyCostLabelRate.objects.get(
        month=date(2026, 12, 1), label="L3"
    ).daily_rate == Decimal("517.50")


@pytest.mark.django_db
def test_summary_month_and_sensitive_fields_are_enforced(finance):
    actor, person = finance
    grant_operation(person, "payroll.view_current_position_costs")
    grant_fields(person, amounts=False)
    with patch(
        "modules.payroll.use_cases.cost_grade_rates.timezone.localdate",
        return_value=date(2027, 2, 14),
    ):
        summary = services.cost_grade_rates(actor)
        assert len(summary["items"]) == 16 and summary["month"] == "2027-02"
        assert not summary["can_edit"]
        assert all(r["daily_rate"] is None and r["hourly_rate"] is None for r in summary["items"])
        with pytest.raises(PermissionDenied):
            services.cost_grade_rates(actor, "2027-01")
