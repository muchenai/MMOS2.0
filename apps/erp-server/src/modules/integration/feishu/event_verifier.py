"""飞书 v1 审批协议；无 DB/网络副作用，不是 HR 生效授权凭证。"""

import base64
import hashlib
import hmac
import json
import re
from dataclasses import dataclass

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from .approval_field_mapping import DISPLAY_MAPPINGS, MAPPINGS
from .outing import OUTING_CODES

MAX_BODY = 262144
MAX_SKEW = 300
STATUSES = frozenset(
    {
        "PENDING",
        "APPROVED",
        "REJECTED",
        "CANCELED",
        "DELETED",
        "REVERTED",
        "OVERTIME_CLOSE",
        "OVERTIME_RECOVER",
    }
)


class VerificationError(ValueError):
    """仅安全错误码，异常中不含请求原文或凭证。"""

    def __init__(self, code="invalid_approval_event"):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class VerificationChallenge:
    challenge: str


@dataclass(frozen=True)
class VerifiedApprovalEvent:
    event_id: str
    app_id: str
    tenant_key: str
    approval_code: str
    instance_code: str
    status: str
    operation_time: int
    nonce: str
    request_timestamp: int
    payload_hash: str


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise VerificationError()
        result[key] = value
    return result


def _json(body):
    try:
        result = json.loads(body, object_pairs_hook=_object)
    except (ValueError, UnicodeError, RecursionError):
        raise VerificationError() from None
    if not isinstance(result, dict):
        raise VerificationError()
    return result


def _id(value, limit=128):
    if not isinstance(value, str) or not value or len(value) > limit or re.search(r"\s", value):
        raise VerificationError()
    return value


@sensitive_variables()
def decrypt_event(encrypted: str, encrypt_key: str) -> bytes:
    try:
        if not isinstance(encrypted, str) or not isinstance(encrypt_key, str) or not encrypt_key:
            raise VerificationError()
        data = base64.b64decode(encrypted, validate=True)
        if len(data) < 32 or len(data) % 16:
            raise VerificationError()
        decryptor = Cipher(
            algorithms.AES(hashlib.sha256(encrypt_key.encode()).digest()), modes.CBC(data[:16])
        ).decryptor()
        plain = decryptor.update(data[16:]) + decryptor.finalize()
        unpadder = padding.PKCS7(128).unpadder()
        return unpadder.update(plain) + unpadder.finalize()
    except (ValueError, TypeError, UnicodeError):
        raise VerificationError() from None


@sensitive_variables()
def _signature(body, headers, encrypt_key, now):
    lowered = {str(key).lower(): value for key, value in headers.items()}
    names = {"x-lark-request-timestamp", "x-lark-request-nonce", "x-lark-signature"}
    if not names.intersection(lowered):
        return None  # 仅允许继续核验 URL challenge，不允许业务事件。
    timestamp = lowered.get("x-lark-request-timestamp", "")
    nonce = _id(lowered.get("x-lark-request-nonce"))
    signature = lowered.get("x-lark-signature", "")
    if (
        not isinstance(timestamp, str)
        or not re.fullmatch(r"[0-9]{10}", timestamp)
        or abs(int(timestamp) - now) > MAX_SKEW
    ):
        raise VerificationError()
    if not isinstance(signature, str) or not re.fullmatch(r"[0-9a-f]{64}", signature):
        raise VerificationError()
    expected = hashlib.sha256((timestamp + nonce + encrypt_key).encode() + body).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise VerificationError()
    return nonce, int(timestamp)


