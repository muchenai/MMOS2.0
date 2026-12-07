from dataclasses import FrozenInstanceError, asdict
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)
from tests.test_project_cost_profit import costs as costs

from modules.annotation.decisions import ActionDecision
from modules.annotation.models import Customer, Project
from modules.annotation.use_cases.operations import project_costs
from modules.annotation.use_cases.operations.access import authorization
from modules.annotation.use_cases.operations.project_costs import project_cost_profit
from modules.iam.models import User

pytestmark = pytest.mark.django_db


def decide(actor, project, **kwargs):
    from modules.annotation.use_cases.operations.cost_visibility import cost_visibility_decision

    return cost_visibility_decision(actor, project, **kwargs)


@pytest.fixture
def visibility_case(settings):
    actor, person = create_ready_actor(settings, suffix="cost-visibility")
    _, other = create_ready_actor(settings, suffix="cost-visibility-other")
    activate_granular_permissions()
    grant_operation(person, "annotation.view_project", "self")
    grant_operation(person, "annotation.view_operating_reports", "self")
    customer = Customer.objects.create(customer_code="VIS", customer_name="可见性客户")
    projects = [
        Project.objects.create(
            project_code=f"VIS-{index}",
            project_name=f"可见性项目{index}",
            customer=customer,
            pm=owner,
            is_legacy=False,
            project_origin="HISTORICAL_IMPORT",
        )
        for index, owner in enumerate((person, other))
    ]
    return SimpleNamespace(actor=actor, person=person, project=projects[0], other=projects[1])


@pytest.mark.parametrize(
    "granted,expected",
    [
        ((), (False, False, False, False)),
        (("cost",), (True, False, False, False)),
        (("value",), (False, True, False, False)),
        (("profit",), (False, False, True, False)),
        (("value", "profit"), (False, True, True, True)),
        (("cost", "value", "profit"), (True, True, True, True)),
    ],
)
def test_readable_page_has_independent_amount_and_detail_decisions(
    visibility_case, granted, expected
):
    case = visibility_case
    for kind in granted:
        grant_operation(case.person, f"annotation.view_operating_{kind}", "self")

    decision = decide(case.actor, case.project)
    result = project_cost_profit(case.actor, case.project.pk)

    assert tuple(
        getattr(decision, key).allowed for key in ("cost", "value", "profit", "margin")
    ) == (expected)
    assert tuple(
        result["totals"][key]["permitted"] for key in ("cost", "value", "profit", "margin")
    ) == (expected)
    assert decision.details.allowed is False
    assert result["can_view_details"] is False
    assert result["rows"] == [] and result["row_count"] == 0
    assert result["amount_permissions"] == decision.amount_permissions
    for key in ("cost", "value", "profit"):
        field = getattr(decision, key)
        assert isinstance(field, ActionDecision)
        assert field.reason_codes == (
            () if key in granted else (f"permission.operating_{key}_not_allowed",)
        )


def test_amount_grants_cannot_cross_operating_scope_or_override_denials(visibility_case):
    case = visibility_case
    for key in ("cost", "value", "profit"):
        grant_operation(case.person, f"annotation.view_operating_{key}", "all")
    own = decide(case.actor, case.project)
    foreign = decide(case.actor, case.other)
    assert own.amount_permissions == {"cost": True, "value": True, "profit": True}
    assert foreign.amount_permissions == {"cost": False, "value": False, "profit": False}
    assert foreign.margin.allowed is False and foreign.details.allowed is False
    with pytest.raises(Http404):
        project_cost_profit(case.actor, case.other.pk)

    grant_operation(case.person, "annotation.view_operating_cost", "self", effect="deny")
    denied = decide(case.actor, case.project)
    assert denied.cost.allowed is False
    assert denied.value.allowed is True and denied.profit.allowed is True
    grant_operation(case.person, "annotation.view_operating_reports", "self", effect="deny")
    assert decide(case.actor, case.project).amount_permissions == {
        "cost": False,
        "value": False,
        "profit": False,
    }
    with pytest.raises(Http404):
        project_cost_profit(case.actor, case.project.pk)


def test_field_decisions_do_not_replace_project_page_guard(visibility_case):
    case = visibility_case
    grant_operation(case.person, "annotation.view_operating_reports", "all")
    grant_operation(case.person, "annotation.view_operating_cost", "all")
    assert decide(case.actor, case.other).cost.allowed is True
    with pytest.raises(Http404):
        project_cost_profit(case.actor, case.other.pk)


