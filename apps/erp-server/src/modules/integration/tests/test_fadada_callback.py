import hmac
import json
from hashlib import sha256
from urllib.parse import urlencode

import pytest
from django.test import Client, RequestFactory

from modules.hr.models import EmploymentContract, PendingOnboarding, Person
from modules.integration import api
from modules.integration.adapters.fadada import compute_fasc_v51_signature
from modules.integration.use_cases.fadada_callback import (
    TASK_EVENTS,
    CallbackEvent,
    CallbackRejected,
    receive_callback,
)

URL = "/api/v1/integrations/fadada/sign-task-events"
VERIFY_BIZ_CONTENT = '{"code":"10000","msg":"回调地址测试"}'
FORM_UTF8_CONTENT_TYPE = "application/x-www-form-urlencoded; charset=UTF-8"


def form(**values) -> bytes:
    return "&".join(f"{key}={value}" for key, value in values.items()).encode()


def callback(body: bytes, content_type="application/x-www-form-urlencoded", **headers):
    return RequestFactory().post(URL, data=body, content_type=content_type, **headers)


def fasc_signed_headers(
    *,
    event: str,
    biz_content: str,
    app_id: str = "fadada-app-1",
    app_secret: str = "fadada-secret-1",
    nonce: str = "nonce-123456",
    timestamp: str = "1735445660000",
    sign_type: str = "HMAC-SHA256",
) -> dict[str, str]:
    params = {
        "X-FASC-App-Id": app_id,
        "X-FASC-Event": event,
        "X-FASC-Nonce": nonce,
        "X-FASC-Sign-Type": sign_type,
        "X-FASC-Timestamp": timestamp,
    }
    if biz_content:
        params["bizContent"] = biz_content
    sorted_params = "&".join(f"{key}={value}" for key, value in sorted(params.items()))
    key = hmac.digest(app_secret.encode("utf-8"), timestamp.encode("utf-8"), "sha256")
    sign = hmac.digest(
        key, sha256(sorted_params.encode("utf-8")).hexdigest().encode("utf-8"), "sha256"
    ).hex()
    return {
        "X-FASC-App-Id": app_id,
        "X-FASC-Event": event,
        "X-FASC-Nonce": nonce,
        "X-FASC-Sign-Type": sign_type,
        "X-FASC-Timestamp": timestamp,
        "X-FASC-Sign": sign,
    }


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


@pytest.mark.django_db
def test_notify_url_verify_returns_200_success_without_side_effects(
    settings, contract, monkeypatch, django_assert_num_queries
):
    settings.FADADA_APP_ID = "fadada-app-1"
    settings.FADADA_APP_SECRET = "fadada-secret-1"
    settings.FADADA_CALLBACK_TOKEN = ""

    queued = []
    monkeypatch.setattr(
        "modules.hr.services.request_direct_onboarding_contract",
        lambda *args, **kwargs: queued.append(("direct", args, kwargs)),
    )
    monkeypatch.setattr(
        "modules.hr.services.request_renewal_contract_followup",
        lambda *args, **kwargs: queued.append(("renewal", args, kwargs)),
    )
    monkeypatch.setattr(
        "modules.hr.services.request_word_pdf_contract_followup",
        lambda *args, **kwargs: queued.append(("word_pdf", args, kwargs)),
    )

    contracts_before = EmploymentContract.objects.count()
    onboardings_before = PendingOnboarding.objects.count()
    persons_before = Person.objects.count()
    details_before = dict(contract.details)

    headers = fasc_signed_headers(
        event="notifyUrlVerify",
        biz_content=VERIFY_BIZ_CONTENT,
    )
    payload = urlencode({"bizContent": VERIFY_BIZ_CONTENT}).encode("utf-8")

    client = Client(enforce_csrf_checks=True)
    with django_assert_num_queries(0):
        response = client.post(
            URL,
            data=payload,
            content_type=FORM_UTF8_CONTENT_TYPE,
            headers=headers,
        )

    assert response.status_code == 200
    assert json.loads(response.content) == {"code": "100000", "msg": "success"}
    assert "success" in response.content.decode("utf-8")
    assert queued == []
    assert EmploymentContract.objects.count() == contracts_before
    assert PendingOnboarding.objects.count() == onboardings_before
    assert Person.objects.count() == persons_before
    contract.refresh_from_db()
    assert contract.details == details_before


