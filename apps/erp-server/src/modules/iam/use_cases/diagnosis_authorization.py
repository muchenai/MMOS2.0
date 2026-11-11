"""First-release diagnosis capability: fresh interactive superusers only."""

from django.core.exceptions import PermissionDenied
from django.utils import timezone

from ..models import User
from .lifecycle_access import access_ended_user_ids


def require_permission_diagnosis(evaluator):
    if not isinstance(evaluator, User) or not evaluator.pk or evaluator._state.adding:
        raise PermissionDenied
    user = (
        User.objects.filter(
            pk=evaluator.pk,
            is_active=True,
            is_superuser=True,
            is_integration_principal=False,
            integration_authorities__isnull=True,
        )
        .exclude(pk__in=access_ended_user_ids(timezone.now()))
        .first()
    )
    if user is None:
        raise PermissionDenied
    return user


def can_diagnose_object_permissions(evaluator):
    try:
        require_permission_diagnosis(evaluator)
    except PermissionDenied:
        return False
    return True
