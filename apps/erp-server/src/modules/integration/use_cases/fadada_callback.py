"""Fadada signing-task callbacks.

The callback is treated as a *trigger*, never as the source of truth: the payload is
only used to find the signing task, and the authoritative status is then re-read from
the Fadada API by the regular follow-up worker. A forged or replayed request can
therefore cause a redundant read, but it can never move a contract to a new state.
"""

import hmac
import json
from dataclasses import dataclass, field
from urllib.parse import parse_qs

from django.conf import settings

from ..adapters.fadada import fasc_signature

MAX_BODY = 262144
FASC_HEADERS = (
    "X-FASC-App-Id",
    "X-FASC-Sign-Type",
    "X-FASC-Timestamp",
    "X-FASC-Nonce",
    "X-FASC-Event",
)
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
    if "json" in content_type or text.startswith("{"):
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
            value = json.loads(value)
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def _biz(body: dict) -> dict:
    for key in ("bizContent", "biz_content", "data", "payload"):
        nested = _nested(body.get(key))
        if nested:
            return nested
    return body


def _authenticated_event(body: dict, headers) -> tuple[str, dict]:
    fields = {name: headers.get(name, "") for name in FASC_HEADERS}
    signature = headers.get("X-FASC-Sign", "")
    if signature or any(fields.values()):
        content = body.get("bizContent")
        if (
            not settings.FADADA_APP_SECRET
            or not all(fields.values())
            or fields["X-FASC-App-Id"] != settings.FADADA_APP_ID
            or fields["X-FASC-Sign-Type"] != "HMAC-SHA256"
            or not isinstance(content, str)
            or not signature.isascii()
            or not hmac.compare_digest(
                signature,
                fasc_signature(fields | {"bizContent": content}, settings.FADADA_APP_SECRET),
            )
        ):
            raise CallbackRejected("invalid_callback_signature", 401)
        # Only these values are covered by the provider signature.
        biz = _nested(content)
        if biz is None:
            raise CallbackRejected("invalid_callback", 400)
        return fields["X-FASC-Event"], biz

    expected = settings.FADADA_CALLBACK_TOKEN
    if expected:
        supplied = headers.get("X-FADADA-Callback-Token") or body.get("token") or ""
        if not hmac.compare_digest(expected.encode(), str(supplied).encode()):
            raise CallbackRejected("invalid_callback_token", 401)
    elif settings.FADADA_APP_SECRET:
        raise CallbackRejected("invalid_callback_signature", 401)
    return str(body.get("event") or body.get("eventType") or ""), _biz(body)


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
    event, biz = _authenticated_event(body, headers)
    task_id = _task_id(biz)
    if headers.get("X-FASC-Event") == "notifyUrlVerify":
        if task_id or biz.get("code") != "10000":
            raise CallbackRejected("invalid_url_verification", 400)
        return CallbackEvent(event=event, ignored="url_verification")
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