def test_notify_url_verify_accepts_raw_form_body_and_rejects_sign_task_id(settings, monkeypatch):
    settings.FADADA_APP_ID = "fadada-app-1"
    settings.FADADA_APP_SECRET = "fadada-secret-1"
    settings.FADADA_CALLBACK_TOKEN = ""

    queued = []
    monkeypatch.setattr(
        "modules.hr.services.request_direct_onboarding_contract",
        lambda *args, **kwargs: queued.append(args),
    )

    headers = fasc_signed_headers(
        event="notifyUrlVerify",
        biz_content=VERIFY_BIZ_CONTENT,
    )
    event = receive_callback(
        f"bizContent={VERIFY_BIZ_CONTENT}".encode(),
        FORM_UTF8_CONTENT_TYPE,
        headers,
    )
    assert event == CallbackEvent(
        event="notifyUrlVerify",
        task_id="",
        onboarding_id=None,
        queued=False,
        ignored="notify_url_verify",
    )

    biz_with_task = json.dumps({"signTaskId": "task-42", "code": "10000"})
    headers_with_task = fasc_signed_headers(
        event="notifyUrlVerify",
        biz_content=biz_with_task,
    )
    with pytest.raises(CallbackRejected) as error:
        receive_callback(
            urlencode({"bizContent": biz_with_task}).encode("utf-8"),
            FORM_UTF8_CONTENT_TYPE,
            headers_with_task,
        )
    assert error.value.status == 400
    assert error.value.code == "invalid_url_verification"
    assert queued == []


@pytest.mark.parametrize(
    "missing_header",
    [
        "X-FASC-App-Id",
        "X-FASC-Nonce",
        "X-FASC-Sign-Type",
        "X-FASC-Timestamp",
        "X-FASC-Sign",
    ],
)
def test_notify_url_verify_rejects_missing_auth_header(settings, missing_header):
    settings.FADADA_APP_ID = "fadada-app-1"
    settings.FADADA_APP_SECRET = "fadada-secret-1"
    settings.FADADA_CALLBACK_TOKEN = ""

    headers = fasc_signed_headers(
        event="notifyUrlVerify",
        biz_content=VERIFY_BIZ_CONTENT,
    )
    headers.pop(missing_header)
    payload = urlencode({"bizContent": VERIFY_BIZ_CONTENT}).encode("utf-8")

    response = Client().post(
        URL,
        data=payload,
        content_type=FORM_UTF8_CONTENT_TYPE,
        headers=headers,
    )
    assert response.status_code == 401
    body = json.loads(response.content)
    assert body["code"] == "missing_callback_signature_headers"
    assert "success" not in response.content.decode("utf-8")


def test_notify_url_verify_rejects_invalid_signature_tampering_and_unconfigured_secret(settings):
    settings.FADADA_APP_ID = "fadada-app-1"
    settings.FADADA_APP_SECRET = "fadada-secret-1"
    settings.FADADA_CALLBACK_TOKEN = ""

    payload = urlencode({"bizContent": VERIFY_BIZ_CONTENT}).encode("utf-8")
    client = Client()

    # 1. Invalid signature digest
    bad_sign_headers = fasc_signed_headers(
        event="notifyUrlVerify",
        biz_content=VERIFY_BIZ_CONTENT,
        app_secret="wrong-secret",
    )
    resp = client.post(
        URL, data=payload, content_type=FORM_UTF8_CONTENT_TYPE, headers=bad_sign_headers
    )
    assert resp.status_code == 401
    assert json.loads(resp.content)["code"] == "invalid_callback_signature"
    assert "success" not in resp.content.decode("utf-8")

    # 2. Tampered bizContent after signing
    valid_headers = fasc_signed_headers(
        event="notifyUrlVerify",
        biz_content=VERIFY_BIZ_CONTENT,
    )
    tampered_payload = urlencode({"bizContent": '{"code":"10000","msg":"tampered"}'}).encode(
        "utf-8"
    )
    resp = client.post(
        URL, data=tampered_payload, content_type=FORM_UTF8_CONTENT_TYPE, headers=valid_headers
    )
    assert resp.status_code == 401
    assert json.loads(resp.content)["code"] == "invalid_callback_signature"

    # 3. Wrong X-FASC-App-Id even with valid secret
    wrong_app_headers = fasc_signed_headers(
        event="notifyUrlVerify",
        biz_content=VERIFY_BIZ_CONTENT,
        app_id="other-app",
    )
    resp = client.post(
        URL, data=payload, content_type=FORM_UTF8_CONTENT_TYPE, headers=wrong_app_headers
    )
    assert resp.status_code == 401
    assert json.loads(resp.content)["code"] == "invalid_callback_app_id"

    # 4. Unsupported X-FASC-Sign-Type
    bad_type_headers = fasc_signed_headers(
        event="notifyUrlVerify",
        biz_content=VERIFY_BIZ_CONTENT,
        sign_type="SHA256",
    )
    resp = client.post(
        URL, data=payload, content_type=FORM_UTF8_CONTENT_TYPE, headers=bad_type_headers
    )
    assert resp.status_code == 401
    assert json.loads(resp.content)["code"] == "invalid_callback_signature"

    # 5. Body-only notifyUrlVerify without X-FASC-* headers
    body_only = urlencode({"event": "notifyUrlVerify", "bizContent": VERIFY_BIZ_CONTENT}).encode(
        "utf-8"
    )
    resp = client.post(URL, data=body_only, content_type=FORM_UTF8_CONTENT_TYPE)
    assert resp.status_code == 401
    assert "success" not in resp.content.decode("utf-8")

    # 6. Configured callback token is still enforced alongside FASC signature
    settings.FADADA_CALLBACK_TOKEN = "shared-secret"
    resp = client.post(
        URL, data=payload, content_type=FORM_UTF8_CONTENT_TYPE, headers=valid_headers
    )
    assert resp.status_code == 401
    assert json.loads(resp.content)["code"] == "invalid_callback_token"
    resp = client.post(
        URL,
        data=payload,
        content_type=FORM_UTF8_CONTENT_TYPE,
        headers={**valid_headers, "X-FADADA-Callback-Token": "shared-secret"},
    )
    assert resp.status_code == 200
    assert json.loads(resp.content) == {"code": "100000", "msg": "success"}

    # 7. Unconfigured app secret fails closed for notifyUrlVerify
    settings.FADADA_CALLBACK_TOKEN = ""
    settings.FADADA_APP_SECRET = ""
    resp = client.post(
        URL, data=payload, content_type=FORM_UTF8_CONTENT_TYPE, headers=valid_headers
    )
    assert resp.status_code == 401
    assert json.loads(resp.content)["code"] == "callback_signature_not_configured"


