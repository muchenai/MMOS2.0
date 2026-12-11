"""普通员工和确认人的续签计划、回执及审批字段边界。"""

import json

import pytest
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.test import Client
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)
from tests.test_cli_auth import pair, post

from modules.approval import services as approval
from modules.approval.models import ApprovalTask
from modules.assistant.models import CommandExecution, CommandPlan
from modules.hr import services as hr
from modules.hr.models import Person, RenewalSigningAttempt
from modules.hr.tests.test_contract_renewals import _renewal
from modules.hr.use_cases import renewal_signing_basis
from modules.iam.models import FeishuIdentity

pytestmark = pytest.mark.django_db
PLANS = "/api/v1/assistant/plans"
COMMANDS = "/api/v1/assistant/commands"
LOOKUP = "/api/v1/assistant/executions/lookup"
EMPLOYEE = "hr.renewal.employee-decision"
PM = "hr.renewal.pm-decision"


@pytest.fixture
def participants(settings):
    activate_granular_permissions()
    settings.MMOS_CLI_INSTANCE_ID = "test-renewal"
    settings.FEISHU_RENEWAL_NOTIFICATIONS_ENABLED = False
    cache.clear()
    employee, manager, other = [
        create_ready_actor(settings, suffix=f"renew-{name}")
        for name in ("employee", "manager", "other")
    ]
    Person.objects.filter(pk=employee[1].pk).update(manager=manager[1])
    return employee, manager, other


def _cli_session(client, actor):
    browser = Client()
    browser.force_login(actor)
    session = browser.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    _, tokens = pair(client, browser, ["hr:renewal:manage", "hr:renewal:read", "approval:read"])
    return browser, {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}


def _plan(client, headers, command, params):
    return post(
        client,
        PLANS,
        {"command_id": command, "operation_revision": "1", "params": params},
        **headers,
    )


def _data(response):
    assert response.status_code == 200, response.content
    return response.json()["data"]


def _confirm_and_execute(client, browser, headers, command, params, key):
    plan = _data(_plan(client, headers, command, params))
    url = f"{PLANS}/{plan['id']}"
    assert _data(client.get(url, **headers))["bindings"]["version"] == params["expected_version"]
    assert _data(post(browser, url + "/confirmation", {}))["status"] == "CONFIRMED"
    result = _data(post(client, url + "/execute", {"idempotency_key": key}, **headers))
    assert _data(post(client, url + "/execute", {"idempotency_key": key}, **headers)) == result
    receipt = _data(
        post(client, LOOKUP, {"command_id": command, "idempotency_key": key}, **headers)
    )
    assert receipt["result"] == result
    assert _data(client.get(url, **headers))["status"] == "CONSUMED"
    assert _plan(client, headers, command, params).status_code == 409
    return result


