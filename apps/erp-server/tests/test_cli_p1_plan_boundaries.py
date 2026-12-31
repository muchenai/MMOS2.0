"""真实 Session/Bearer 请求；计划 GET 和回执查询不能依赖 Pytest 的隐式事务。"""

import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from django.core.cache import cache
from django.db import OperationalError, connections, transaction
from tests.granular_helpers import grant_operation
from tests.test_cli_auth import pair, post
from tests.test_organization_scope import roster as roster

from modules.assistant.models import CommandExecution, CommandPlan
from modules.audit.models import BusinessOperation
from modules.integration import services as integration
from modules.integration.models import ContractSource, ContractSyncJob
from modules.organization.models import Organization, WorkLocation

pytestmark = pytest.mark.django_db(transaction=True)
PLANS = "/api/v1/assistant/plans"
LOOKUP = "/api/v1/assistant/executions/lookup"
SYNC = "integration.contract-source.sync"
UPDATE = "org.department.update"
PROFILE = "org.structure.department.update"
DELETE = "org.structure.department.delete"


def headers_for(client, browser, settings, *scopes, confirm_high_risk=True):
    settings.MMOS_CLI_INSTANCE_ID = "cli-plan-boundaries"
    cache.clear()
    _, tokens = pair(client, browser, list(scopes), confirm_high_risk=confirm_high_risk)
    return {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}


def data(response):
    assert response.status_code == 200, response.content
    return response.json()["data"]


def plan(client, headers, command, params):
    return post(
        client,
        PLANS,
        {"command_id": command, "operation_revision": "1", "params": params},
        **headers,
    )


def execute(client, headers, url, key):
    return post(client, url + "/execute", {"idempotency_key": key}, **headers)


def receipt(client, headers, command, key):
    return post(client, LOOKUP, {"command_id": command, "idempotency_key": key}, **headers)


@pytest.fixture
def contract(client, settings, roster):
    grant_operation(roster.person, "iam.access_finance")
    grant = grant_operation(roster.person, "integration.sync_contracts")
    source = ContractSource.objects.create(
        company=roster.company,
        tenant_key="fixture-tenant",
        app_id="fixture-app",
        base_id="fixture-base",
        table_id="fixture-table",
        view_id="fixture-view",
        field_mapping={"合同名称": "fixtureField"},
        schema_digest="a" * 64,
    )
    headers = headers_for(client, roster.client, settings, "integration:contract-source:sync")
    params = {"source_id": source.pk, "idempotency_key": "fixture-sync"}
    return source, grant, headers, params


@pytest.mark.parametrize(
    "change", [{"field_mapping": {"合同名称": "differentField"}}, {"mapping_version": 2}]
)
def test_changed_contract_configuration_never_enqueues_a_confirmed_plan(
    client, roster, contract, change
):
    source, _, headers, params = contract
    p = data(plan(client, headers, SYNC, params))
    assert p["impact"]["mapping_version"] == 1
    assert len(p["bindings"]["configuration_digest"]) == 64
    assert all(
        private not in json.dumps(p) for private in (source.base_id, source.view_id, "fixtureField")
    )
    url = f"{PLANS}/{p['id']}"
    assert data(post(roster.client, url + "/confirmation", {}))["status"] == "CONFIRMED"
    ContractSource.objects.filter(pk=source.pk).update(**change)
    response = execute(client, headers, url, params["idempotency_key"])
    assert response.status_code == 409 and response.json()["error"]["code"] == "PLAN_STALE", (
        response.content
    )
    assert not ContractSyncJob.objects.exists() and not CommandExecution.objects.exists()
    assert CommandPlan.objects.get(pk=p["id"]).consumed_at is None


