"""Read-only deployment checks; never contact Feishu or change configuration."""

import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.views.decorators.debug import sensitive_variables

from ..feishu.event_verifier import VerificationError
from ..feishu.finance_approval_channel import check_finance_approval_observation_config
from ..models import FeishuSyncConfig
from .finance_attachment_presence import valid_presence_rules

_MAPPING_KEYS = {
    "approval_code",
    "amount_widget_id",
    "reason_widget_id",
    "constant_currency",
    "attachment_widget_ids",
    "attachment_presence_rules",
    "field_labels",
    "project_code_widget_id",
    "project_name_widget_id",
    "payment_date_widget_id",
    "payment_details_widget_id",
    "detail_fields",
}


def _field_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value))


def _fields_valid(kind, code, mapping):
    if not isinstance(mapping, dict) or not mapping or set(mapping) - _MAPPING_KEYS:
        return False
    if mapping.get("approval_code") != code:
        return False
    details = ("payment_details_widget_id", "payment_date_widget_id", "detail_fields")
    if kind != "PROJECT_PAYMENT" and any(key in mapping for key in details):
        return False
    if mapping.get("payment_details_widget_id"):
        fields = mapping.get("detail_fields")
        if not (
            _field_id(mapping.get("payment_details_widget_id"))
            and _field_id(mapping.get("payment_date_widget_id"))
            and mapping["payment_details_widget_id"] != mapping["payment_date_widget_id"]
            and isinstance(fields, dict)
            and set(fields) == {"project_name", "project_code", "reason", "amount"}
            and all(_field_id(value) for value in fields.values())
            and len(set(fields.values())) == 4
        ):
            return False
    elif not _field_id(mapping.get("amount_widget_id")) or any(key in mapping for key in details):
        return False
    for key in ("reason_widget_id", "project_code_widget_id", "project_name_widget_id"):
        if key in mapping and not _field_id(mapping[key]):
            return False
    allowed = ("CNY", "USD", "SGD", "HKD", "MYR") if kind == "CORPORATE_PAYMENT" else ("CNY",)
    if mapping.get("constant_currency") is not None and mapping["constant_currency"] not in allowed:
        return False
    attachments = mapping.get("attachment_widget_ids", [])
    labels = mapping.get("field_labels", {})
    return (
        isinstance(attachments, list)
        and all(_field_id(value) for value in attachments)
        and len(set(attachments)) == len(attachments)
        and valid_presence_rules(attachments, mapping.get("attachment_presence_rules", {}))
        and isinstance(labels, dict)
        and all(_field_id(key) and isinstance(value, str) for key, value in labels.items())
    )


@sensitive_variables()
def finance_approval_settings():
    config = check_finance_approval_observation_config(require_enabled=False)
    mappings = settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS
    if not isinstance(mappings, dict) or set(mappings) - set(config.definitions):
        raise VerificationError("finance_approval_fields_unconfirmed")
    if any(
        not _fields_valid(kind, code, mappings.get(kind))
        for kind, code in config.definitions.items()
    ):
        raise VerificationError("finance_approval_fields_unconfirmed")
    return config


@sensitive_variables()
def check_finance_approval_readiness():
    config = finance_approval_settings()
    row = (
        FeishuSyncConfig.objects.filter(app_id=config.app_id, tenant__tenant_key=config.tenant_key)
        .select_related("tenant", "company")
        .first()
    )
    if row is None:
        raise VerificationError("finance_approval_company_not_configured")
    try:
        row.full_clean()
    except ValidationError:
        raise VerificationError("finance_approval_company_config_invalid") from None
    if row.tenant.status != "ACTIVE":
        raise VerificationError("finance_approval_tenant_inactive")
    if not row.read_enabled or not row.approval_enabled:
        raise VerificationError("finance_approval_reading_disabled")
    if row.writeback_enabled:
        raise VerificationError("finance_approval_writeback_forbidden")
    return {
        "config_id": row.pk,
        "company_id": row.company_id,
        "definitions": len(config.definitions),
        "listener_enabled": bool(settings.FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED),
        "external_subscription_verified": False,
    }
