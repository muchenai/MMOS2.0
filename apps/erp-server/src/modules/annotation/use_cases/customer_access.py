"""Independent customer operations; selectors retain their own narrow projections."""

from django.core.exceptions import PermissionDenied

from modules.iam.services import finance_authorization, project_has_permission


def customer_allowed(actor, operation, *, require_view=False):
    context = finance_authorization(actor)
    if not context.valid_actor:
        return False
    if not context.granular:
        return project_has_permission(actor, "annotation.manage_customers")
    return context.scopes.get(f"annotation.{operation}") == "all" and (
        not require_view or context.scopes.get("annotation.view_customers") == "all"
    )


def require_customer_operation(actor, operation, *, require_view=False):
    if not customer_allowed(actor, operation, require_view=require_view):
        raise PermissionDenied
