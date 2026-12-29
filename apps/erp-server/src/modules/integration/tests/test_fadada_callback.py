import json
from urllib.parse import urlencode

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
def fasc_headers(settings):
    settings.FADADA_APP_ID = "00000001"
    settings.FADADA_APP_SECRET = "fixture-only"
    # Fixed HMAC vectors generated independently with Node's crypto module.
    return {
        "X-FASC-App-Id": "00000001",
        "X-FASC-Sign-Type": "HMAC-SHA256",
        "X-FASC-Timestamp": "1798517660000",
        "X-FASC-Nonce": "abc123",
        "X-FASC-Event": "notifyUrlVerify",
        "X-FASC-Sign": "10a814f1c80e002e6c9c257f2d00ae6da07d30d2e806e82567696fe729a48618",
    }


def test_signed_url_verification_is_acknowledged_without_database_access(fasc_headers):
    body = urlencode({"bizContent": '{"code":"10000","msg":"回调地址测试"}'}).encode()
    request = callback(
        body, "application/x-www-form-urlencoded; charset=UTF-8", headers=fasc_headers
    )
    response = api.fadada_sign_task_event(request)
    assert response.status_code == 200
    assert json.loads(response.content)["msg"] == "success"


def test_signed_callback_rejects_tampering_or_missing_auth(fasc_headers):
    body = form(bizContent='{"code":"10000","msg":"回调地址测试"}')
    for headers in ({}, {"X-FASC-App-Id": "other"}, {"X-FASC-Sign": "invalid"}):
        request = callback(body, headers=(fasc_headers | headers) if headers else {})
        assert api.fadada_sign_task_event(request).status_code == 401
    changed = callback(form(bizContent='{"signTaskId":"task-42"}'), headers=fasc_headers)
    assert api.fadada_sign_task_event(changed).status_code == 401


def test_verification_and_signing_payloads_are_not_interchangeable(fasc_headers):
    fasc_headers["X-FASC-Sign"] = "e8b84defe018168c61d44564ef2196ff5616e3a63eb0931ac697759345474bb5"
    request = callback(
        form(bizContent='{"signTaskId":"task-42","code":"10000"}'), headers=fasc_headers
    )
    assert api.fadada_sign_task_event(request).status_code == 400
    fasc_headers["X-FASC-Event"] = "sign-task-finished"
    fasc_headers["X-FASC-Sign"] = "348939b561b9b0cefedbe88b482b31faa8598cbf98375a475a17c9d087e5cbf3"
    request = callback(
        form(bizContent='{"code":"10000","msg":"回调地址测试"}'), headers=fasc_headers
    )
    assert api.fadada_sign_task_event(request).status_code == 400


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
def test_signed_event_uses_only_authenticated_fields(contract, fasc_headers, monkeypatch):
    queued = []
    monkeypatch.setattr(
        "modules.hr.services.request_direct_onboarding_contract",
        lambda onboarding_id, **kwargs: queued.append((onboarding_id, kwargs)),
    )
    fasc_headers["X-FASC-Event"] = "sign-task-finished"
    fasc_headers["X-FASC-Sign"] = "edd5e5514ee1f0b030a4328dfcc36669107ddb0244c13084ddd5bfbf65c77f41"
    body = form(event="ignored", bizContent='{"signTaskId":"task-42"}')
    result = receive_callback(body, "application/x-www-form-urlencoded", fasc_headers)
    assert result.event == "sign-task-finished"
    assert queued == [(contract.details["onboarding_id"], {"followup_only": True})]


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