def test_employee_pm_confirm_execute_and_replay_without_hr_ledger(
    client, participants, monkeypatch
):
    (employee, person), (manager, _), (other, another) = participants
    record = _renewal(person)
    employee_browser, employee_headers = _cli_session(client, employee)
    manager_browser, manager_headers = _cli_session(client, manager)
    _, other_headers = _cli_session(client, other)
    salary = {
        "amount": "247.53",
        "unit": "元/天",
        "mapping_digest": "fixture-map",
        "source_record_id": "fixture-pay",
    }
    monkeypatch.setattr(renewal_signing_basis, "current_salary", lambda person: dict(salary))
    basis = renewal_signing_basis.salary_basis_digest(salary)
    employee_input = {
        "renewal_id": record.pk,
        "expected_round": 1,
        "expected_version": 1,
        "expected_salary_basis": basis,
        "decision": "renew",
    }
    for actor in (employee, manager):
        with pytest.raises(PermissionDenied):
            hr.contract_renewal_detail(actor, record.pk)
    for headers in (manager_headers, other_headers):
        assert _plan(client, headers, EMPLOYEE, employee_input).status_code == 404
    employee_result = _confirm_and_execute(
        client, employee_browser, employee_headers, EMPLOYEE, employee_input, "employee-ok"
    )
    assert employee_result["stage"] == "待PM确认" and employee_result["salary_amount"] is None
    task = ApprovalTask.objects.get(
        instance__approval_type="HR_CONTRACT_RENEWAL", instance__object_id=record.pk
    )
    web = employee_browser.get(f"/api/v1/approvals/todos/{task.pk}")
    assert web.status_code == 200 and web.json()["renewal"]["salary_amount"] == salary["amount"]
    cli = _data(
        post(
            client,
            f"{COMMANDS}/approval.get/invoke",
            {"params": {"id": task.pk}},
            **employee_headers,
        )
    )
    assert cli["renewal"] == employee_result
    approval_command = "approval.contract-renewal.approve"
    with pytest.raises(HttpError) as stale:
        approval.cli_sensitive_preview(
            manager, approval_command, {"task_id": task.pk, "version": 1}
        )
    assert stale.value.status_code == 409
    assert (
        post(
            client, f"{COMMANDS}/approval.get/invoke", {"params": {"id": task.pk}}, **other_headers
        ).status_code
        == 403
    )
    pm_input = {
        "renewal_id": record.pk,
        "expected_round": 1,
        "expected_version": 2,
        "decision": "not_renewed",
    }
    assert _plan(client, employee_headers, PM, pm_input).status_code == 404
    pm_result = _confirm_and_execute(
        client, manager_browser, manager_headers, PM, pm_input, "pm-ok"
    )
    assert pm_result["stage"] == "不续签" and pm_result["version"] == 3
    lookup = {"command_id": EMPLOYEE, "idempotency_key": "employee-ok"}
    assert _data(post(client, LOOKUP, lookup, **employee_headers))["result"]["version"] == 3
    assert not any(
        salary["amount"] in json.dumps(value, default=str)
        for value in (
            cli,
            employee_result,
            pm_result,
            task.details,
            list(CommandExecution.objects.values_list("result_reference", flat=True)),
            list(CommandPlan.objects.values("canonical_params", "bindings", "impact")),
        )
    )
    Person.objects.filter(pk=person.pk).update(manager=another)
    lookup = {"command_id": PM, "idempotency_key": "pm-ok"}
    assert post(client, LOOKUP, lookup, **manager_headers).status_code == 404
    assert _data(post(client, LOOKUP, lookup, **other_headers))["status"] == "NOT_OBSERVED"
    with pytest.raises(HttpError):
        hr.cli_sensitive_result(other, PM, {"renewal_id": record.pk, "round_no": 1})


def test_decision_plans_recheck_role_round_version_and_source(client, participants):
    (_, person), (manager, _), (_, another) = participants
    record = _renewal(
        person,
        stage="待PM确认",
        employee_decision="同意续签",
        employee_decision_round=2,
        round_no=2,
        record_version=7,
    )
    browser, headers = _cli_session(client, manager)
    params = {
        "renewal_id": record.pk,
        "decision": "not_renewed",
        "expected_round": 2,
        "expected_version": 7,
    }
    for stale in ({"expected_version": 6}, {"expected_round": 1}):
        assert _plan(client, headers, PM, params | stale).status_code == 409
    url = f"{PLANS}/{_data(_plan(client, headers, PM, params))['id']}"
    record.details["employee_decision_round"] = 1
    record.save(update_fields=["details"])
    assert post(browser, url + "/confirmation", {}).status_code == 409
    record.details["employee_decision_round"] = 2
    record.save(update_fields=["details"])
    assert _data(post(browser, url + "/confirmation", {}))["status"] == "CONFIRMED"
    record.details["discovery"] = {"state": "review", "issues": ["contract_source_changed"]}
    record.save(update_fields=["details"])
    key = {"idempotency_key": "stale-pm"}
    assert post(client, url + "/execute", key, **headers).status_code == 409
    Person.objects.filter(pk=person.pk).update(manager=another)
    assert client.get(url, **headers).status_code == 404
    assert post(client, url + "/execute", key, **headers).status_code == 404
    assert not CommandExecution.objects.filter(command_id=PM).exists()
    record.refresh_from_db()
    assert record.details["stage"] == "待PM确认"