def test_unchanged_source_stays_locked_until_job_and_receipt_are_published(
    client, roster, contract, monkeypatch
):
    source, _, headers, params = contract
    submitted = []
    monkeypatch.setattr("modules.integration.use_cases.contract_sync._dispatch", submitted.append)
    request_job = integration.request_contract_sync

    def competing_configuration_writer():
        try:
            with transaction.atomic():
                ContractSource.objects.select_for_update(nowait=True).get(pk=source.pk)
        except OperationalError as error:
            return error.__cause__.sqlstate
        finally:
            connections.close_all()
        return "unlocked"

    def checked_request(*args, **kwargs):
        with ThreadPoolExecutor(max_workers=1) as pool:
            assert pool.submit(competing_configuration_writer).result(timeout=10) == "55P03"
        return request_job(*args, **kwargs)

    monkeypatch.setattr(integration, "request_contract_sync", checked_request)
    p = data(plan(client, headers, SYNC, params))
    url = f"{PLANS}/{p['id']}"
    assert p["status"] == "CONFIRMED" and p["confirmed_via_grant"] is True
    assert data(roster.client.get(url + "/confirmation"))["status"] == "CONFIRMED"
    data(post(roster.client, url + "/confirmation", {}))
    result = data(execute(client, headers, url, params["idempotency_key"]))
    job = ContractSyncJob.objects.get()
    assert result["id"] == str(job.pk) and submitted == [job.pk]
    assert job.request_digest == p["bindings"]["configuration_digest"]


def test_sync_plan_requires_current_company_and_operation(client, roster, contract):
    source, grant, headers, params = contract
    p = data(plan(client, headers, SYNC, params))
    url = f"{PLANS}/{p['id']}"
    other = Organization.objects.create(
        organization_type="COMPANY", organization_name="其他公司", organization_code="fixture-other"
    )
    ContractSource.objects.filter(pk=source.pk).update(company=other)
    assert plan(client, headers, SYNC, params).status_code == 403
    assert roster.client.get(url + "/confirmation").status_code == 403
    ContractSource.objects.filter(pk=source.pk).update(company=roster.company)
    data(post(roster.client, url + "/confirmation", {}))
    grant.is_active = False
    grant.save(update_fields=["is_active"])
    assert execute(client, headers, url, params["idempotency_key"]).status_code == 403
    assert not ContractSyncJob.objects.exists()


def test_work_location_update_plan_requires_current_edit_permission(client, settings, roster):
    location = WorkLocation.objects.create(
        code="fixture-site",
        name="测试中心",
        address="测试路 1 号",
        status="PREPARING",
        validity_mode="ALWAYS_DISABLED",
        creation_key=uuid4(),
        created_by=roster.actor,
    )
    command = "org.work-location.update"
    params = {
        "location_id": location.pk,
        "expected_version": location.version,
        "name": location.name,
        "address": location.address,
        "status": "IN_USE",
        "validity_mode": "ALWAYS_ENABLED",
    }
    headers = headers_for(
        client,
        roster.client,
        settings,
        "organization:read",
        "organization:write",
        confirm_high_risk=False,
    )
    view = grant_operation(roster.person, "organization.view_work_locations")
    denied = plan(client, headers, command, params)
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "FORBIDDEN"
    assert not CommandPlan.objects.exists()

    edit = grant_operation(roster.person, "organization.edit_work_location")
    planned = data(plan(client, headers, command, params))
    url = f"{PLANS}/{planned['id']}"
    assert data(client.get(url, **headers))["status"] == "PENDING"
    assert data(post(roster.client, url + "/confirmation", {}))["status"] == "CONFIRMED"

    edit.is_active = False
    edit.save(update_fields=["is_active"])
    assert client.get(url, **headers).status_code == 403
    assert execute(client, headers, url, "enable-site").status_code == 403
    assert not CommandExecution.objects.exists()
    location.refresh_from_db()
    assert location.version == params["expected_version"]

    edit.is_active = True
    edit.save(update_fields=["is_active"])
    result = data(execute(client, headers, url, "enable-site"))
    assert result["selectable"] is True
    assert data(execute(client, headers, url, "enable-site")) == result
    location.refresh_from_db()
    assert location.status == "IN_USE" and location.validity_mode == "ALWAYS_ENABLED"
    assert location.address == params["address"]
    assert location.version == params["expected_version"] + 1
    assert plan(client, headers, command, params).status_code == 409
    updates = BusinessOperation.objects.filter(
        command_id=command, object_id=location.pk, action="work_location.updated"
    )
    assert updates.count() == 1

    view.is_active = False
    view.save(update_fields=["is_active"])
    assert client.get(url, **headers).status_code == 403
    assert receipt(client, headers, command, "enable-site").status_code == 403