def test_page_guards_keep_existing_error_order_before_query_validation(visibility_case):
    case = visibility_case
    grant_operation(case.person, "annotation.view_project", "all", effect="deny")
    with pytest.raises(PermissionDenied):
        project_cost_profit(case.actor, case.project.pk, offset=-1)
    with pytest.raises(PermissionDenied):
        project_cost_profit(case.actor, 99999999, offset=-1)


def test_position_cost_read_grant_does_not_open_personnel_details(visibility_case):
    case = visibility_case
    grant_operation(case.person, "annotation.view_operating_cost", "self")
    grant_operation(case.person, "payroll.view_position_costs", "all")
    decision = decide(case.actor, case.project)
    assert decision.cost.allowed is True
    assert decision.details == ActionDecision(
        False, ("permission.project_cost_details_not_allowed",)
    )


def test_valid_superuser_retains_details_without_any_cost_records(visibility_case):
    case = visibility_case
    User.objects.filter(pk=case.actor.pk).update(is_superuser=True)
    decision = decide(case.actor, case.project)
    result = project_cost_profit(case.actor, case.project.pk)
    assert decision.details == ActionDecision(True)
    assert decision.amount_permissions == {"cost": True, "value": True, "profit": True}
    assert result["can_view_details"] is True
    assert result["totals"]["cost"]["permitted"] is True
    assert result["totals"]["cost"]["value"] is None
    assert result["totals"]["cost"]["issues"] == ["no_records"]
    assert result["rows"] == [] and result["row_count"] == 0


@pytest.mark.parametrize("invalidated", ["superuser", "active", "integration"])
def test_stale_superuser_cannot_keep_personnel_details(visibility_case, invalidated):
    case = visibility_case
    case.actor.is_superuser = True
    case.actor.save(update_fields=["is_superuser"])
    assert decide(case.actor, case.project).details.allowed is True
    updates = {
        "superuser": {"is_superuser": False},
        "active": {"is_active": False},
        "integration": {
            "is_integration_principal": True,
            "is_superuser": False,
            "is_staff": False,
            "password": "!",
        },
    }
    User.objects.filter(pk=case.actor.pk).update(**updates[invalidated])
    decision = decide(case.actor, case.project)
    assert decision.details.allowed is False
    assert "permission.project_cost_details_not_allowed" in decision.details.reason_codes


def test_decisions_are_immutable_permission_only_and_do_not_read_cost_data(visibility_case):
    case = visibility_case
    grant_operation(case.person, "annotation.view_operating_cost", "self")
    forbidden_tables = (
        "annotation_operating_weekly_report",
        "project_output_fact",
        "project_output_sync_job",
        "operating_external_rate",
        "position_cost_version",
    )
    with CaptureQueriesContext(connection) as queries:
        decision = decide(case.actor, case.project)
    assert all(query["sql"].lstrip().upper().startswith("SELECT") for query in queries)
    assert not any(table in query["sql"].lower() for table in forbidden_tables for query in queries)
    assert decision.cost.allowed is True
    assert set(asdict(decision)) == {"cost", "value", "profit", "margin", "details"}
    assert all(
        isinstance(value, (bool, tuple))
        for field in asdict(decision).values()
        for value in field.values()
    )
    with pytest.raises(FrozenInstanceError):
        decision.cost = ActionDecision(False)
    with pytest.raises(FrozenInstanceError):
        decision.cost.allowed = False


def test_supplied_authorization_reuses_amount_scope_snapshot(visibility_case):
    case = visibility_case
    grant_operation(case.person, "annotation.view_operating_value", "self")
    auth = authorization(case.actor)
    with CaptureQueriesContext(connection) as queries:
        decision = decide(case.actor, case.project, auth=auth)
    assert decision.amount_permissions == {"cost": False, "value": True, "profit": False}
    assert not any(
        table in query["sql"].lower()
        for table in ("iam_permissionscope", "iam_businesspermissioncutover")
        for query in queries
    )


