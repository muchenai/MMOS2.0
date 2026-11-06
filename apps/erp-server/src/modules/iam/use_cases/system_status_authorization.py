"""Fresh global runtime-observation authorization, independent of audit grants."""

from django.core.exceptions import PermissionDenied
from django.utils import timezone

from ..models import User
from .business_authorization import business_permission_scope
from .lifecycle_access import access_ended_user_ids

PERMISSION = "iam.view_system_status"


def require_system_status(actor):
    if not isinstance(actor, User) or not actor.pk or actor._state.adding:
        raise PermissionDenied
    user = (
        User.objects.filter(
            pk=actor.pk,
            is_active=True,
            is_integration_principal=False,
            integration_authorities__isnull=True,
        )
        .exclude(pk__in=access_ended_user_ids(timezone.now()))
        .first()
    )
    if user is None or not (
        user.is_superuser or business_permission_scope(user, PERMISSION) == "all"
    ):
        raise PermissionDenied
    return user


def can_view_system_status(actor):
    try:
        require_system_status(actor)
    except PermissionDenied:
        return False
    return True