def test_assignment_replaces_manager_only_in_its_round(participants):
    (_, person), (manager, manager_person), (assigned, assignee) = participants
    record = _renewal(
        person,
        stage="待PM确认",
        employee_decision="同意续签",
        assigned_confirmer={
            "person_id": assignee.pk,
            "manager_id_at_assignment": manager_person.pk,
            "round_no": 1,
        },
    )
    params = {
        "renewal_id": record.pk,
        "decision": "approve",
        "expected_version": 1,
        "expected_round": 1,
    }
    assert hr.cli_sensitive_preview(assigned, PM, params).bindings["round_no"] == 1
    with pytest.raises(HttpError) as denied:
        hr.cli_sensitive_preview(manager, PM, params)
    assert denied.value.status_code == 404
    record.details["round_no"] = 2
    record.save(update_fields=["details"])
    with pytest.raises(HttpError) as denied:
        hr.cli_sensitive_preview(assigned, PM, params | {"expected_round": 2})
    assert denied.value.status_code == 404


def test_salary_basis_changed_between_confirmation_and_execution(client, participants, monkeypatch):
    (actor, person), _, _ = participants
    record = _renewal(person)
    salary = {"amount": "123.45", "unit": "元/天"}
    monkeypatch.setattr(renewal_signing_basis, "current_salary", lambda person: dict(salary))
    browser, headers = _cli_session(client, actor)
    params = {
        "renewal_id": record.pk,
        "expected_round": 1,
        "expected_version": 1,
        "decision": "renew",
        "expected_salary_basis": renewal_signing_basis.salary_basis_digest(salary),
    }
    plan = _data(_plan(client, headers, EMPLOYEE, params))
    url = f"{PLANS}/{plan['id']}"
    assert _data(post(browser, url + "/confirmation", {}))["status"] == "CONFIRMED"
    salary["amount"] = "235.46"
    response = post(client, url + "/execute", {"idempotency_key": "changed-pay"}, **headers)
    assert response.status_code == 409 and response.json()["error"]["code"] == "PLAN_STALE"
    record.refresh_from_db()
    assert record.details["stage"] == "待员工确认" and "salary_snapshot" not in record.details


def test_cli_fields_match_across_ledger_task_and_processing_without_changing_web(participants):
    (actor, person), _, _ = participants
    for code in (
        "hr.view_people",
        "hr.view_employmentcontract",
        "hr.view_person_sensitive_profile",
        "hr.view_person_bank_details",
        "hr.change_employmentcontract",
    ):
        grant_operation(person, code)
    record = _renewal(person, salary_snapshot={"amount": "187.49", "unit": "元/天"})
    materials = {
        "school": "测试学校",
        "identity_number": "证件测试值",
        "bank_branch": "开户行测试值",
        "phone": "电话测试值",
        "address": "地址测试值",
    }
    RenewalSigningAttempt.objects.create(
        renewal=record,
        round_no=1,
        person=person,
        reference="projection-only",
        snapshot={"context": {"materials": materials}},
    )
    web = hr.contract_renewal_detail(actor, record.pk)
    assert web["salary_amount"] == "187.49"
    web_fields = {f["key"]: f["value"] for f in web["signing_fields"]}
    assert {key: web_fields[key] for key in materials} == materials
    cli = hr.cli_read(actor, "hr.renewal.get", {"renewal_id": record.pk})
    fields = {f["key"]: f for f in cli["signing_fields"]}
    assert fields["school"]["value"] == "测试学校"
    for key in materials.keys() - {"school"}:
        assert fields[key]["value"] is None and fields[key]["redacted"]
    assert cli["salary_amount"] is None
    command = "hr.renewal.employee-decision"
    reference, response = hr.cli_sensitive_execute(
        actor,
        command,
        {
            "renewal_id": record.pk,
            "decision": "not_renewed",
            "expected_round": 1,
            "expected_version": 1,
        },
        key="projection",
    )
    receipt = hr.cli_sensitive_result(actor, command, reference)
    for result in (response, receipt):
        assert result["signing_fields"] == cli["signing_fields"]
        assert result["salary_amount"] is None
    assert reference == {"renewal_id": record.pk, "round_no": 1, "version": 2}
    legacy_reference = {"renewal_id": record.pk}
    assert hr.cli_sensitive_result(actor, command, legacy_reference) == receipt
    with pytest.raises(HttpError) as stale:
        hr.cli_sensitive_result(actor, command, reference | {"version": 3})
    assert stale.value.status_code == 409
    record.refresh_from_db()
    record.details.update(round_no=2, employee_decision_round=2, record_version=3)
    record.save(update_fields=["details"])
    for previous in (reference, legacy_reference):
        with pytest.raises(HttpError) as stale:
            hr.cli_sensitive_result(actor, command, previous)
        assert stale.value.status_code == 409