@sensitive_variables()
def verify_approval_request(
    body: bytes, headers, *, encrypt_key, verification_token, app_id, allowed_tenants, now
) -> VerifiedApprovalEvent | VerificationChallenge:
    if not encrypt_key or not verification_token or not app_id or not allowed_tenants:
        raise VerificationError("approval_not_configured")
    if not isinstance(body, bytes) or not body or len(body) > MAX_BODY:
        raise VerificationError()
    signature = _signature(body, headers, encrypt_key, now)
    outer = _json(body)
    if set(outer) != {"encrypt"}:
        raise VerificationError()
    envelope = _json(decrypt_event(outer["encrypt"], encrypt_key))
    token = envelope.get("token")
    if not isinstance(token, str):
        raise VerificationError()
    try:
        matches = hmac.compare_digest(token.encode(), verification_token.encode())
    except UnicodeError:
        raise VerificationError() from None
    if not matches:
        raise VerificationError()
    if envelope.get("type") == "url_verification":
        if set(envelope) != {"type", "token", "challenge"}:
            raise VerificationError()
        return VerificationChallenge(_id(envelope.get("challenge"), 256))
    # 只支持官方原生审批 v1，不把 schema=2 或其他事件误当审批。
    if envelope.get("type") != "event_callback" or signature is None:
        raise VerificationError()
    nonce, timestamp = signature
    return normalize_approval_notification(
        envelope,
        app_id=app_id,
        allowed_tenants=allowed_tenants,
        now=now,
        nonce=nonce,
        timestamp=timestamp,
    )


def approval_observation_codes():
    from .apps import approval_app
    from .outing_pilot import pilot_profile
    from .payroll_approval import payroll_notification_codes

    codes = {mapping.approval_code for mapping in MAPPINGS.values()}
    if settings.FEISHU_APPROVAL_APP_PROFILE == "hr" and approval_app().app_id:
        codes.update(mapping.approval_code for mapping in DISPLAY_MAPPINGS.values())
        codes.update(OUTING_CODES)
        profile = pilot_profile()
        if profile:
            codes.add(profile.code)
        if len(settings.FEISHU_ALLOWED_TENANT_KEYS) == 1:
            for salary in payroll_notification_codes(
                "hr", approval_app().app_id, settings.FEISHU_ALLOWED_TENANT_KEYS[0]
            ):
                if salary in codes:
                    raise VerificationError("hr_approval_definition_conflict")
                codes.add(salary)
    return codes


def parse_approval_notification(body: bytes, *, app_id, allowed_tenants, now, approval_codes=None):
    """只解析 SDK 可信通道的最小事件摘要；该函数不授予业务执行许可。"""
    if not isinstance(body, bytes) or not body or len(body) > MAX_BODY:
        raise VerificationError()
    return normalize_approval_notification(
        _json(body),
        app_id=app_id,
        allowed_tenants=allowed_tenants,
        now=now,
        nonce="",
        timestamp=int(now),
        approval_codes=approval_codes,
    )


def normalize_approval_notification(
    envelope, *, app_id, allowed_tenants, now, nonce, timestamp, approval_codes=None
):
    if (
        not app_id
        or not allowed_tenants
        or envelope.get("type") != "event_callback"
        or "schema" in envelope
    ):
        raise VerificationError()
    sent = envelope.get("ts")
    if not isinstance(sent, str) or not re.fullmatch(r"[0-9]{10}(?:\.[0-9]{1,20})?", sent):
        raise VerificationError()
    event_id = _id(envelope.get("uuid"))
    event = envelope.get("event")
    if not isinstance(event, dict) or event.get("type") != "approval_instance":
        raise VerificationError()
    received_app, tenant = _id(event.get("app_id"), 64), _id(event.get("tenant_key"))
    if received_app != app_id or tenant not in allowed_tenants:
        raise VerificationError()
    approval_code, instance_code = _id(event.get("approval_code")), _id(event.get("instance_code"))
    codes = (
        {mapping.approval_code for mapping in MAPPINGS.values()}
        if approval_codes is None
        else approval_codes
    )
    if (
        approval_code not in codes
        or not isinstance(event.get("status"), str)
        or event.get("status") not in STATUSES
    ):
        raise VerificationError()
    operate_time = event.get("operate_time")
    if type(operate_time) is int:
        pass
    elif isinstance(operate_time, str) and re.fullmatch(r"[0-9]{1,16}", operate_time):
        operate_time = int(operate_time)
    else:
        raise VerificationError()
    if operate_time < 1 or operate_time > int((now + MAX_SKEW) * 1000):
        raise VerificationError()
    safe = dict(
        event_id=event_id,
        app_id=received_app,
        tenant_key=tenant,
        approval_code=approval_code,
        instance_code=instance_code,
        status=event["status"],
        operation_time=operate_time,
    )
    digest = hashlib.sha256(
        json.dumps(safe, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return VerifiedApprovalEvent(
        **safe, nonce=nonce, request_timestamp=timestamp, payload_hash=digest
    )
