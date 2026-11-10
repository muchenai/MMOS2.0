"""Finance resolution controls; project quotation money keeps its existing policy."""

from django.core.exceptions import PermissionDenied

from modules.iam.services import (
    finance_field_access,
    require_finance_fields,
    require_finance_workspace,
)

INPUTS = {
    "method": "resolution_method",
    "amount": "amount",
    "receipt_id": "resolution_receipt",
    "target_project_id": "resolution_target_project",
    "evidence_url": "resolution_evidence_url",
    "reference": "resolution_reference",
    "reason": "resolution_reason",
}
COMMON = (
    "amount",
    "resolution_method",
    "resolution_evidence_url",
    "resolution_reference",
    "resolution_reason",
)


def resolution_access(actor, project, *, data=None, context=None):
    context = require_finance_workspace(actor, context=context)
    require_finance_fields(
        actor, "invoice", ("amount",), action="view", owner_person_id=project.pm_id, context=context
    )
    require_finance_fields(
        actor,
        "receipt",
        ("amount", "unallocated_amount", "reference"),
        action="view",
        owner_person_id=project.pm_id,
        context=context,
    )
    fields = (
        COMMON
        if data is None
        else tuple(field for key, field in INPUTS.items() if key in data and data[key] is not None)
    )
    require_finance_fields(actor, "receipt", fields, owner_person_id=project.pm_id, context=context)
    return finance_field_access(actor, "receipt", owner_person_id=project.pm_id, context=context)


def can_resolve(actor, project, *, context=None):
    try:
        resolution_access(actor, project, context=context)
        return True
    except PermissionDenied:
        return False


def transfer_access(actor, project, *, context=None):
    context = require_finance_workspace(actor, context=context)
    require_finance_fields(
        actor,
        "receipt",
        ("amount", "resolution_target_project"),
        owner_person_id=project.pm_id,
        context=context,
    )
    return finance_field_access(actor, "receipt", owner_person_id=project.pm_id, context=context)


def finance_adjustment_out(raw, access):
    """Project history keeps its policy; only financial copies use this projection."""
    resolutions = []
    for row in raw["resolutions"]:
        result = {key: row[key] for key in ("id", "created_at")}
        for key, field in {
            "method": "resolution_method",
            "amount": "amount",
            "receipt_id": "resolution_receipt",
            "target_receipt_id": "resolution_target_project",
            "reference": "resolution_reference",
            "reason": "resolution_reason",
            "evidence_url": "resolution_evidence_url",
        }.items():
            allowed = access[field]["read"] == "full"
            if key == "evidence_url":
                allowed &= access["resolution_evidence_url"]["exportable"]
            result[key] = row[key] if allowed else None
        result["actor_id"] = None  # No financial history-actor fact is registered here.
        resolutions.append({**result, "field_access": access})
    return {**raw, "resolutions": resolutions, "field_access": access}
