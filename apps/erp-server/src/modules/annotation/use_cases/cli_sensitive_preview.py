"""Read-only demand facts, with the domain's structure-before-row lock order."""

from django.shortcuts import get_object_or_404

from erp_server.command_contracts import SensitivePreview
from modules.iam.services import business_permissions_enabled, require_business_permission
from modules.organization.services import lock_structure_mutation

from ..models import ProjectRequirement
from .access import require_pmo
from .requirement_lifecycle import validate_unpublish


def unpublish_preview(actor, params, *, lock=False):
    if lock:
        lock_structure_mutation()
    if business_permissions_enabled():
        require_business_permission(actor, "annotation.view_all_requirements")
        require_business_permission(actor, "annotation.edit_requirement")
    else:
        require_pmo(actor)
    query = ProjectRequirement.objects
    if lock:
        query = query.select_for_update()
    row = get_object_or_404(query, pk=params["id"], is_legacy=False)
    canonical = dict(params)
    validate_unpublish(row, canonical)
    claims = list(
        row.initiation_requests.order_by("pk").values("id", "version", "status", "project_id")
    )
    bindings = {
        "result_reference": {"id": row.pk},
        "id": row.pk,
        "version": row.version,
        "status": row.status,
        "flow_revision": row.flow_revision,
        "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        "claims": claims,
    }
    return SensitivePreview(
        canonical,
        bindings,
        {
            "id": row.pk,
            "name": row.name,
            "action": "requirement.unpublish",
            "from_status": row.status,
            "to_status": "OFFLINE",
            "reason": canonical["reason"],
        },
    )