@pytest.mark.django_db
@pytest.mark.parametrize("event_name", sorted(TASK_EVENTS))
def test_signed_fasc_task_events_still_queue_followup(settings, contract, monkeypatch, event_name):
    settings.FADADA_APP_ID = "fadada-app-1"
    settings.FADADA_APP_SECRET = "fadada-secret-1"
    settings.FADADA_CALLBACK_TOKEN = ""

    queued = []
    monkeypatch.setattr(
        "modules.hr.services.request_direct_onboarding_contract",
        lambda onboarding_id, **kwargs: queued.append((onboarding_id, kwargs)),
    )

    biz_content = json.dumps({"signTaskId": "task-42", "event": event_name})
    headers = fasc_signed_headers(event=event_name, biz_content=biz_content)
    payload = urlencode({"bizContent": biz_content}).encode("utf-8")

    response = Client().post(
        URL,
        data=payload,
        content_type=FORM_UTF8_CONTENT_TYPE,
        headers=headers,
    )
    assert response.status_code == 200
    assert json.loads(response.content) == {"code": "100000", "msg": "success"}
    assert queued == [(contract.details["onboarding_id"], {"followup_only": True})]


@pytest.mark.django_db
def test_signed_business_event_without_task_id_still_returns_400(settings, contract, monkeypatch):
    settings.FADADA_APP_ID = "fadada-app-1"
    settings.FADADA_APP_SECRET = "fadada-secret-1"
    settings.FADADA_CALLBACK_TOKEN = ""

    queued = []
    monkeypatch.setattr(
        "modules.hr.services.request_direct_onboarding_contract",
        lambda onboarding_id, **kwargs: queued.append(onboarding_id),
    )

    biz_content = '{"code":"10000","msg":"no task id"}'
    headers = fasc_signed_headers(event="sign-task-signed", biz_content=biz_content)
    payload = urlencode({"bizContent": biz_content}).encode("utf-8")

    client = Client()
    response = client.post(URL, data=payload, content_type=FORM_UTF8_CONTENT_TYPE, headers=headers)
    assert response.status_code == 400
    assert json.loads(response.content)["code"] == "callback_without_task"
    assert queued == []

    # Unsigned extra form field cannot smuggle signTaskId past signed empty bizContent
    empty_biz = "{}"
    headers_empty = fasc_signed_headers(event="sign-task-finished", biz_content=empty_biz)
    smuggled_payload = urlencode({"bizContent": empty_biz, "signTaskId": "task-42"}).encode("utf-8")
    response = client.post(
        URL,
        data=smuggled_payload,
        content_type=FORM_UTF8_CONTENT_TYPE,
        headers=headers_empty,
    )
    assert response.status_code == 400
    assert json.loads(response.content)["code"] == "callback_without_task"
    assert queued == []

    # Unsigned business callback is rejected when FADADA_APP_SECRET is configured
    response = client.post(
        URL,
        data=urlencode({"bizContent": json.dumps({"signTaskId": "task-42"})}).encode("utf-8"),
        content_type=FORM_UTF8_CONTENT_TYPE,
    )
    assert response.status_code == 401
    assert queued == []


