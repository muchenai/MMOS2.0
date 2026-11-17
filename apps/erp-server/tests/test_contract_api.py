import pytest

from finance_test_helpers import grant_finance
from granular_helpers import create_ready_actor
from modules.iam.models import FeishuIdentity
from test_contract_projection import source as source

pytestmark = pytest.mark.django_db


def login(client, actor):
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()


def test_contract_routes_scope_and_typed_detail(client, settings, source):
    from modules.annotation.services import apply_contract_source_row
    from modules.integration.use_cases.contract_fields import field_status

    actor, _ = create_ready_actor(settings)
    login(client, actor)
    url = "/api/v1/annotation-projects/contracts"
    assert client.get(url).status_code == 403
    actor.is_superuser = True
    actor.save()
    row = apply_contract_source_row(
        source.pk,
        "row",
        1,
        {"合同名称": "synthetic", "合同总金额": "0"},
        field_status(source.field_mapping),
    )
    response = client.get(f"{url}/{row.pk}")
    assert response.status_code == 200
    assert response.json()["values"]["合同总金额"] == "0"
    assert len(response.json()["values"]) == 40
    from modules.integration.use_cases.contract_fields import EXCLUDED_MONTHLY_FIELDS

    assert len(EXCLUDED_MONTHLY_FIELDS) == 65
    assert not (set(response.json()["values"]) & set(EXCLUDED_MONTHLY_FIELDS))
    assert response.json()["field_status"]["合同月数"]["status"] == "source_unavailable"
    assert client.get(url + "?unexpected=1").status_code == 422


def test_configuration_discovery_needs_configure_permission(client, settings, source):
    from granular_helpers import activate_granular_permissions, grant_operation
    from modules.organization.models import Organization

    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    person.company = source.company
    person.save(update_fields=["company"])
    other = Organization.objects.create(
        organization_code="foreign", organization_name="Foreign", organization_type="COMPANY"
    )
    login(client, actor)
    url = "/api/v1/integrations/contract-sources/companies"
    assert client.get(url).status_code == 403
    grant_finance(person)
    grant = grant_operation(person, "integration.configure_contract_sources")
    assert client.get(url).json() == [
        {"id": source.company_id, "name": source.company.organization_name}
    ]
    assert other.pk not in [item["id"] for item in client.get(url).json()]
    grant.is_active = False
    grant.save(update_fields=["is_active"])
    assert client.get(url).status_code == 403


def test_mutations_reject_extra_fields_and_sync_permissions_are_independent(
    client, settings, source
):
    actor, _ = create_ready_actor(settings)
    login(client, actor)
    url = f"/api/v1/integrations/contract-sources/{source.pk}/sync"
    assert (
        client.post(
            url, data={"idempotency_key": "abc"}, content_type="application/json"
        ).status_code
        == 403
    )
    actor.is_superuser = True
    actor.save()
    assert (
        client.post(
            url,
            data={"idempotency_key": "abc", "unexpected": True},
            content_type="application/json",
        ).status_code
        == 422
    )


def test_capabilities_do_not_grant_contract_values(client, settings, source):
    from granular_helpers import activate_granular_permissions, grant_operation

    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    person.company = source.company
    person.save(update_fields=["company"])
    grant_finance(person)
    grant_operation(person, "integration.sync_contracts")
    login(client, actor)
    caps = client.get("/api/v1/integrations/contract-sources/capabilities").json()
    assert caps == {
        "view": False,
        "configure": False,
        "delete": False,
        "sync": True,
        "retry": False,
        "history": False,
    }
    assert client.get("/api/v1/annotation-projects/contracts").status_code == 403
    assert client.get("/api/v1/integrations/contract-sources/sync-options").json()["items"] == [
        {"id": source.pk, "company_id": source.company_id}
    ]
    assert client.get("/api/v1/integrations/contract-sources/history").status_code == 403


def test_sync_status_routes_are_scoped_and_do_not_expose_snapshot(client, settings, source):
    from modules.integration import services

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    login(client, actor)
    job = services.request_contract_sync(actor, source.pk, "api-status")
    url = f"/api/v1/integrations/contract-sources/jobs/{job.pk}"
    response = client.get(url)
    assert response.status_code == 200
    assert response.json()["state"] == "PENDING"
    assert response.json()["history_diagnostics"] == []
    assert "configuration" not in response.json()
    assert (
        client.get(f"/api/v1/integrations/contract-sources/{source.pk}/history").status_code == 200
    )


