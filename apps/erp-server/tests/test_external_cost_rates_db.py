from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from ninja.errors import HttpError

import test_operating_sources_db as source_tests
from modules.annotation.models import OperatingExternalRate, ProjectOutputFact, ProjectOutputSyncJob
from modules.annotation.use_cases.operations.aggregation import calculate_week
from modules.annotation.use_cases.operations.external_cost_rates import select_external_cost_rate
from modules.annotation.use_cases.operations.source_maintenance import (
    list_operating_sources,
    operating_source_options,
    save_external_rate,
)
from modules.annotation.use_cases.operations.sources import load_report_sources

data = source_tests.data
pytestmark = pytest.mark.django_db


def save(
    actor,
    project,
    method="计件",
    *,
    person_type="兼职",
    effective_from=date(2026, 10, 1),
    **changes,
):
    return save_external_rate(
        actor,
        project.pk,
        person_type=person_type,
        pricing_method=method,
        effective_from=effective_from,
        **({"unit_rate": "2"} | changes),
    )


def test_new_rate_cannot_create_second_cost_basis_on_same_effective_day(data):
    actor, _, project, _ = data
    save(actor, project)
    with pytest.raises(HttpError) as conflict:
        save(actor, project, "包时")
    assert conflict.value.status_code in {409, 422}
    assert OperatingExternalRate.objects.filter(project=project).count() == 1


@pytest.mark.parametrize("alias_first", [False, True])
def test_new_rate_rejects_same_day_alias_cost_basis_conflict_in_both_orders(data, alias_first):
    actor, _, project, _ = data
    entries = [("方案一", "包时"), ("台湾晶赞", "计件")]
    if alias_first:
        entries.reverse()
    original = save(actor, project, entries[0][1], person_type=entries[0][0])
    with pytest.raises(HttpError) as conflict:
        save(actor, project, entries[1][1], person_type=entries[1][0])
    assert conflict.value.status_code == 409
    assert OperatingExternalRate.objects.filter(project=project).count() == 1
    original.refresh_from_db()
    assert original.unit_rate == Decimal(2)
    assert original.version == 1


@pytest.mark.parametrize("alias_first", [False, True])
def test_same_day_exact_piece_rate_can_override_legacy_piece_alias(data, alias_first):
    actor, _, project, _ = data
    categories = ["方案一", "台湾晶赞"]
    if alias_first:
        categories.reverse()
    for category in categories:
        save(actor, project, person_type=category, unit_rate="3" if category == "方案一" else "2")
    selected = select_external_cost_rate(
        OperatingExternalRate.objects.filter(project=project),
        person_type="方案一",
        business_date=date(2026, 10, 1),
    )
    assert OperatingExternalRate.objects.filter(project=project).count() == 2
    assert selected.issue is None
    assert selected.rate.person_type == "方案一"
    assert selected.rate.unit_rate == Decimal(3)


@pytest.mark.parametrize("alias_first", [False, True])
def test_alias_cost_basis_can_change_on_later_effective_day(data, alias_first):
    actor, _, project, _ = data
    entries = [("方案一", "包时"), ("台湾晶赞", "计件")]
    if alias_first:
        entries.reverse()
    original = save(actor, project, entries[0][1], person_type=entries[0][0])
    later = save(
        actor,
        project,
        entries[1][1],
        person_type=entries[1][0],
        effective_from=date(2026, 10, 2),
    )
    rates = list(OperatingExternalRate.objects.filter(project=project))
    for day, expected in ((date(2026, 10, 1), original), (date(2026, 10, 2), later)):
        selected = select_external_cost_rate(rates, person_type="方案一", business_date=day)
        assert selected.issue is None
        assert selected.rate.pk == expected.pk


@pytest.mark.parametrize("category", ["方案一", "台湾晶赞"])
def test_existing_alias_conflict_does_not_prevent_versioned_amount_update(data, category):
    actor, _, project, _ = data
    rates = {
        person_type: OperatingExternalRate.objects.create(
            project=project,
            person_type=person_type,
            pricing_method=method,
            effective_from=date(2026, 10, 1),
            unit_rate=Decimal(2),
            updated_by=actor,
        )
        for person_type, method in (("方案一", "包时"), ("台湾晶赞", "计件"))
    }
    existing = rates[category]
    updated = save(
        actor,
        project,
        existing.pricing_method,
        person_type=category,
        unit_rate="3",
        version=existing.version,
    )
    assert updated.pk == existing.pk
    assert updated.version == 2
    assert updated.unit_rate == Decimal(3)
    assert OperatingExternalRate.objects.filter(project=project).count() == 2
    other = rates["台湾晶赞" if category == "方案一" else "方案一"]
    other.refresh_from_db()
    assert other.version == 1
    assert other.unit_rate == Decimal(2)


