"""Current-round confirmation and historical pending-task regressions."""

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation

from modules.approval import services as approval
from modules.approval.models import ApprovalTask
from modules.hr import services
from modules.hr.models import Person
from modules.hr.tests.test_contract_renewals import _actor, _renewal
from modules.iam.models import FeishuIdentity

pytestmark = pytest.mark.django_db


def test_old_employee_request_cannot_decide_restarted_round(settings, client):
    actor, person = _actor(settings, suffix="renewal-stale-employee")
    grant_operation(person, "hr.change_employmentcontract")
    record = _renewal(person, employee_opinion="同意续签", manager_decision="同意")
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    path = f"/api/v1/hr/contract-renewals/{record.pk}/employee-decision"
    result = services.restart_contract_renewal(actor, record.pk, "调整续签条件")
    assert result["employee_decision"] is None
    assert result["pm_decision"] is None
    assert (
        client.post(path, {"decision": "renew"}, content_type="application/json").status_code == 422
    )
    old = {"decision": "renew", "expected_round": 1, "expected_version": 1}
    assert client.post(path, old, content_type="application/json").status_code == 409
    wrong_version = {**old, "expected_round": 2}
    assert client.post(path, wrong_version, content_type="application/json").status_code == 409
    response = client.post(
        path,
        {**wrong_version, "expected_version": result["version"]},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["round_no"] == 2


def test_employee_refusal_creates_no_pm_task_and_rejects_conflicting_retry(settings):
    actor, person = _actor(settings, suffix="renewal-refusal")
    _, manager = _actor(settings, suffix="renewal-refusal-manager")
    Person.objects.filter(pk=person.pk).update(manager=manager)
    record = _renewal(person)
    request = {"decision": "not_renewed", "expected_round": 1, "expected_version": 1}
    result = services.record_contract_renewal_employee_decision(actor, record.pk, **request)
    assert result["stage"] == "不续签"
    assert not ApprovalTask.objects.filter(instance__object_id=record.pk).exists()
    repeated = services.record_contract_renewal_employee_decision(actor, record.pk, **request)
    assert repeated["version"] == 2
    with pytest.raises(HttpError) as error:
        services.record_contract_renewal_employee_decision(
            actor, record.pk, **{**request, "decision": "renew"}
        )
    assert error.value.status_code == 409


@pytest.mark.parametrize(
    "employee_decision,decision_round", [(None, None), ("不续签", 1), ("同意续签", 2)]
)
def test_pm_requires_current_employee_agreement(settings, employee_decision, decision_round):
    _, employee = _actor(settings, suffix="renewal-consent-employee")
    actor, manager = _actor(settings, suffix="renewal-consent-manager")
    Person.objects.filter(pk=employee.pk).update(manager=manager)
    record = _renewal(
        employee,
        stage="待PM确认",
        employee_decision=employee_decision,
        employee_decision_round=decision_round,
    )
    assert not services.contract_renewal_detail(actor, record.pk)["can_record_pm_decision"]
    with pytest.raises(HttpError) as error:
        services.record_contract_renewal_pm_decision(
            actor, record.pk, decision="approve", expected_round=1, expected_version=1
        )
    assert error.value.status_code == 409
    record.refresh_from_db()
    assert record.details["stage"] == "待PM确认"


def test_old_pm_todo_cannot_act_on_new_confirmation_round(settings):
    actor, employee = _actor(settings, suffix="renewal-old-task-employee")
    manager_actor, manager = _actor(settings, suffix="renewal-old-task-manager")
    grant_operation(employee, "hr.change_employmentcontract")
    Person.objects.filter(pk=employee.pk).update(manager=manager)
    record = _renewal(employee)
    services.record_contract_renewal_employee_decision(
        actor, record.pk, decision="renew", expected_round=1, expected_version=1
    )
    old_task = ApprovalTask.objects.get(instance__object_id=record.pk)
    renewed = services.restart_contract_renewal(actor, record.pk, "重新确认")
    services.record_contract_renewal_employee_decision(
        actor,
        record.pk,
        decision="renew",
        expected_round=2,
        expected_version=renewed["version"],
    )
    with pytest.raises(PermissionDenied):
        approval.review_todo(
            manager_actor, old_task.pk, {"version": 2, "decision": "APPROVE", "reason": ""}
        )
    with pytest.raises(HttpError) as error:
        services.record_contract_renewal_pm_decision(
            manager_actor, record.pk, decision="approve", expected_round=1, expected_version=2
        )
    assert error.value.status_code == 409
    record.refresh_from_db()
    assert record.details["stage"] == "待PM确认"


def test_reconciliation_closes_legacy_pm_task_for_employee_refusal(settings):
    actor, employee = _actor(settings, suffix="renewal-legacy-task")
    record = _renewal(employee, stage="不续签", employee_decision="不续签")
    task = approval.open_business_task(
        approval_type="HR_CONTRACT_RENEWAL",
        object_type="contract_renewal",
        object_id=record.pk,
        initiator_id=actor.pk,
        round=1,
        snapshot={},
    )
    result = services.sync_contract_renewal_pm_tasks()
    assert result["cancelled"] == 1
    task.refresh_from_db()
    assert task.status == "CANCELLED"
    assert services.sync_contract_renewal_pm_tasks()["cancelled"] == 0
