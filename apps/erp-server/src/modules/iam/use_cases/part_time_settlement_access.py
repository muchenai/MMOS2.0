"""Explicit module capabilities, independent of HR/project role names."""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied


def part_time_settlement_actor(actor, *, capability=None):
    from ..services import business_permission_scope, business_permissions_enabled

    fresh = (
        get_user_model()
        .objects.filter(
            pk=getattr(actor, "pk", None), is_active=True, is_integration_principal=False
        )
        .first()
    )
    if fresh is None:
        raise PermissionDenied
    if capability:
        code = "annotation." + capability
        allowed = (
            business_permission_scope(fresh, code) == "all"
            if business_permissions_enabled()
            else fresh.has_perm(code)
        )
        if not allowed:
            raise PermissionDenied
    return fresh


def part_time_settlement_all_allowed(actor):
    try:
        part_time_settlement_actor(actor, capability="view_part_time_settlements_all")
    except PermissionDenied:
        return False
    return True
