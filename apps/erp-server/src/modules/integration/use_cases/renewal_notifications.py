"""HR-app identity resolution and signed interactive-card callbacks."""

import hmac
import time

from django.conf import settings
from django.db.models import F

from ..feishu.apps import business_app
from ..feishu.bot_client import FeishuBotClient
from ..feishu.event_verifier import VerificationError, _json, _signature, decrypt_event
from ..models import FeishuPersonMapping


def send_renewal_notification(*, person_id, card, message_key, transport=None):
    if not getattr(settings, "FEISHU_RENEWAL_NOTIFICATIONS_ENABLED", False):
        raise ValueError("renewal_notifications_disabled")
    app = business_app("hr")
    if not app.app_id or not app.app_secret:
        raise ValueError("renewal_hr_app_unconfigured")
    mappings = list(
        FeishuPersonMapping.objects.filter(
            app_id=app.app_id,
            tenant__tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
            person_id=person_id,
            person__status="ACTIVE",
            employee_no_snapshot=F("person__employee_no"),
        )
        .exclude(employee_no_snapshot="")
        .values_list("user_id", flat=True)[:2]
    )
    if len(mappings) != 1 or not mappings[0]:
        raise ValueError("renewal_recipient_unverified")
    return FeishuBotClient("hr", transport=transport).send_card(
        mappings[0], card, message_key=message_key
    )


def receive_renewal_card(body, headers):
    key = settings.FEISHU_HR_EVENT_ENCRYPT_KEY
    token = settings.FEISHU_HR_EVENT_VERIFICATION_TOKEN
    if not key or not token or len(body) > 262144:
        raise VerificationError("renewal_callback_unconfigured")
    signature = _signature(body, headers, key, time.time())
    envelope = _json(body)
    if set(envelope) == {"encrypt"}:
        envelope = _json(decrypt_event(envelope["encrypt"], key))
    header = envelope.get("header") or {}
    supplied = header.get("token") or envelope.get("token")
    if not isinstance(supplied, str) or not hmac.compare_digest(supplied.encode(), token.encode()):
        raise VerificationError()
    if envelope.get("type") == "url_verification":
        challenge = envelope.get("challenge")
        if not isinstance(challenge, str) or not 0 < len(challenge) <= 256:
            raise VerificationError()
        return {"challenge": challenge}
    if (
        signature is None
        or header.get("event_type") != "card.action.trigger"
        or header.get("app_id") != business_app("hr").app_id
        or header.get("tenant_key") not in settings.FEISHU_ALLOWED_TENANT_KEYS
    ):
        raise VerificationError()
    event = envelope.get("event") or {}
    operator = event.get("operator") or {}
    mapping = FeishuPersonMapping.objects.filter(
        app_id=header["app_id"],
        tenant__tenant_key=header["tenant_key"],
        open_id=operator.get("open_id"),
        employee_no_snapshot=F("person__employee_no"),
    ).first()
    if mapping is None:
        raise VerificationError()
    from modules.hr.services import record_renewal_card_decision
    from modules.iam.models import UserPersonLink
    from modules.iam.services import active_person_id

    link = (
        UserPersonLink.objects.select_related("user")
        .filter(
            person_id=mapping.person_id, user__is_active=True, user__is_integration_principal=False
        )
        .first()
    )
    if link is None or active_person_id(link.user) != mapping.person_id:
        raise VerificationError()
    value = (event.get("action") or {}).get("value") or {}
    if not isinstance(value, dict) or not isinstance(value.get("renewal_token"), str):
        raise VerificationError()
    record_renewal_card_decision(link.user, value["renewal_token"], value.get("decision"))
    return {"toast": {"type": "success", "content": "本轮续签决定已保存"}}