def test_config_rejects_extra_identity_retarget(client, settings, source):
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    login(client, actor)
    response = client.put(
        f"/api/v1/integrations/contract-sources/{source.pk}",
        data={
            "expected_version": 1,
            "field_mapping": {"合同名称": "field"},
            "sync_enabled": False,
            "weekday": None,
            "scheduled_time": None,
            "base_id": "replacement",
        },
        content_type="application/json",
    )
    assert response.status_code == 422


def test_source_entry_requires_exact_verified_coordinates(client, settings, source):
    from modules.annotation.services import apply_contract_source_row
    from modules.integration.use_cases.contract_fields import field_status

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    login(client, actor)
    row = apply_contract_source_row(
        source.pk, "entry", 1, {"合同名称": "synthetic"}, field_status(source.field_mapping)
    )
    url = f"/api/v1/annotation-projects/contracts/{row.pk}"
    assert client.get(url).json()["source_entry_url"] is None
    source.base_id = "GaUpbLz8hafuY5s71boc2u3XnZg"
    source.table_id = "tblqjsAQLyMg0oaC"
    source.view_id = "vewQdMYTvy"
    source.save(update_fields=["base_id", "table_id", "view_id"])
    assert (
        client.get(url).json()["source_entry_url"].startswith("https://zx6w57w0j34.feishu.cn/wiki/")
    )


def test_retry_only_discovers_no_history_or_contract_values(client, settings, source):
    from granular_helpers import activate_granular_permissions, grant_operation
    from modules.integration import services

    activate_granular_permissions()
    admin, _ = create_ready_actor(settings)
    admin.is_superuser = True
    admin.save()
    job = services.request_contract_sync(admin, source.pk, "retry-only")
    job.state = "FAILED"
    job.save(update_fields=["state"])
    actor, person = create_ready_actor(settings, suffix="retry")
    person.company = source.company
    person.save(update_fields=["company"])
    grant_finance(person)
    grant_operation(person, "integration.retry_contract_sync")
    login(client, actor)
    response = client.get("/api/v1/integrations/contract-sources/retry-options")
    assert response.status_code == 200
    assert response.json()["items"] == [
        {"id": str(job.pk), "source_id": source.pk, "state": "FAILED"}
    ]
    assert client.get(f"/api/v1/integrations/contract-sources/jobs/{job.pk}").status_code == 403
    assert client.get("/api/v1/annotation-projects/contracts").status_code == 403


def test_contract_http_rejects_extra_queries_and_coerced_config(client, settings, source):
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    login(client, actor)
    assert (
        client.get("/api/v1/integrations/contract-sources/history?unexpected=1").status_code == 422
    )
    response = client.put(
        f"/api/v1/integrations/contract-sources/{source.pk}",
        data={
            "expected_version": 1,
            "field_mapping": {"合同名称": "field"},
            "sync_enabled": 1,
            "weekday": None,
            "scheduled_time": None,
        },
        content_type="application/json",
    )
    assert response.status_code == 422


def test_source_options_are_bounded_and_report_scope_filtered_total(client, settings, source):
    from modules.integration.models import ContractSource

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    login(client, actor)
    ContractSource.objects.create(
        company=source.company,
        tenant_key="tenant2",
        app_id="app2",
        base_id="base2",
        table_id="table2",
        view_id="view2",
    )
    response = client.get("/api/v1/integrations/contract-sources/sync-options?offset=1&limit=1")
    assert response.status_code == 200
    assert response.json()["count"] == 2
    assert len(response.json()["items"]) == 1
    assert response.json()["offset"] == 1


def test_job_and_retry_options_have_bounded_scope_filtered_pages(client, settings, source):
    from modules.integration import services

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    login(client, actor)
    job = services.request_contract_sync(actor, source.pk, "page-job")
    job.state = "FAILED"
    job.save(update_fields=["state"])
    history = client.get(
        f"/api/v1/integrations/contract-sources/{source.pk}/history?offset=0&limit=1"
    ).json()
    retry = client.get(
        "/api/v1/integrations/contract-sources/retry-options?offset=0&limit=1"
    ).json()
    assert history["count"] == 1 and len(history["items"]) == 1
    assert retry["count"] == 1 and len(retry["items"]) == 1
