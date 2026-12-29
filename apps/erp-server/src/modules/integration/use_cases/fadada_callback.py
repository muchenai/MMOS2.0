"""Fadada signing-task callbacks.

The callback is treated as a *trigger*, never as the source of truth: the payload is
only used to find the signing task, and the authoritative status is then re-read from
the Fadada API by the regular follow-up worker. A forged or replayed request can
therefore cause a redundant read, but it can never move a contract to a new state.
"""

import hmac
import json
import re
from dataclasses import dataclass, field
from hashlib import sha256
from urllib.parse import parse_qs

from django.conf import settings
from django.views.decorators.debug import sensitive_variables

MAX_BODY = 262144
NOTIFY_URL_VERIFY_EVENT = "notifyUrlVerify"
FASC_SIGN_TYPE = "HMAC-SHA256"
FASC_SIGN_HEADERS = (
    "X-FASC-App-Id",
    "X-FASC-Event",
    "X-FASC-Nonce",
    "X-FASC-Sign-Type",
    "X-FASC-Timestamp",
)
_HEX_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
TASK_EVENTS = frozenset(
    {
        "sign-task-created",
        "sign-task-filled",
        "sign-task-signed",
        "sign-task-finished",
        "sign-task-terminated",
        "sign-task-expired",
        "sign-task-revoked",
        "sign-task-abolishing",
    }
)


class CallbackRejected(ValueError):
    """Only safe codes leave this module; payloads and secrets never do."""

    def __init__(self, code, status):
        self.code = code
        self.status = status
        super().__init__(code)


@dataclass(frozen=True)
class CallbackEvent:
    event: str = ""
    task_id: str = ""
    onboarding_id: int | None = None
    queued: bool = False
    ignored: str = ""
    provider: dict = field(default_factory=dict)


def _decode(raw: bytes, content_type: str) -> dict:
    text = raw.decode("utf-8", "replace").strip()
    if not text:
        return {}
    if "json" in content_type.lower() or text.startswith("{"):
        try:
            body = json.loads(text)
        except ValueError:
            raise CallbackRejected("invalid_callback", 400) from None
        return body if isinstance(body, dict) else {}
    parsed = parse_qs(text, keep_blank_values=True)
    return {key: values[-1] for key, values in parsed.items()}


