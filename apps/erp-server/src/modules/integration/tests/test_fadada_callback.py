import json

import pytest
from django.test import RequestFactory

from modules.hr.models import EmploymentContract, PendingOnboarding, Person
from modules.integration import api
from modules.integration.use_cases.fadada_callback import (
    CallbackEvent,
    CallbackRejected,
    receive_callback,
)

URL = "/api/v1/integrations/fadada/sign-task-events"


def form(**values) -> bytes:
    return "&".join(f"{key}={value}" for key, value in values.items()).encode()


def callback(body: bytes, content_type="application/x-www-form-urlencoded", **headers):
    return RequestFactory().post(URL, data=body, content_type=content_type, **headers)


@pytest.fixture
def contract():
    person = Person.objects.create(
        name="Synthetic signer", employment_status=Person.EmploymentStatus.PENDING_ONBOARDING
    )
    onboarding = PendingOnboarding.objects.create(person=person)
    return EmploymentContract.objects.create(
        details={
            "source": "fadada_direct",
            "onboarding_id": onboarding.pk,
            "person_id": person.pk,
            "task_id": "task-42",
            "state": "launched",
        }
    )


@pytest.mark.django_db
def test_form_callback_queues_one_followup(contract, monkeypatch):
    queued = []
    monkeypatch.setattr(
        "modules.hr.services.request_direct_onboarding_contract",
        lambda onboarding_id, **kwargs: queued.append((onboarding_id, kwargs)),
    )
    event = receive_callback(
        form(
            event="sign-task-finished",
            bizContent=json.dumps({"signTaskId": "task-42", "signTaskStatus": "task_finished"}),
        ),
        "application/x-www-form-urlencoded",
        {},
    )
    assert event.queued is True
    assert event.task_id == "task-42"
    assert event.onboarding_id == contract.details["onboarding_id"]
    assert queued == [(contract.details["onboarding_id"], {"followup_only": True})]


@pytest.mark.django_db
@pytest.mark.parametrize("event", ["sign-task-abolishing", "sign-task-revoked"])
def test_legacy_abolishing_retry_callback_follows_original_task(contract, monkeypatch, event):
    contract.details.update(
        state="retry_ready",
        task_id="",
        terminal_retry={"task_id": "task-42", "provider_status": "abolishing"},
    )
    contract.save(update_fields=["details"])
    queued = []
    monkeypatch.setattr(
        "modules.hr.services.request_direct_onboarding_contract",
        lambda onboarding_id, **kwargs: queued.append((onboarding_id, kwargs)),
    )
    result = receive_callback(form(event=event, signTaskId="task-42"), "", {})
    assert result.queued
    assert queued == [(contract.details["onboarding_id"], {"followup_only": True})]
    contract.refresh_from_db()
    assert contract.details["state"] == "retry_ready"


@pytest.mark.django_db
def test_json_callback_queues_followup(contract, monkeypatch):
    queued = []
    monkeypatch.setattr(
        "modules.hr.services.request_direct_onboarding_contract",
        lambda onboarding_id, **kwargs: queued.append(onboarding_id),
    )
    event = receive_callback(
        json.dumps({"event": "sign-task-signed", "bizContent": {"signTaskId": "task-42"}}).encode(),
        "application/json",
        {},
    )
    assert event.queued is True
    assert queued == [contract.details["onboarding_id"]]


@pytest.mark.django_db
def test_unknown_task_is_acknowledged_without_queueing(monkeypatch):
    queued = []
    monkeypatch.setattr(
        "modules.hr.services.request_direct_onboarding_contract",
        lambda onboarding_id, **kwargs: queued.append(onboarding_id),
    )
    event = receive_callback(form(bizContent=json.dumps({"signTaskId": "task-404"})), "", {})
    assert event.queued is False
    assert event.ignored == "unknown_task"
    assert queued == []


@pytest.mark.django_db
def test_payload_without_task_is_rejected():
    with pytest.raises(CallbackRejected) as error:
        receive_callback(form(event="sign-task-signed"), "", {})
    assert error.value.status == 400
    assert error.value.code == "callback_without_task"


@pytest.mark.django_db
def test_oversized_payload_is_rejected():
    with pytest.raises(CallbackRejected) as error:
        receive_callback(b"x" * (262145), "", {})
    assert error.value.status == 413


@pytest.mark.django_db
def test_configured_token_must_match(settings, contract):
    settings.FADADA_CALLBACK_TOKEN = "shared-secret"
    body = form(bizContent=json.dumps({"signTaskId": "task-42"}))

    with pytest.raises(CallbackRejected) as error:
        receive_callback(body, "", {})
    assert error.value.status == 401

    event = receive_callback(body, "", {"X-FADADA-Callback-Token": "shared-secret"})
    assert event.task_id == "task-42"


def test_api_acknowledges_with_vendor_success_code(monkeypatch):
    monkeypatch.setattr(
        api.services,
        "receive_fadada_callback",
        lambda body, content_type, headers: CallbackEvent(
            event="sign-task-signed", task_id="t-1", onboarding_id=1, queued=True
        ),
    )
    response = api.fadada_sign_task_event(callback(form(bizContent='{"signTaskId":"t-1"}')))
    assert response.status_code == 200
    assert json.loads(response.content) == {"code": "100000", "msg": "success"}


def test_api_maps_rejection_to_status(monkeypatch):
    def reject(body, content_type, headers):
        raise CallbackRejected("invalid_callback_token", 401)

    monkeypatch.setattr(api.services, "receive_fadada_callback", reject)
    response = api.fadada_sign_task_event(callback(b""))
    assert response.status_code == 401
    assert json.loads(response.content)["code"] == "invalid_callback_token"
