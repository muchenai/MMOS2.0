"""Handle a contact change on the authenticated Feishu HR app connection."""

import re

from django.conf import settings
from django.db import close_old_connections, connections
from django.views.decorators.debug import sensitive_variables

from .apps import business_app
from .event_verifier import MAX_BODY, VerificationError, _id, _json


@sensitive_variables()
def dispatch_onboarding_contact_change(body, connection_app_id):
    if connection_app_id != business_app("hr").app_id or not connection_app_id:
        return False
    if not isinstance(body, bytes) or not body or len(body) > MAX_BODY:
        raise VerificationError("invalid_contact_event")
    envelope = _json(body)
    header = envelope.get("header")
    if not isinstance(header, dict) or header.get("event_type") != "contact.user.updated_v3":
        return False
    tenant_key = _id(header.get("tenant_key"))
    if (
        envelope.get("schema") != "2.0"
        or header.get("app_id") != connection_app_id
        or tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS
    ):
        raise VerificationError("invalid_contact_event")
    _id(header.get("event_id"))
    event = envelope.get("event")
    user = event.get("object") if isinstance(event, dict) else None
    if not isinstance(user, dict):
        raise VerificationError("invalid_contact_event")
    open_id = user.get("open_id")
    if open_id is None:
        # Some events omit the account ID. The scheduled query will pick up the case.
        return True
    if not isinstance(open_id, str) or not re.fullmatch(r"ou_[A-Za-z0-9_-]{1,125}", open_id):
        raise VerificationError("invalid_contact_event")

    # A valid directory notification belongs to this channel even when activation is off.
    if not settings.FEISHU_ONBOARDING_ACTIVATION_ENABLED:
        return True

    from modules.hr.services import enqueue_activation_for_feishu_event

    close_old_connections()
    try:
        enqueue_activation_for_feishu_event(
            app_id=connection_app_id, tenant_key=tenant_key, open_id=open_id
        )
    finally:
        connections.close_all()
    return True
