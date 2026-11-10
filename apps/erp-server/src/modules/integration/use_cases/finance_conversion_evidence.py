"""Read-only original eligibility evidence for an explicit IAM conversion.

No source/network I/O and no raw content, URLs, tokens or financial values leave
this module. Runtime downloads still re-fetch and prove current source content.
"""

import hashlib
import json

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError

from modules.iam.models import User
from modules.iam.services import person_access_ended

from ..models import FinanceApprovalRecord
from .finance_approval_access import finance_configs
from .finance_approval_projection import original_allowed


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def finance_original_conversion_evidence(actor):
    if not isinstance(actor, User) or actor.pk is None or actor._state.adding:
        raise PermissionDenied
    user = User.objects.filter(
        pk=actor.pk,
        is_active=True,
        is_superuser=True,
        is_integration_principal=False,
        integration_authorities__isnull=True,
    ).first()
    if user is None or person_access_ended(user.pk):
        raise PermissionDenied
    # Batch config eligibility once, rather than invoking valid_record_source's
    # query for every record. Its model validation remains identical.
    configs = {}
    for config in finance_configs().select_related("tenant", "company"):
        try:
            config.full_clean()
        except ValidationError:
            continue
        configs[config.pk] = config
    definitions = getattr(settings, "FEISHU_FINANCE_APPROVAL_DEFINITIONS", {})
    mappings = getattr(settings, "FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS", {})
    # Only explicit non-secret mapping identity/shape; no source values hashed.
    mapping_shape = {}
    for kind, mapping in mappings.items() if isinstance(mappings, dict) else ():
        if not isinstance(mapping, dict):
            mapping_shape[kind] = "invalid"
            continue
        mapping_shape[kind] = {
            key: value
            for key, value in mapping.items()
            if key
            in {
                "approval_code",
                "amount_widget_id",
                "reason_widget_id",
                "project_name_widget_id",
                "project_code_widget_id",
                "payment_date_widget_id",
                "payment_details_widget_id",
                "detail_fields",
                "attachment_widget_ids",
                "attachment_presence_rules",
                "constant_currency",
            }
        }
    records = []
    rows = (
        FinanceApprovalRecord.objects.exclude(attachments=[])
        .select_related("config__tenant", "config__company")
        .order_by("pk")
    )
    for row in rows.iterator(chunk_size=200):
        controlled = isinstance(row.attachments, list) and any(
            isinstance(a, dict) and a.get("status") == "CONTROLLED" for a in row.attachments
        )
        if not controlled:
            continue
        config = configs.get(row.config_id)
        saved_reference = any(
            isinstance(a, dict)
            and a.get("status") == "CONTROLLED"
            and isinstance(a.get("source_field_id"), str)
            and a["source_field_id"]
            and isinstance(a.get("source_reference"), str)
            and a["source_reference"]
            for a in row.attachments
        )
        eligible = bool(
            saved_reference
            and config
            and row.app_id == config.app_id
            and row.tenant_key == config.tenant.tenant_key
            and row.source_instance_code
            and row.source_approval_code == definitions.get(row.approval_type)
        )
        known = bool(original_allowed(row, {"attachments": {"exportable": True}}))
        records.append(
            {
                "record_id": row.pk,
                "version": row.version,
                "read_generation": row.read_generation,
                "updated_at": row.updated_at.isoformat(),
                "config_id": row.config_id,
                "company_id": row.config.company_id if row.config_id else None,
                "approval_type": row.approval_type,
                "old_eligible": eligible,
                "known": known,
                "reason": "known"
                if eligible and known
                else "unmapped_content"
                if eligible
                else "old_source_unavailable",
            }
        )
    proof = {
        "version": "finance-original-evidence.v1",
        "records": records,
        "mapping_digest": _digest(mapping_shape),
    }
    return {**proof, "digest": _digest(proof)}
