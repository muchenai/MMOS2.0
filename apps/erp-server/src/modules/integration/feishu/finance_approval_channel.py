"""Finance bot configuration and private SDK channel proof, without DB or network."""

import re
import time
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from types import MappingProxyType

from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from .apps import business_app
from .event_verifier import VerificationError, parse_approval_notification
from .payroll_approval import payroll_notification_codes

_TYPES = {"PROJECT_PAYMENT", "EXPENSE_CLAIM", "CORPORATE_PAYMENT", "LOAN_REQUEST"}
_finance_channel_body = ContextVar("feishu_finance_approval_channel_body", default=None)


@dataclass(frozen=True)
class FinanceApprovalChannelConfig:
    app_id: str
    app_secret: str = field(repr=False)
    tenant_key: str
    definitions: Mapping[str, str]


def _identifier(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value))


@sensitive_variables()
def check_finance_approval_observation_config(*, require_enabled=True):
    app = business_app("finance")
    definitions = getattr(settings, "FEISHU_FINANCE_APPROVAL_DEFINITIONS", {})
    tenants = getattr(settings, "FEISHU_ALLOWED_TENANT_KEYS", [])
    tenant = getattr(settings, "FEISHU_FINANCE_APPROVAL_TENANT_KEY", "")
    invalid = "finance_approval_observation_not_configured"
    if (
        (
            require_enabled
            and not getattr(settings, "FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED", False)
        )
        or not _identifier(app.app_id)
        or not isinstance(app.app_secret, str)
        or not app.app_secret.strip()
        or not isinstance(tenants, (list, tuple))
        or not tenants
        or any(not _identifier(value) for value in tenants)
        or not isinstance(tenant, str)
        or not isinstance(definitions, dict)
        or not definitions
        or any(kind not in _TYPES or not _identifier(code) for kind, code in definitions.items())
        or len(set(definitions.values())) != len(definitions)
    ):
        raise VerificationError(invalid)
    if tenant:
        if tenant not in tenants:
            raise VerificationError(invalid)
    elif len(tenants) == 1:
        tenant = tenants[0]
    else:
        raise VerificationError(invalid)
    return FinanceApprovalChannelConfig(
        app.app_id, app.app_secret, tenant, MappingProxyType(dict(definitions))
    )


@sensitive_variables()
def _parse_finance_notification(body):
    config = check_finance_approval_observation_config()
    codes = set(config.definitions.values())
    for salary in payroll_notification_codes("finance", config.app_id, config.tenant_key):
        if salary in codes:
            raise VerificationError("finance_approval_definition_conflict")
        codes.add(salary)
    return parse_approval_notification(
        body,
        app_id=config.app_id,
        allowed_tenants=[config.tenant_key],
        approval_codes=codes,
        now=time.time(),
    )


@sensitive_variables()
def parse_trusted_finance_approval_event(body):
    """Only the finance SDK receiver installs this proof for its persistence call."""
    if not isinstance(body, bytes) or _finance_channel_body.get() is not body:
        raise VerificationError("finance_approval_channel_required")
    # Recheck current configuration before the business transaction starts.
    return _parse_finance_notification(body)


@sensitive_variables()
def _persist_finance_channel_event(body, observe):
    _parse_finance_notification(body)
    token = _finance_channel_body.set(body)
    try:
        return observe(body)
    finally:
        _finance_channel_body.reset(token)
