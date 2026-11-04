from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError

from granular_helpers import create_ready_actor
from modules.annotation.models import Customer, OperatingWeeklyReport, Project
from modules.annotation.models.operating_sources import OperatingExternalRate
from modules.annotation.operating_sources_schemas import ExternalRateInput, ExternalRateOut
from modules.annotation.use_cases.operations.source_maintenance import (
    list_operating_sources,
    save_external_rate,
)
from modules.iam.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture
def rate_context(settings):
    from tests.output_person_type_fixtures import ensure_output_person_type_seeds

    ensure_output_person_type_seeds()
    actor, person = create_ready_actor(settings, suffix="external-rate-manager")
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    customer = Customer.objects.create(customer_code="RATE", customer_name="Rate customer")
    project = Project.objects.create(
        project_code="RATE",
        project_name="Unquoted trial",
        status="TRIAL",
        customer=customer,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        pm=person,
    )
    return actor, project


def rate_values(**overrides):
    return {
        "person_type": "兼职",
        "pricing_method": "包时",
        "effective_from": date(2026, 10, 1),
        "unit_rate": "25",
        **overrides,
    }


def test_unquoted_rates_separate_stages_and_api_defaults_to_production(rate_context):
    actor, project = rate_context
    payload = ExternalRateInput(**rate_values())
    assert payload.work_stage == "PRODUCTION"
    production = save_external_rate(actor, project.pk, **payload.model_dump())
    trial = save_external_rate(actor, project.pk, **rate_values(work_stage="TRIAL"))
    assert production.pk != trial.pk
    assert ExternalRateOut.model_validate(trial).work_stage == "TRIAL"
    listed = list_operating_sources(actor, project.pk)
    assert listed["approved_quote"] is None
    assert listed["work_stages"] == ["TRIAL", "PRODUCTION"]
    assert set(listed["pricing_methods"]) == {"包时", "计件"}
    assert {row.work_stage for row in listed["rates"]} == {"TRIAL", "PRODUCTION"}


def test_stage_specific_write_keeps_permission_version_audit_and_invalidation(rate_context):
    from modules.audit.models import BusinessOperation

    actor, project = rate_context
    denied = User.objects.create_user(username="external-rate-denied")
    with pytest.raises(PermissionDenied):
        save_external_rate(denied, project.pk, **rate_values(work_stage="TRIAL"))
    row = save_external_rate(actor, project.pk, **rate_values(work_stage="TRIAL"))
    report = OperatingWeeklyReport.objects.create(
        project=project,
        week_start=date(2026, 10, 16),
        created_by=actor,
        idempotency_key="rate-invalidation",
        request_digest="rate-invalidation",
        first_submitted_at=timezone.now(),
    )
    previous = report.desired_version
    changed = save_external_rate(
        actor, project.pk, **rate_values(work_stage="TRIAL", unit_rate="26", version=row.version)
    )
    assert changed.version == 2
    with pytest.raises(HttpError) as conflict:
        save_external_rate(
            actor, project.pk, **rate_values(work_stage="TRIAL", unit_rate="27", version=1)
        )
    assert conflict.value.status_code == 409
    changed.refresh_from_db()
    report.refresh_from_db()
    assert changed.unit_rate == Decimal("26")
    assert report.desired_version == previous + 1
    assert BusinessOperation.objects.filter(
        action="operating_source.saved", object_id=row.pk
    ).exists()


def test_new_rate_cannot_create_same_stage_date_method_ambiguity(rate_context):
    actor, project = rate_context
    save_external_rate(actor, project.pk, **rate_values(work_stage="TRIAL"))
    with pytest.raises(HttpError) as conflict:
        save_external_rate(
            actor, project.pk, **rate_values(work_stage="TRIAL", pricing_method="计件")
        )
    assert conflict.value.status_code == 409
    assert OperatingExternalRate.objects.filter(project=project).count() == 1
    later = save_external_rate(
        actor,
        project.pk,
        **rate_values(work_stage="TRIAL", pricing_method="计件", effective_from=date(2026, 10, 2)),
    )
    assert later.pricing_method == "计件"