@pytest.mark.parametrize("command", [UPDATE, PROFILE, DELETE])
def test_department_actor_can_read_confirm_execute_and_replay_then_loses_access(
    client, settings, roster, command
):
    r = roster
    department = Organization.objects.create(
        organization_code="fixture-leaf",
        organization_name="测试部门",
        parent=r.company,
        company=r.company,
    )
    read = grant_operation(r.person, "organization.view_departments")
    action = "delete_department" if command == DELETE else "edit_department"
    write = grant_operation(r.person, f"organization.{action}")
    headers = headers_for(
        client,
        r.client,
        settings,
        "organization:delete" if command == DELETE else "organization:write",
    )
    params = {"expected_version": department.version}
    if command == DELETE:
        params.update(object_id=department.pk)
    elif command == UPDATE:
        params.update(organization_id=department.pk, company_id=r.company.pk, name="新名称")
    else:
        params.update(
            object_id=department.pk,
            company_id=r.company.pk,
            name=department.organization_name,
            parent_id=r.company.pk,
            remarks="新备注",
        )
    p = data(plan(client, headers, command, params))
    url = f"{PLANS}/{p['id']}"
    assert data(client.get(url, **headers))["status"] == "CONFIRMED"
    assert data(r.client.get(url + "/confirmation"))["status"] == "CONFIRMED"
    data(post(r.client, url + "/confirmation", {}))
    write.is_active = False
    write.save(update_fields=["is_active"])
    assert client.get(url, **headers).status_code == 403
    assert execute(client, headers, url, "department").status_code == 403
    assert not CommandExecution.objects.exists()
    write.is_active = True
    write.save(update_fields=["is_active"])
    result = data(execute(client, headers, url, "department"))
    department.refresh_from_db()
    if command == DELETE:
        assert department.deleted_at is not None and result == {"deleted": True}
    elif command == PROFILE:
        assert department.remarks == result["remarks"] == "新备注"
    else:
        assert department.organization_name == result["organization_name"] == "新名称"
    assert data(execute(client, headers, url, "department")) == result
    assert data(receipt(client, headers, command, "department"))["result"] == result
    assert data(client.get(url, **headers))["status"] == "CONSUMED"
    read.is_active = False
    read.save(update_fields=["is_active"])
    assert receipt(client, headers, command, "department").status_code == 403


def test_department_plan_uses_actual_fields_full_subtree_destination_and_person_protection(
    client, settings, roster
):
    r = roster
    grant_operation(r.person, "organization.view_departments")
    headers = headers_for(client, r.client, settings, "organization:write")
    params = {
        "organization_id": r.child.pk,
        "company_id": r.company.pk,
        "expected_version": r.child.version,
    }
    grant_operation(r.person, "organization.set_department_status", "department_tree")
    assert (
        plan(
            client, headers, UPDATE, {**params, "status": "INACTIVE", "name": "禁止混改"}
        ).status_code
        == 403
    )
    p = data(plan(client, headers, UPDATE, {**params, "status": "INACTIVE"}))
    url = f"{PLANS}/{p['id']}"
    data(post(r.client, url + "/confirmation", {}))
    assert data(execute(client, headers, url, "stop"))["status"] == "INACTIVE"
    move = grant_operation(r.person, "organization.reparent_department", "departments")
    move.departments.add(r.department, r.other)
    # 目标有效，但没有覆盖子树；补足后仍不能移动本人的任职部门。
    move_params = {**params, "organization_id": r.department.pk, "parent_id": r.other.pk}
    assert plan(client, headers, UPDATE, move_params).status_code == 403
    move.departments.add(r.child)
    assert plan(client, headers, UPDATE, move_params).status_code == 403
    # 源部门在范围内，但目标不在；预览和执行均不能把子树挂到范围外。
    move.departments.remove(r.other)
    assert (
        plan(
            client, headers, UPDATE, {**params, "expected_version": 1, "parent_id": r.other.pk}
        ).status_code
        == 404
    )
    r.department.refresh_from_db()
    assert r.department.parent_id == r.company.pk
