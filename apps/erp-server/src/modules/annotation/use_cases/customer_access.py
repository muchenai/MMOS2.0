"""Independent customer operations; selectors retain their own narrow projections."""

from django.core.exceptions import PermissionDenied

from modules.iam.services import (
    business_has_permission,
    business_permissions_enabled,
    project_has_permission,
)


def customer_allowed(actor, operation, *, require_view=False):
    if not actor.is_active:
        return False
    if not business_permissions_enabled():
        return project_has_permission(actor, "annotation.manage_customers")
    return business_has_permission(actor, f"annotation.{operation}") and (
        not require_view or business_has_permission(actor, "annotation.view_customers")
    )


def require_customer_operation(actor, operation, *, require_view=False):
    if not customer_allowed(actor, operation, require_view=require_view):
        raise PermissionDenied