@pytest.mark.parametrize("method", ["包天", "包月"])
def test_legacy_hourly_methods_remain_editable_but_cannot_be_new_rates(rate_context, method):
    actor, project = rate_context
    with pytest.raises(HttpError) as invalid:
        save_external_rate(actor, project.pk, **rate_values(pricing_method=method))
    assert invalid.value.status_code == 422
    legacy = OperatingExternalRate.objects.create(
        project=project, updated_by=actor, **rate_values(pricing_method=method)
    )
    updated = save_external_rate(
        actor,
        project.pk,
        **rate_values(pricing_method=method, unit_rate="30", version=legacy.version),
    )
    assert updated.unit_rate == Decimal("30")
    assert updated.work_stage == "PRODUCTION"


def test_unknown_stage_is_rejected_without_creating_rate(rate_context):
    actor, project = rate_context
    with pytest.raises(HttpError) as invalid:
        save_external_rate(actor, project.pk, **rate_values(work_stage="TRAINING"))
    assert invalid.value.status_code == 422
    assert not OperatingExternalRate.objects.filter(project=project).exists()


def test_external_rate_api_round_trips_stage_and_rejects_invalid_stage(rate_context, client):
    from modules.iam.models import FeishuIdentity

    actor, project = rate_context
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    endpoint = f"/api/v1/annotation-projects/operating-sources/{project.pk}"
    payload = rate_values(work_stage="TRIAL", effective_from="2026-10-01")
    response = client.post(f"{endpoint}/rates", data=payload, content_type="application/json")
    assert response.status_code == 200
    assert response.json()["work_stage"] == "TRIAL"
    assert response.json()["unit_rate"] == "25"
    response = client.get(endpoint)
    assert response.status_code == 200
    assert response.json()["rates"][0]["work_stage"] == "TRIAL"
    invalid = client.post(
        f"{endpoint}/rates",
        data={**payload, "work_stage": "TRAINING"},
        content_type="application/json",
    )
    assert invalid.status_code == 422
    assert OperatingExternalRate.objects.filter(project=project).count() == 1


@pytest.mark.django_db(transaction=True)
def test_stage_migration_preserves_legacy_cost_rows_as_production(rate_context):
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    actor, project = rate_context
    before = [("annotation", "0093_project_metric_quantity_basis")]
    after = [("annotation", "0094_external_rate_work_stage")]
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    executor.migrate(before)
    try:
        historical = executor.loader.project_state(before).apps.get_model(
            "annotation", "OperatingExternalRate"
        )
        old = historical.objects.create(
            project_id=project.pk,
            updated_by_id=actor.pk,
            version=7,
            **rate_values(pricing_method="包月", unit_rate="12.345678"),
        )
        MigrationExecutor(connection).migrate(after)
        preserved = OperatingExternalRate.objects.get(pk=old.pk)
        assert preserved.work_stage == "PRODUCTION"
        assert preserved.pricing_method == "包月"
        assert preserved.unit_rate == Decimal("12.345678")
        assert preserved.version == 7
        assert preserved.updated_by_id == actor.pk
        assert preserved.project_id == project.pk
    finally:
        MigrationExecutor(connection).migrate(latest)


def test_custom_rate_uses_billing_key_and_disabled_existing_rate_remains_editable(rate_context):
    from modules.annotation.use_cases.output_person_type_registry import registry_snapshot
    from modules.annotation.use_cases.output_person_type_settings import (
        create_output_person_type,
        update_output_person_type,
    )

    actor, project = rate_context
    item = create_output_person_type(
        actor, name="定制团队", aliases=[], registry_version=registry_snapshot()["version"]
    )
    rate = save_external_rate(actor, project.pk, **rate_values(person_type=item["billing_key"]))
    listed = list_operating_sources(actor, project.pk)
    assert {"value": item["billing_key"], "label": "定制团队", "enabled": True} in listed[
        "person_type_options"
    ]
    update_output_person_type(
        actor,
        item["id"],
        name="改名团队",
        aliases=[],
        notes="",
        enabled=False,
        version=item["version"],
        registry_version=registry_snapshot()["version"],
    )
    edited = save_external_rate(
        actor,
        project.pk,
        **rate_values(person_type=item["billing_key"], unit_rate="30", version=rate.version),
    )
    assert edited.unit_rate == 30
    with pytest.raises(HttpError) as denied:
        save_external_rate(
            actor,
            project.pk,
            **rate_values(person_type=item["billing_key"], effective_from=date(2026, 11, 1)),
        )
    assert denied.value.status_code == 422