def test_revocation_during_calculation_clears_personnel_rows_and_redacts_final_amounts(
    costs, monkeypatch
):
    actor, person, project, _, _ = costs
    activate_granular_permissions()
    grant_operation(person, "annotation.view_project", "self")
    grant_operation(person, "annotation.view_operating_reports", "self")
    grant_operation(person, "annotation.view_operating_cost", "self")
    before = project_cost_profit(actor, project.pk)
    assert before["row_count"] == 2 and before["can_view_details"] is True
    original_enrich = project_costs._enrich

    def revoke_details_after_calculation(report, *, source_reads=None):
        enriched = original_enrich(report, source_reads=source_reads)
        # The real user is demoted after the early collection guard; the caller
        # intentionally retains its stale superuser object for this request.
        User.objects.filter(pk=actor.pk).update(is_superuser=False)
        return enriched

    monkeypatch.setattr(project_costs, "_enrich", revoke_details_after_calculation)
    result = project_cost_profit(actor, project.pk)

    assert result["can_view_details"] is False
    assert result["rows"] == [] and result["row_count"] == 0
    assert result["totals"]["cost"]["permitted"] is True
    assert result["totals"]["cost"]["value"] == "262"
    for key in ("value", "profit", "margin"):
        assert result["totals"][key]["permitted"] is False
        assert result["totals"][key]["value"] is None


def test_standalone_cost_detail_permission_respects_scope_prerequisite_and_denies(visibility_case):
    case = visibility_case
    grant_operation(case.person, "annotation.view_project", "all")
    grant_operation(case.person, "annotation.view_operating_reports", "all")
    grant_operation(case.person, "annotation.view_operating_cost", "all")
    grant_operation(case.person, "annotation.view_project_cost_details", "self")

    assert decide(case.actor, case.project).details == ActionDecision(True)
    assert project_cost_profit(case.actor, case.project.pk)["can_view_details"] is True
    assert decide(case.actor, case.other).details == ActionDecision(
        False, ("permission.project_cost_details_not_allowed",)
    )
    assert project_cost_profit(case.actor, case.other.pk)["can_view_details"] is False

    grant_operation(case.person, "annotation.view_project_cost_details", "all")
    assert decide(case.actor, case.other).details == ActionDecision(True)
    assert project_cost_profit(case.actor, case.other.pk)["can_view_details"] is True

    grant_operation(case.person, "annotation.view_project_cost_details", "self", effect="deny")
    assert decide(case.actor, case.project).details == ActionDecision(
        False, ("permission.project_cost_details_not_allowed",)
    )
    assert decide(case.actor, case.other).details == ActionDecision(True)

    grant_operation(case.person, "annotation.view_project_cost_details", "all", effect="deny")
    assert decide(case.actor, case.other).details == ActionDecision(
        False, ("permission.project_cost_details_not_allowed",)
    )


def test_detail_permission_alone_cannot_bypass_missing_operating_cost(visibility_case):
    case = visibility_case
    grant_operation(case.person, "annotation.view_project_cost_details", "all")
    decision = decide(case.actor, case.project)
    result = project_cost_profit(case.actor, case.project.pk)
    assert decision.cost.allowed is False
    assert decision.details == ActionDecision(False, ("permission.operating_cost_not_allowed",))
    assert result["can_view_details"] is False
    assert result["rows"] == [] and result["row_count"] == 0


def test_revoking_detail_permission_during_calculation_clears_ordinary_user_rows(
    costs, monkeypatch
):
    actor, person, project, _, _ = costs
    activate_granular_permissions()
    User.objects.filter(pk=actor.pk).update(is_superuser=False)
    actor.refresh_from_db()
    grant_operation(person, "annotation.view_project", "self")
    grant_operation(person, "annotation.view_operating_reports", "self")
    grant_operation(person, "annotation.view_operating_cost", "self")
    grant_operation(person, "annotation.view_project_cost_details", "self")
    before = project_cost_profit(actor, project.pk)
    assert before["row_count"] == 2 and before["can_view_details"] is True
    original_enrich = project_costs._enrich

    def deny_details_after_calculation(report, *, source_reads=None):
        enriched = original_enrich(report, source_reads=source_reads)
        grant_operation(person, "annotation.view_project_cost_details", "self", effect="deny")
        return enriched

    monkeypatch.setattr(project_costs, "_enrich", deny_details_after_calculation)
    result = project_cost_profit(actor, project.pk)
    assert result["can_view_details"] is False
    assert result["rows"] == [] and result["row_count"] == 0
    assert result["totals"]["cost"]["permitted"] is True
    assert result["totals"]["cost"]["value"] == "262"


def test_legacy_mode_keeps_personnel_details_restricted_to_superuser(visibility_case):
    from django.contrib.auth.models import Permission

    from modules.iam.models import BusinessPermissionCutover

    case = visibility_case
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    case.actor.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="view_project_cost_details"
        )
    )
    decision = decide(case.actor, case.project)
    assert decision.details == ActionDecision(
        False, ("permission.position_cost_management_required",)
    )
    User.objects.filter(pk=case.actor.pk).update(is_superuser=True)
    assert decide(case.actor, case.project).details == ActionDecision(True)