@pytest.mark.parametrize("content", ["[1]", '"value"', "42", "true", "null", "[]"])
def test_signed_event_rejects_non_object_content(settings, content):
    settings.FADADA_APP_ID = "fadada-app-1"
    settings.FADADA_APP_SECRET = "fixture-only"
    settings.FADADA_CALLBACK_TOKEN = ""
    headers = fasc_signed_headers(
        event="sign-task-finished", biz_content=content, app_secret=settings.FADADA_APP_SECRET
    )
    request = callback(urlencode({"bizContent": content}).encode(), headers=headers)
    response = api.fadada_sign_task_event(request)
    assert response.status_code == 400
    assert json.loads(response.content)["code"] == "invalid_callback"


def test_fasc_v51_callback_signature_matches_official_sdk_golden_vectors(settings):
    """Pin callback signature verification to independent official FASC v5.1 SDK golden vectors.

    All official Fadada FASC v5.1 SDKs (Python HashUtils.sign, Java FddCryptUtil.sign,
    Node @fddnpm/fasc-openapi-node-sdk utils.sign, Go signTool.GetSignByMap, PHP
    FddCryptUtil::signature) derive the temporary signing key with key=app_secret and
    msg=timestamp, then sign the lowercase SHA-256 hex digest of sorted parameters.
    """

    # 1. Cross-check shared signer against official Python SDK vectors in test_fadada_client.py
    assert (
        compute_fasc_v51_signature(
            {
                "X-FASC-App-Id": "test-app",
                "X-FASC-Api-SubVersion": "5.1",
                "X-FASC-Nonce": "00000000000000000000000000000001",
                "X-FASC-Sign-Type": "HMAC-SHA256",
                "X-FASC-Timestamp": "1700000000000",
                "X-FASC-Grant-Type": "client_credential",
            },
            timestamp="1700000000000",
            app_secret="test-secret",
        )
        == "3adce4466eb9088f89eb94fcfefa9351c443fc03c0c01166846f990e906b86e1"
    )
    assert (
        compute_fasc_v51_signature(
            {
                "X-FASC-App-Id": "test-app",
                "X-FASC-Api-SubVersion": "5.1",
                "X-FASC-Nonce": "00000000000000000000000000000001",
                "X-FASC-Sign-Type": "HMAC-SHA256",
                "X-FASC-Timestamp": "1700000000000",
                "X-FASC-AccessToken": "test-token",
                "bizContent": json.dumps({"signTaskId": "task-1", "accessToken": "subject-token"}),
            },
            timestamp="1700000000000",
            app_secret="test-secret",
        )
        == "5c88ae195f8d00c6dde9e49bb149b3a373e23aea68145e4daad641133b67ee0f"
    )

    # 2. Literal golden signature for notifyUrlVerify generated independently via official SDK
    golden_verify_sign = "26a72c5fe14ea3c7811273c86b382af7b92bd193278caebdddb5cf9f74cbf0c8"
    settings.FADADA_APP_ID = "fadada-app-1"
    settings.FADADA_APP_SECRET = "fadada-secret-1"
    settings.FADADA_CALLBACK_TOKEN = ""

    payload = urlencode({"bizContent": VERIFY_BIZ_CONTENT}).encode("utf-8")
    client = Client()
    golden_headers = {
        "X-FASC-App-Id": "fadada-app-1",
        "X-FASC-Event": "notifyUrlVerify",
        "X-FASC-Nonce": "nonce-123456",
        "X-FASC-Sign-Type": "HMAC-SHA256",
        "X-FASC-Timestamp": "1735445660000",
        "X-FASC-Sign": golden_verify_sign,
    }
    response = client.post(
        URL,
        data=payload,
        content_type=FORM_UTF8_CONTENT_TYPE,
        headers=golden_headers,
    )
    assert response.status_code == 200
    assert json.loads(response.content) == {"code": "100000", "msg": "success"}

    # 3. Swapping key/msg in step-1 HMAC (key=timestamp, msg=app_secret) must NOT verify
    canonical = (
        "X-FASC-App-Id=fadada-app-1"
        "&X-FASC-Event=notifyUrlVerify"
        "&X-FASC-Nonce=nonce-123456"
        "&X-FASC-Sign-Type=HMAC-SHA256"
        "&X-FASC-Timestamp=1735445660000"
        f"&bizContent={VERIFY_BIZ_CONTENT}"
    )
    inverted_key = hmac.digest(b"1735445660000", b"fadada-secret-1", "sha256")
    inverted_sign = hmac.digest(
        inverted_key,
        sha256(canonical.encode("utf-8")).hexdigest().encode("utf-8"),
        "sha256",
    ).hex()
    assert inverted_sign != golden_verify_sign
    bad_response = client.post(
        URL,
        data=payload,
        content_type=FORM_UTF8_CONTENT_TYPE,
        headers={**golden_headers, "X-FASC-Sign": inverted_sign},
    )
    assert bad_response.status_code == 401
    assert json.loads(bad_response.content)["code"] == "invalid_callback_signature"
