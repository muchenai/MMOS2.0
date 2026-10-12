"""安全协议测试：官方解密向量、原始字节签名、v1 审批事件及零副作用解析。"""

import base64
import hashlib
import json

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from modules.integration.feishu.event_verifier import (
    VerificationError,
    decrypt_event,
    verify_approval_request,
)

NOW = 1791800000
KEY = "synthetic-event-key"
TOKEN = "synthetic-verification"
APP = "cli_synthetic"
TENANT = "synthetic-tenant"
CODE = "852C591F-D3AB-44A3-B5ED-411136B5E9C7"


def envelope():
    return dict(
        ts=str(NOW),
        uuid="event-1",
        token=TOKEN,
        type="event_callback",
        event=dict(
            app_id=APP,
            tenant_key=TENANT,
            type="approval_instance",
            approval_code=CODE,
            instance_code="instance-1",
            status="APPROVED",
            operate_time=str(NOW * 1000),
        ),
    )


def encrypted(value, *, padding=True):
    plain = json.dumps(value, ensure_ascii=False).encode() if isinstance(value, dict) else value
    count = 16 - len(plain) % 16
    plain += bytes([count]) * count if padding else bytes([0]) * count
    iv = bytes(range(16))
    cipher = Cipher(
        algorithms.AES(hashlib.sha256(KEY.encode()).digest()), modes.CBC(iv)
    ).encryptor()
    return json.dumps(
        {"encrypt": base64.b64encode(iv + cipher.update(plain) + cipher.finalize()).decode()}
    ).encode()


def headers(body, *, timestamp=str(NOW), nonce="nonce-1"):
    signature = hashlib.sha256((timestamp + nonce + KEY).encode() + body).hexdigest()
    return {
        "X-Lark-Request-Timestamp": timestamp,
        "X-Lark-Request-Nonce": nonce,
        "X-Lark-Signature": signature,
    }


def verify(body, h=None, **kwargs):
    return verify_approval_request(
        body,
        h if h is not None else headers(body),
        encrypt_key=KEY,
        verification_token=TOKEN,
        app_id=APP,
        allowed_tenants=[TENANT],
        now=NOW,
        **kwargs,
    )


def test_official_feishu_aes_vector():
    assert (
        decrypt_event("P37w+VZImNgPEO1RBhJ6RtKl7n6zymIbEG1pReEzghk=", "test key") == b"hello world"
    )


def test_raw_byte_signature_and_v1_identity_are_separate_from_token():
    value = envelope()
    value["extra"] = "合成中文原文字节"
    event = verify(encrypted(value))
    assert (event.event_id, event.app_id, event.tenant_key, event.instance_code) == (
        "event-1",
        APP,
        TENANT,
        "instance-1",
    )
    assert event.operation_time == NOW * 1000
    assert event.status == "APPROVED"
    assert not hasattr(event, "token")
    assert TOKEN not in repr(event)


def test_exact_retry_has_same_semantic_digest_with_different_delivery_headers():
    value = envelope()
    one = verify(encrypted(value))
    value["ts"] = str(NOW + 1)
    two = verify(encrypted(value), headers(encrypted(value), nonce="retry-2"))
    assert one.payload_hash == two.payload_hash


@pytest.mark.parametrize(
    "field,value",
    [
        ("app_id", "other-app"),
        ("tenant_key", "other-tenant"),
        ("type", "im.message.receive_v1"),
        ("status", "UNKNOWN"),
        ("status", []),
        ("status", {}),
        ("instance_code", ""),
        ("instance_code", "x" * 129),
        ("approval_code", "unsupported-code"),
        ("operate_time", True),
        ("operate_time", "-1"),
        ("operate_time", str((NOW + 301) * 1000)),
    ],
)
def test_untrusted_or_invalid_fields_rejected(field, value):
    data = envelope()
    data["event"][field] = value
    with pytest.raises(VerificationError):
        verify(encrypted(data))


@pytest.mark.parametrize(
    "name,value",
    [
        ("X-Lark-Signature", "0" * 64),
        ("X-Lark-Signature", "not-hex"),
        ("X-Lark-Request-Timestamp", str(NOW - 301)),
        ("X-Lark-Request-Timestamp", str(NOW + 301)),
        ("X-Lark-Request-Nonce", ""),
        ("X-Lark-Request-Nonce", "x" * 129),
    ],
)
def test_bad_signature_headers_rejected(name, value):
    body = encrypted(envelope())
    h = headers(body)
    h[name] = value
    with pytest.raises(VerificationError):
        verify(body, h)


def test_plaintext_not_accepted_even_with_a_valid_signature():
    with pytest.raises(VerificationError):
        verify(json.dumps(envelope()).encode())


def test_token_mismatch_after_valid_signature_rejected():
    data = envelope()
    data["token"] = "wrong"
    with pytest.raises(VerificationError):
        verify(encrypted(data))


def test_no_unsigned_operational_event():
    with pytest.raises(VerificationError):
        verify(encrypted(envelope()), {})


def test_challenge_without_signature_requires_encryption_and_matching_token():
    result = verify(
        encrypted(dict(type="url_verification", token=TOKEN, challenge="synthetic-challenge")), {}
    )
    assert result.challenge == "synthetic-challenge"
    with pytest.raises(VerificationError):
        verify(
            encrypted(
                dict(type="url_verification", token="wrong", challenge="synthetic-challenge")
            ),
            {},
        )


def test_invalid_padding_and_duplicate_json_fields_rejected():
    with pytest.raises(VerificationError):
        verify(encrypted(envelope(), padding=False))
    with pytest.raises(VerificationError):
        verify(
            encrypted(
                b'{"type":"url_verification","token":"synthetic-verification","challenge":"one","challenge":"two"}'
            ),
            {},
        )


def test_oversize_request_rejected_before_decryption():
    with pytest.raises(VerificationError):
        verify(b"x" * 262145)


def test_reverted_accepts_integer_operation_timestamp_not_boolean():
    data = envelope()
    data["event"].update(status="REVERTED", operate_time=NOW * 1000)
    assert verify(encrypted(data)).status == "REVERTED"


def test_invalid_signature_is_rejected_before_decryption(monkeypatch):
    from modules.integration.feishu import event_verifier

    invoked = []
    original = event_verifier.decrypt_event

    def observe(*args):
        invoked.append(True)
        return original(*args)

    monkeypatch.setattr(event_verifier, "decrypt_event", observe)
    body = encrypted(envelope())
    h = headers(body)
    h["X-Lark-Signature"] = "0" * 64
    with pytest.raises(VerificationError):
        verify(body, h)
    assert not invoked


@pytest.mark.parametrize("value", [True, "NaN", "Infinity", "-100", {}, 123])
def test_envelope_timestamp_has_explicit_string_type(value):
    data = envelope()
    data["ts"] = value
    with pytest.raises(VerificationError):
        verify(encrypted(data))


def test_invalid_unicode_token_is_a_controlled_verification_error():
    data = envelope()
    data["token"] = "\ud800"
    with pytest.raises(VerificationError):
        verify(encrypted(json.dumps(data).encode()))