def _nested(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def _biz(body: dict) -> dict:
    for key in ("bizContent", "biz_content", "data", "payload"):
        nested = _nested(body.get(key))
        if nested:
            return nested
    return body


def _normalize_headers(headers) -> dict[str, str]:
    if not headers:
        return {}
    return {str(key).lower(): str(value) for key, value in headers.items() if value is not None}


@sensitive_variables("app_secret")
def _compute_fasc_sign(params: dict[str, str], *, timestamp: str, app_secret: str) -> str:
    parameters = "&".join(f"{key}={value}" for key, value in sorted(params.items()))
    key = hmac.digest(app_secret.encode("utf-8"), timestamp.encode("utf-8"), "sha256")
    return hmac.digest(
        key, sha256(parameters.encode("utf-8")).hexdigest().encode("utf-8"), "sha256"
    ).hex()


@sensitive_variables()
def _verify_fasc_signature(body: dict, lowered_headers: dict[str, str]) -> str:
    """Verify FASC v5.1 HMAC-SHA256 callback headers and return the signed event name."""
    app_secret = str(getattr(settings, "FADADA_APP_SECRET", "") or "").strip()
    if not app_secret:
        raise CallbackRejected("callback_signature_not_configured", 401)

    sign_params: dict[str, str] = {}
    for header_name in FASC_SIGN_HEADERS:
        value = lowered_headers.get(header_name.lower(), "").strip()
        if not value:
            raise CallbackRejected("missing_callback_signature_headers", 401)
        sign_params[header_name] = value

    supplied_sign = lowered_headers.get("x-fasc-sign", "").strip()
    if not supplied_sign:
        raise CallbackRejected("missing_callback_signature_headers", 401)
    if not _HEX_SHA256_RE.fullmatch(supplied_sign):
        raise CallbackRejected("invalid_callback_signature", 401)

    if sign_params["X-FASC-Sign-Type"] != FASC_SIGN_TYPE:
        raise CallbackRejected("invalid_callback_signature", 401)

    configured_app_id = str(getattr(settings, "FADADA_APP_ID", "") or "").strip()
    if configured_app_id and not hmac.compare_digest(
        configured_app_id, sign_params["X-FASC-App-Id"]
    ):
        raise CallbackRejected("invalid_callback_app_id", 401)

    raw_biz_content = body.get("bizContent")
    if raw_biz_content is not None and not isinstance(raw_biz_content, str):
        raise CallbackRejected("invalid_callback_signature", 401)
    if isinstance(raw_biz_content, str) and raw_biz_content:
        sign_params["bizContent"] = raw_biz_content

    expected_sign = _compute_fasc_sign(
        sign_params,
        timestamp=sign_params["X-FASC-Timestamp"],
        app_secret=app_secret,
    )
    if not hmac.compare_digest(expected_sign, supplied_sign.lower()):
        raise CallbackRejected("invalid_callback_signature", 401)
    return sign_params["X-FASC-Event"]


@sensitive_variables()
def _authorize(body: dict, lowered_headers: dict[str, str]) -> str | None:
    expected = str(getattr(settings, "FADADA_CALLBACK_TOKEN", "") or "")
    if expected:
        supplied = lowered_headers.get("x-fadada-callback-token") or body.get("token") or ""
        if not hmac.compare_digest(expected, str(supplied)):
            raise CallbackRejected("invalid_callback_token", 401)

    app_secret = str(getattr(settings, "FADADA_APP_SECRET", "") or "").strip()
    has_fasc_headers = any(key.startswith("x-fasc-") for key in lowered_headers)
    body_event = str(body.get("event") or body.get("eventType") or "").strip()
    if app_secret or has_fasc_headers or body_event == NOTIFY_URL_VERIFY_EVENT:
        return _verify_fasc_signature(body, lowered_headers)
    return None


def _task_id(biz: dict) -> str:
    for key in ("signTaskId", "sign_task_id", "taskId"):
        value = biz.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def receive_callback(raw: bytes, content_type: str, headers) -> CallbackEvent:
    if len(raw) > MAX_BODY:
        raise CallbackRejected("callback_too_large", 413)
    body = _decode(raw, content_type)
    lowered_headers = _normalize_headers(headers)
    signed_event = _authorize(body, lowered_headers)
    if signed_event is not None:
        event = signed_event
        if event == NOTIFY_URL_VERIFY_EVENT:
            return CallbackEvent(event=event, ignored="notify_url_verify")
        biz = _nested(body.get("bizContent")) or {}
    else:
        biz = _biz(body)
        event = str(body.get("event") or body.get("eventType") or "")
    task_id = _task_id(biz)
    if not task_id:
        raise CallbackRejected("callback_without_task", 400)

    from django.db.models import Q

    from modules.hr.models import EmploymentContract

    contract = (
        EmploymentContract.objects.filter(
            Q(details__source__in=["fadada_direct", "fadada_renewal", "fadada_word_pdf"])
            | Q(render_mode__in=["word_pdf", "external_claimed"]),
            details__task_id=task_id,
        )
        .order_by("-pk")
        .first()
    )
    if contract is None:
        # 旧版误放行的重发清空了 task_id，原任务仍需回查。
        contract = EmploymentContract.objects.filter(
            details__source="fadada_direct",
            details__state="retry_ready",
            details__terminal_retry__provider_status="abolishing",
            details__terminal_retry__task_id=task_id,
        ).first()
    if contract is None:
        return CallbackEvent(event=event, task_id=task_id, ignored="unknown_task")
    details = contract.details if isinstance(contract.details, dict) else {}
    if details.get("source") == "fadada_word_pdf" or contract.render_mode in {
        "word_pdf",
        "external_claimed",
    }:
        from modules.hr.services import request_word_pdf_contract_followup

        if event and event not in TASK_EVENTS:
            return CallbackEvent(event=event, task_id=task_id, ignored="unhandled_event")
        queued = request_word_pdf_contract_followup(contract.pk)
        return CallbackEvent(
            event=event,
            task_id=task_id,
            onboarding_id=(
                details.get("onboarding_id")
                if isinstance(details.get("onboarding_id"), int)
                else None
            ),
            queued=queued,
            provider={"contract_id": contract.pk, "state": details.get("state")},
        )
    if details.get("source") == "fadada_renewal":
        from modules.hr.services import request_renewal_contract_followup

        if event and event not in TASK_EVENTS:
            return CallbackEvent(event=event, task_id=task_id, ignored="unhandled_event")
        queued = request_renewal_contract_followup(contract.pk)
        return CallbackEvent(
            event=event, task_id=task_id, queued=queued, provider={"contract_id": contract.pk}
        )
    onboarding_id = details.get("onboarding_id")
    if not isinstance(onboarding_id, int):
        return CallbackEvent(event=event, task_id=task_id, ignored="unlinked_task")
    if event and event not in TASK_EVENTS:
        return CallbackEvent(
            event=event, task_id=task_id, onboarding_id=onboarding_id, ignored="unhandled_event"
        )

    from modules.hr.services import request_direct_onboarding_contract

    # The worker re-reads the vendor status, so publishing now is enough; the
    # callback response never waits for the vendor round-trip.
    request_direct_onboarding_contract(onboarding_id, followup_only=True)
    return CallbackEvent(
        event=event,
        task_id=task_id,
        onboarding_id=onboarding_id,
        queued=True,
        provider={"contract_id": contract.pk, "state": details.get("state")},
    )
