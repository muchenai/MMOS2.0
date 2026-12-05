"""Read-only field permissions; page access and cost calculation remain separate."""

from dataclasses import dataclass

from ...decisions import ActionDecision
from .access import authorization
from .amount_access import (
    amount_permissions,
    permits_metric,
    standing_amount_permissions,
    standing_cost_detail_permission,
)


@dataclass(frozen=True)
class CostVisibilityDecision:
    cost: ActionDecision
    value: ActionDecision
    profit: ActionDecision
    margin: ActionDecision
    details: ActionDecision

    @property
    def amount_permissions(self) -> dict[str, bool]:
        """Adapt to the existing amount-redaction contract without mutable state."""
        return {key: getattr(self, key).allowed for key in ("value", "cost", "profit")}


def cost_visibility_decision(actor, project, *, auth=None):
    """Describe fields only, without reading amounts or authorizing page access.

    Callers still enforce project_for_actor followed by require_project. A field
    grant is not proof that those page guards passed, or that cost data exists.
    """
    auth = auth or authorization(actor)
    permissions = amount_permissions(actor, project, auth=auth)
    fields = {
        key: ActionDecision(
            allowed,
            reason_codes=() if allowed else (f"permission.operating_{key}_not_allowed",),
        )
        for key, allowed in permissions.items()
    }
    detail_eligible = standing_cost_detail_permission(actor, project, auth)
    standing_cost = standing_amount_permissions(project, auth)["cost"]
    detail_reason = (
        "permission.project_cost_details_not_allowed"
        if auth["granular"]
        else "permission.position_cost_management_required"
    )
    return CostVisibilityDecision(
        **fields,
        margin=ActionDecision(
            permits_metric(permissions, "margin"),
            reason_codes=fields["value"].reason_codes + fields["profit"].reason_codes,
        ),
        details=ActionDecision(
            standing_cost and detail_eligible,
            reason_codes=(() if standing_cost else ("permission.operating_cost_not_allowed",))
            + (() if detail_eligible else (detail_reason,)),
        ),
    )