def test_later_effective_day_can_switch_cost_basis_and_update_correct_version(data):
    actor, _, project, _ = data
    original = save(actor, project)
    later = save(actor, project, "包时", effective_from=date(2026, 10, 2))
    updated = save(
        actor,
        project,
        "包时",
        effective_from=date(2026, 10, 2),
        unit_rate="5",
        version=later.version,
    )
    assert updated.pk == later.pk
    assert updated.version == 2
    original.refresh_from_db()
    assert original.version == 1
    assert original.unit_rate == Decimal(2)
    with pytest.raises(HttpError) as conflict:
        save(actor, project, "包时", effective_from=date(2026, 10, 2), version=1)
    assert conflict.value.status_code == 409


@pytest.mark.parametrize("method", ["包天", "包月"])
def test_new_legacy_cost_basis_is_rejected_but_existing_amount_can_be_updated(data, method):
    actor, _, project, _ = data
    with pytest.raises(HttpError) as invalid:
        save(actor, project, method)
    assert invalid.value.status_code == 422
    legacy = OperatingExternalRate.objects.create(
        project=project,
        person_type="兼职",
        pricing_method=method,
        effective_from=date(2026, 10, 1),
        unit_rate=Decimal(2),
        updated_by=actor,
    )
    updated = save(actor, project, method, unit_rate="3", version=legacy.version)
    assert updated.pk == legacy.pk
    assert updated.unit_rate == 3
    assert updated.version == 2
    assert updated.pricing_method == method


def test_cost_options_only_offer_new_supported_cost_bases_and_keep_legacy_rows_readable(data):
    actor, _, project, _ = data
    OperatingExternalRate.objects.create(
        project=project,
        person_type="兼职",
        pricing_method="包月",
        effective_from=date(2026, 10, 1),
        unit_rate=Decimal(2),
        updated_by=actor,
    )
    assert operating_source_options(actor)["pricing_methods"] == ["计件", "包时"]
    result = list_operating_sources(actor, project.pk)
    assert result["pricing_methods"] == ["计件", "包时"]
    assert result["rates"][0].pricing_method == "包月"


@pytest.fixture
def output_report(data):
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
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        source_record_key="cost-basis",
        business_key="cost-basis",
        person_key="external",
        person_name="外部人员",
        person_type="EXTERNAL",
        work_date=start,
        work_type="标注",
        attendance_hours=4,
        settlement_hours=3,
        output_quantity=12,
        effective_quantity=9,
        trial_cost=0,
        raw_fields={"质检通过量": "7", "外部人员类型": "兼职"},
    )
    return SimpleNamespace(
        project=project,
        week_start=start,
        first_submitted_at=None,
        pk=None,
        version=1,
        desired_version=1,
    )


def test_source_adapter_loads_cost_rate_and_output_without_customer_quote(data, output_report):
    actor, _, project, _ = data
    save(actor, project)
    source = load_report_sources(output_report)
    assert source["quote"] is None
    assert source["issues"] == ()
    item = source["inputs"][0]
    assert item.output_quantity == 12
    assert item.cost_pricing_method == "计件"
    assert item.external_rate == 2
    assert item.cost_rate_issue is None
    result = calculate_week(
        source["inputs"],
        pricing_method=None,
        unit_price=None,
        checked_quantity=None,
        subsidy=None,
        extra_cost=None,
    )
    assert result.metrics["cost"].value == 24
    assert result.metrics["cost"].issues == ()


@pytest.mark.parametrize("ambiguous", [False, True])
def test_source_adapter_keeps_rate_errors_out_of_output_issues(data, output_report, ambiguous):
    actor, _, project, _ = data
    if ambiguous:
        for method in ("计件", "包时"):
            OperatingExternalRate.objects.create(
                project=project,
                person_type="兼职",
                pricing_method=method,
                effective_from=date(2026, 10, 1),
                unit_rate=Decimal(2),
                updated_by=actor,
            )
    source = load_report_sources(output_report)
    assert source["issues"] == ()
    item = source["inputs"][0]
    assert item.issues == ()
    assert item.cost_rate_issue == (
        "ambiguous:external_rate" if ambiguous else "missing:external_rate"
    )
    result = calculate_week(
        source["inputs"],
        pricing_method="计件",
        unit_price=Decimal("1.06"),
        checked_quantity=None,
        subsidy=None,
        extra_cost=None,
    )
    assert result.metrics["value"].value == 9
    assert result.metrics["value"].issues == ()
    assert result.metrics["cost"].value is None
